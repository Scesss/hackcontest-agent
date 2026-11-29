"""Persistent submission batches. The retry key and exact bytes precede any upload."""

import hashlib
import io
import json
import re
import sqlite3
import time
import uuid
import zipfile

PAIR = re.compile(r"[1-9]\d*-[1-9]\d*")
ACCEPT = {"accepted", "success", "hacked", "successful"}
REJECT = {"failed", "rejected", "invalid", "wrong_answer", "not_hacked", "unsuccessful"}
END = {"done", "completed", "finished", "checked", *ACCEPT, *REJECT}


def progress_pairs(reply):
    if not isinstance(reply, dict):
        return set()
    reply = reply.get("data", reply)
    if not isinstance(reply, dict):
        return set()
    result = set()
    results = reply.get("results")
    if isinstance(results, dict):
        result.update(
            pair
            for pair, verdict in results.items()
            if PAIR.fullmatch(pair) and verdict == "HACKED"
        )
    for key in ("accepted_pairs", "solved_pairs", "hacked_pairs"):
        items = reply.get(key, [])
        if isinstance(items, list):
            result.update(str(i) for i in items if PAIR.fullmatch(str(i)))
    return result


class Outbox:
    def __init__(self, path, client, clock=time.time):
        self.database = path
        self.db = sqlite3.connect(path)
        self.client = client
        self.clock = clock
        self.next_poll = 0
        self.last_polled = 0
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS cases (
                pair TEXT, digest TEXT, input BLOB, state TEXT, batch TEXT, provenance TEXT NOT NULL,
                PRIMARY KEY(pair, digest));
            CREATE TABLE IF NOT EXISTS batches (
                key TEXT PRIMARY KEY, payload BLOB, sid TEXT, state TEXT, response TEXT);
            CREATE TABLE IF NOT EXISTS accepted (pair TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, val REAL);
        """)

    def refresh(self):
        pairs = progress_pairs(self.client("progress"))
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO accepted VALUES (?)", [(p,) for p in pairs]
            )
            self.db.execute(
                "UPDATE cases SET state='accepted' WHERE pair IN (SELECT pair FROM accepted)"
            )

    def known(self, pair):
        return bool(
            self.db.execute(
                "SELECT 1 FROM accepted WHERE pair=? UNION ALL SELECT 1 FROM cases WHERE pair=? AND state IN ('pending','sent','review','accepted')",
                (pair, pair),
            ).fetchone()
        )

    def add(self, pair, data, provenance, *, fallback=False):
        if not isinstance(pair, str) or not PAIR.fullmatch(pair):
            raise ValueError("Invalid pair id")
        proof = provenance if isinstance(provenance, dict) else {}
        provider = proof.get("provider")
        probe = proof.get("probe")
        live = provider == "live-qwen" and proof.get("reply")
        generated = (
            provider == "deterministic"
            and isinstance(probe, str)
            and probe.strip()
            and proof.get("generated_for") == pair.split("-", 1)[0]
        )
        if not (live or generated):
            raise ValueError(
                "Submission requires a live Qwen reply or deterministic probe"
            )
        digest = hashlib.sha256(data).hexdigest()
        with self.db:
            if self.known(pair) or (
                fallback
                and self.db.execute(
                    "SELECT 1 FROM cases WHERE pair=? AND state='fallback'", (pair,)
                ).fetchone()
            ):
                return False
            inserted = self.db.execute(
                "INSERT INTO cases VALUES (?,?,?,?,NULL,?) "
                "ON CONFLICT(pair,digest) DO UPDATE SET state='pending', provenance=excluded.provenance "
                "WHERE cases.state='fallback' AND excluded.state='pending'",
                (
                    pair,
                    digest,
                    data,
                    "fallback" if fallback else "pending",
                    json.dumps(provenance, ensure_ascii=False),
                ),
            )
        return inserted.rowcount == 1

    def promote_fallbacks(self):
        """Queue one runtime proof for each pair with no preferred submission."""
        with self.db:
            self.db.execute(
                "UPDATE cases SET state='pending' WHERE rowid IN ("
                "SELECT min(f.rowid) FROM cases AS f WHERE f.state='fallback' "
                "AND NOT EXISTS (SELECT 1 FROM accepted WHERE pair=f.pair) "
                "AND NOT EXISTS (SELECT 1 FROM cases AS c WHERE c.pair=f.pair "
                "AND c.state IN ('pending','sent','review','accepted')) GROUP BY f.pair)"
            )

    def _prepare(self):
        old = self.db.execute(
            "SELECT key,payload FROM batches WHERE state='prepared' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if old:
            return old
        pending = self.db.execute(
            "SELECT pair,input,digest FROM cases WHERE state='pending' ORDER BY rowid"
        ).fetchall()
        if not pending:
            return None
        buf = io.BytesIO()
        key = str(uuid.uuid4())
        size = 0
        chosen = []
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            for pair, data, digest in pending:
                if chosen and size + len(data) + 256 > 14 * 1024**2:
                    break
                archive.writestr(pair + ".in", data)
                chosen.append((key, pair, digest))
                size += len(data) + 256
        with self.db:
            self.db.execute(
                "INSERT INTO batches VALUES (?,?,NULL,'prepared',NULL)",
                (key, buf.getvalue()),
            )
            self.db.executemany(
                "UPDATE cases SET batch=?,state='sent' WHERE pair=? AND digest=?",
                chosen,
            )
        return key, buf.getvalue()

    def pump(self, spool):
        now = self.clock()
        last = self.db.execute(
            "SELECT val FROM meta WHERE key='last_attempt'"
        ).fetchone()
        if (not last or now >= last[0] + 30) and (prepared := self._prepare()):
            self._submit(spool, now, *prepared)
            return
        if now < self.next_poll:
            return
        self.next_poll = now + 5
        batch = self.db.execute(
            "SELECT rowid,key,sid FROM batches WHERE state='sent' "
            "ORDER BY (rowid<=?),rowid LIMIT 1",
            (self.last_polled,),
        ).fetchone()
        if batch:
            self.last_polled, key, sid = batch
            self._record(key, self.client("status", sid))

    def _submit(self, spool, now, key, payload):
        from .contest import write

        path = spool / (key + ".zip")
        write(path, payload)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('last_attempt',?)", (now,)
            )
        reply = self.client("submit", path, "--key", key)
        obj = reply.get("data", reply)
        obj = obj.get("submission", obj)
        sid = obj.get("submission_id", obj.get("id"))
        if not isinstance(sid, str) or not sid:
            raise ValueError(
                "Unknown upload response shape. Batch retained with its retry key."
            )
        with self.db:
            self.db.execute(
                "UPDATE batches SET sid=?,state='sent',response=? WHERE key=?",
                (sid, json.dumps(reply), key),
            )

    def _record(self, key, reply):
        obj = reply.get("data", reply)
        obj = obj.get("submission", obj)
        state = str(obj.get("status", obj.get("state", ""))).lower()
        if state not in END:
            with self.db:
                self.db.execute(
                    "UPDATE batches SET response=? WHERE key=?",
                    (json.dumps(reply), key),
                )
            return
        statuses = {}
        results = obj.get("results", obj.get("files", []))
        if isinstance(results, dict):
            for pair, verdict in results.items():
                if isinstance(verdict, str):
                    statuses[pair] = verdict.lower()
        if isinstance(results, list):
            for item in results:
                if not isinstance(item, dict):
                    continue
                pair = str(item.get("pair", item.get("filename", ""))).removesuffix(
                    ".in"
                )
                statuses[pair] = str(
                    item.get("verdict", item.get("status", ""))
                ).lower()
        with self.db:
            for (pair,) in self.db.execute(
                "SELECT pair FROM cases WHERE batch=?", (key,)
            ).fetchall():
                verdict = statuses.get(pair, "")
                if verdict in ACCEPT:
                    self.db.execute(
                        "INSERT OR IGNORE INTO accepted VALUES (?)", (pair,)
                    )
                accepted = self.db.execute(
                    "SELECT 1 FROM accepted WHERE pair=?", (pair,)
                ).fetchone()
                case_state = (
                    "accepted"
                    if accepted
                    else "rejected"
                    if verdict in REJECT
                    else "review"
                )
                self.db.execute(
                    "UPDATE cases SET state=? WHERE batch=? AND pair=?",
                    (case_state, key, pair),
                )
            self.db.execute(
                "UPDATE batches SET state='done',response=? WHERE key=?",
                (json.dumps(reply), key),
            )

    def active(self):
        return bool(
            self.db.execute(
                "SELECT 1 FROM batches WHERE state IN ('prepared','sent') UNION ALL SELECT 1 FROM cases WHERE state='pending'"
            ).fetchone()
        )

    def summary(self):
        return dict(self.db.execute("SELECT state,COUNT(*) FROM cases GROUP BY state"))
