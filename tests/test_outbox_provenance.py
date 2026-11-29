import json

import pytest

from harness.outbox import Outbox


def test_queue_preserves_deterministic_probe_provenance_and_deduplicates(tmp_path):
    queue = Outbox(tmp_path / "submissions.db", None)
    proof = {
        "provider": "deterministic",
        "probe": "max_simple_path",
        "generated_for": "12",
    }
    try:
        assert queue.add("12-3", b"2 1\n1 2\n", proof)
        assert not queue.add("12-3", b"2 1\n1 2\n", proof)
        assert queue.add("12-4", b"2 1\n1 2\n", proof)
        assert queue.summary() == {"pending": 2}
        saved = queue.db.execute(
            "SELECT provenance FROM cases ORDER BY pair"
        ).fetchall()
        assert [json.loads(record) for (record,) in saved] == [proof, proof]
    finally:
        queue.db.close()


@pytest.mark.parametrize(
    "provenance",
    [
        None,
        {"provider": "replay", "reply": {"input": "1\n"}},
        {"provider": "suite", "probe": "maximum", "generated_for": "12"},
        {"provider": "manual", "probe": "maximum", "generated_for": "12"},
        {"provider": "live-qwen", "reply": {}},
        {"provider": "deterministic", "probe": "maximum", "generated_for": "1"},
        {"provider": "deterministic", "probe": "maximum", "generated_for": 12},
        {"provider": "deterministic", "probe": "  ", "generated_for": "12"},
        {"provider": "deterministic", "generated_for": "12"},
    ],
)
def test_queue_rejects_unverified_provenance(tmp_path, provenance):
    queue = Outbox(tmp_path / "submissions.db", None)
    try:
        with pytest.raises(ValueError):
            queue.add("12-3", b"1\n", provenance)
        assert not queue.active()
    finally:
        queue.db.close()


def test_runtime_fallback_waits_for_wrong_answer_search(tmp_path):
    queue = Outbox(tmp_path / "submissions.db", None)
    proof = {"provider": "deterministic", "probe": "bounds", "generated_for": "1"}
    try:
        assert queue.add("1-1", b"2\n", proof, fallback=True)
        assert queue.add("1-2", b"3\n", proof, fallback=True)
        assert not queue.known("1-1") and not queue.active()
        assert queue.add("1-1", b"4\n", proof)
        queue.promote_fallbacks()
        assert queue.db.execute(
            "SELECT pair,input FROM cases WHERE state='pending' ORDER BY pair"
        ).fetchall() == [("1-1", b"4\n"), ("1-2", b"3\n")]
    finally:
        queue.db.close()


def test_new_upload_and_status_poll_survive_an_old_status_error(tmp_path):
    calls = []
    clock = [100.0]

    def client(action, *args):
        if action == "submit":
            sid = f"sid-{calls.count('submit') + 1}"
            calls.append(action)
            return {"submission_id": sid}
        calls.append(args[0])
        if args[0] == "sid-1":
            raise RuntimeError("status temporarily unavailable")
        return {"status": "done", "results": {"1-2": "HACKED"}}

    queue = Outbox(tmp_path / "submissions.db", client, lambda: clock[0])
    proof = {"provider": "deterministic", "probe": "bounds", "generated_for": "1"}
    try:
        assert queue.add("1-1", b"2\n", proof)
        queue.pump(tmp_path)
        clock[0] += 31
        assert queue.add("1-2", b"3\n", proof)
        queue.pump(tmp_path)
        with pytest.raises(RuntimeError, match="temporarily unavailable"):
            queue.pump(tmp_path)
        clock[0] += 6
        queue.pump(tmp_path)
        assert calls == ["submit", "submit", "sid-1", "sid-2"]
        assert queue.summary() == {"accepted": 1, "sent": 1}
    finally:
        queue.db.close()
