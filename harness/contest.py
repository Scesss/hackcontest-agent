"""Read and submit via the organizers' dependency-free client."""

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

from .deadline import bounded_timeout
from .model import ORIGIN, token

CLIENT_SHA = "587902fedd2608b64f5b72ded809094d42238b4f92019995ecfc96ea096e751e"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)


def save(path, data):
    write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


class Client:
    def __init__(self, root, *, deadline=None):
        self.deadline = deadline
        self.path = root / "tools/client.py"
        if not self.path.exists():
            with urllib.request.urlopen(
                ORIGIN + "/client.py", timeout=bounded_timeout(15, deadline)
            ) as response:
                data = response.read(256_000)
            if hashlib.sha256(data).hexdigest() != CLIENT_SHA:
                raise ValueError(
                    "Official client changed. Review its interface and update CLIENT_SHA."
                )
            write(self.path, data)
        if hashlib.sha256(self.path.read_bytes()).hexdigest() != CLIENT_SHA:
            raise ValueError("Local official client checksum mismatch")

    def __call__(self, *args):
        env = dict(os.environ, HACK_TOKEN=token(), HACK_SERVER=ORIGIN)
        cap = {"progress": 8, "status": 8, "submit": 20}.get(args[0], 40)
        try:
            p = subprocess.run(
                [sys.executable, "-I", str(self.path), *map(str, args)],
                env=env,
                check=False,
                capture_output=True,
                timeout=bounded_timeout(cap, self.deadline),
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Contest client {args[0]} timed out") from exc
        try:
            reply = json.loads(p.stdout)
        except ValueError as exc:
            raise RuntimeError(
                f"Contest client failed for {args[0]} (exit {p.returncode})"
            ) from exc
        error = reply.get("error") if isinstance(reply, dict) else None
        if p.returncode or error:
            raise RuntimeError(f"Contest client {args[0]}: {str(error)[:400]}")
        if not isinstance(reply, dict) and not (
            args[0] == "problems" and isinstance(reply, list)
        ):
            raise RuntimeError(f"Unrecognized response from contest client {args[0]}")
        return reply


def numeric(value):
    value = str(value)
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise ValueError("Expected a positive numeric problem or solution id")
    return value


def statement_time_limit(statement):
    match = re.search(
        r"(?im)^[ \t]*(?:лимиты соревнования|лимит времени|ограничение времени|"
        r"time limit(?: per test)?)\s*:\s*(\d+(?:[.,]\d+)?)\s*"
        r"(мс|ms|миллисекунд\w*|milliseconds?|секунд\w*|seconds?|sec|с|s)\b",
        statement[:2048].replace("*", ""),
    )
    if not match:
        return None
    value, unit = match.groups()
    seconds = float(value.replace(",", "."))
    if unit.lower() in {"мс", "ms"} or unit.lower().startswith(("милли", "milli")):
        seconds /= 1000
    return seconds if math.isfinite(seconds) and 0 < seconds <= 60 else None


def unwrap(obj, *keys):
    if isinstance(obj, dict):
        for key in keys:
            if key in obj:
                return obj[key]
    return obj


def source_file(folder, name, source, default_language=""):
    if isinstance(source, dict):
        language = source.get("language", source.get("lang", default_language))
        code = source.get("source", source.get("source_code", source.get("code")))
    else:
        language, code = default_language, source
    if not isinstance(code, str) or not code.strip():
        raise ValueError(f"Missing source for {name}")
    language = str(language).lower()
    if "++" in language or "cpp" in language or not language and "#include" in code:
        ext = ".cpp"
    elif "python" in language or language in {"py", "py3"}:
        ext = ".py"
    else:
        if language:
            raise ValueError(f"Unsupported language: {language}")
        compile(code, "<contest source>", "exec")
        ext = ".py"
    filename = name + ext
    write(folder / filename, code.encode())
    return filename


def download(client, root, only=None):
    listing = client("problems")
    save(root / "raw/problems.json", listing)
    items = unwrap(unwrap(listing, "data"), "problems", "items")
    if not isinstance(items, list):
        raise TypeError("Unknown problem list shape; see raw/problems.json")
    ids = [numeric(unwrap(item, "number", "problem_id", "id")) for item in items]
    selected = [only] if isinstance(only, str) else list(only or ids)
    if unknown := set(selected) - set(ids):
        raise ValueError(f"Unknown problems {', '.join(sorted(unknown))}")
    folders = []
    errors = {}
    for pid in dict.fromkeys(selected):
        try:
            raw = client("problem", pid)
            save(root / f"raw/{pid}.json", raw)
            folders.append(normalize(root, pid, raw))
        except (
            KeyError,
            ValueError,
            TypeError,
            SyntaxError,
            RuntimeError,
            OSError,
        ) as exc:
            errors[pid] = str(exc)
    save(root / "import-errors.json", errors)
    if errors:
        print(f"Some problems could not be imported: {errors}", file=sys.stderr)
    if not folders:
        raise ValueError(
            f"No problems imported; inspect {root}/raw and import-errors.json"
        )
    return folders


def normalize(root, pid, raw):
    obj = unwrap(raw, "data")
    if isinstance(obj, dict) and isinstance(obj.get("problem"), dict):
        obj = {**obj, **obj["problem"]}
    if not isinstance(obj, dict):
        raise TypeError(f"Unknown problem shape in raw/{pid}.json")
    folder = root / "problems" / pid
    statement = unwrap(obj, "statement", "description", "text")
    if not isinstance(statement, str):
        raise TypeError(f"Missing statement in raw/{pid}.json")
    lang = obj.get("language", "")
    ref = source_file(
        folder,
        "reference",
        unwrap(
            obj,
            "reference",
            "reference_solution",
            "correct_solution",
            "author_solution",
        ),
        lang,
    )
    solutions = unwrap(
        obj, "wrong_solutions", "incorrect_solutions", "solutions", "variants"
    )
    if not isinstance(solutions, list) or not solutions:
        raise ValueError(f"Missing solution list in raw/{pid}.json")
    variants = {}
    for i, solution in enumerate(solutions, 1):
        sid = numeric(
            solution.get("number", solution.get("id", i))
            if isinstance(solution, dict)
            else i
        )
        if sid in variants:
            raise ValueError(f"Duplicate variant {sid}")
        variants[sid] = source_file(folder, "variant-" + sid, solution, lang)
    manifest = {
        "id": pid,
        "statement": statement,
        "reference": ref,
        "solutions": variants,
        "samples": obj.get("samples", obj.get("examples", [])),
    }
    # Time units must be explicit. Unspecified limits are local diagnostics.
    if "time_limit_ms" in obj:
        manifest["seconds"] = float(obj["time_limit_ms"]) / 1000
    for key in ("grammar", "compare", "complete", "input_limit_bytes"):
        if key in obj:
            manifest[key] = obj[key]
    for key in ("validator", "checker"):
        tool = obj.get(key)
        if not tool:
            continue
        default_protocol = "exit-code" if key == "validator" else "files"
        protocol = (
            tool.get("protocol", default_protocol)
            if isinstance(tool, dict)
            else default_protocol
        )
        supported = {"exit-code"} if key == "validator" else {"json-stdin", "files"}
        if protocol not in supported:
            manifest[key + "_unavailable"] = True
            continue
        manifest[key] = source_file(folder, key, tool, lang)
        if key == "checker":
            manifest["checker_protocol"] = protocol
    apply_overrides(folder, manifest)
    save(folder / "problem.json", manifest)
    return folder / "problem.json"


def apply_overrides(folder, manifest):
    override = folder / "overrides.json"
    if override.exists():
        additions = json.loads(override.read_text())
        allowed = {
            "grammar",
            "compare",
            "complete",
            "validator",
            "checker",
            "checker_protocol",
            "input_limit_bytes",
            "seconds",
        }
        if additions.keys() - allowed:
            raise ValueError("Unknown override keys")
        manifest.update(additions)
