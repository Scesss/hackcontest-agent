"""Run a single source file with only that file visible from the host."""

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from .inputs import EXPANDED_INPUT_BYTES

IMAGE = "hackcontest-runner:local"
# Leave room for escaped newlines and the two outputs in a checker request.
MAX_PROGRAM_INPUT_BYTES = 3 * EXPANDED_INPUT_BYTES
DEFAULT_OUTPUT_LIMIT = 65536

# The inner clock starts after Docker has started the container.
WORKER = """
import json, resource, subprocess, sys, tempfile, time
from pathlib import Path
argv = sys.argv[4:]
output_limit = int(sys.argv[3])
if sys.argv[2] == "files":
    record = json.load(sys.stdin)
    for field in ("input", "output", "reference"):
        Path(field).write_text(record[field])
        argv.append(field)
def limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, (output_limit, output_limit))
with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
    start = time.monotonic()
    code = None
    try:
        p = subprocess.run(argv, stdin=sys.stdin.buffer, stdout=out, stderr=err,
                           timeout=float(sys.argv[1]), preexec_fn=limits)
        code = p.returncode
        status = 'ok' if p.returncode == 0 else 'runtime_error'
    except subprocess.TimeoutExpired:
        status = 'timeout'
    if out.tell() >= output_limit or err.tell() >= output_limit:
        status = 'output_limit'
    out.seek(0)
    err.seek(0)
    print(json.dumps(dict(status=status, code=code, seconds=time.monotonic()-start,
                          output=out.read().decode('utf-8', 'replace'),
                          detail=err.read(1600).decode('utf-8', 'replace'))))
"""


@dataclass
class Result:
    status: str
    output: str = ""
    seconds: float = 0
    detail: str = ""
    code: int | None = None


def container(source, argv, data, timeout, *, compile_mode=False, stdout=None):
    # Imported submissions may be mode 0600; keep originals private and expose one file.
    with tempfile.TemporaryDirectory(prefix="hc-source-") as directory:
        staged = Path(directory) / "program"
        shutil.copyfile(source, staged)
        staged.chmod(0o555)
        return _run_container(staged, argv, data, timeout, compile_mode, stdout)


def _run_container(source, argv, data, timeout, compile_mode, stdout):
    name = "hc-" + uuid.uuid4().hex
    command = [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "-i",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "65534:65534",
        "--pids-limit",
        "32",
        "--cpus",
        "1",
        "--memory",
        "768m" if compile_mode else "256m",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=96m",
        "-w",
        "/tmp",
        "--log-driver",
        "none",
        "--mount",
        f"type=bind,src={source.resolve()},dst=/program,readonly",
        IMAGE,
        *argv,
    ]
    try:
        return subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE if stdout is None else stdout,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "rm", "-f", name], capture_output=True, check=False, timeout=12
        )
        raise RuntimeError("Docker did not finish within its infrastructure deadline")


class Program:
    def __init__(self, path: Path, cache: Path):
        self.path = path.resolve(strict=True)
        self.error = None
        if path.suffix == ".py":
            self.argv = ["python", "-I", "-B", "/program"]
            return
        if path.suffix not in {".cpp", ".cc", ".cxx"}:
            raise ValueError(f"Unsupported language: {path.suffix}")
        image_id = subprocess.check_output(
            ["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], text=True
        ).strip()
        key = hashlib.sha256(
            image_id.encode() + b":gnu++20:-O2:" + self.path.read_bytes()
        ).hexdigest()
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / key
        if not target.is_file():
            build = container(
                self.path,
                [
                    "sh",
                    "-c",
                    (
                        "ulimit -f 32768; timeout 40 g++ -x c++ -std=gnu++20 -O2 /program -o /tmp/bin 2>/tmp/errors; "
                        'rc=$?; if [ "$rc" -ne 0 ]; then head -c 1600 /tmp/errors >&2; exit "$rc"; fi; cat /tmp/bin'
                    ),
                ],
                b"",
                60,
                compile_mode=True,
            )
            if build.returncode in {125, 126, 127}:
                raise RuntimeError(build.stderr.decode(errors="replace")[:1500])
            if build.returncode or not build.stdout.startswith(b"\x7fELF"):
                self.error = Result(
                    "compile_error", detail=build.stderr.decode(errors="replace")[:1600]
                )
                return
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as binary:
                binary.write(build.stdout)
            os.chmod(binary.name, 0o555)
            os.replace(binary.name, target)
        self.path = target
        self.argv = ["/program"]

    def run(
        self,
        data: bytes,
        seconds: float,
        *,
        checker_files=False,
        output_limit=DEFAULT_OUTPUT_LIMIT,
        python_digit_limit=None,
    ) -> Result:
        if self.error:
            return self.error
        if not math.isfinite(seconds) or not 0 < seconds <= 60:
            raise ValueError("Time limit must be in (0, 60] seconds")
        if len(data) > MAX_PROGRAM_INPUT_BYTES:
            raise ValueError("Local input exceeds the sandbox transport limit")
        if not 0 < output_limit <= EXPANDED_INPUT_BYTES:
            raise ValueError("Invalid sandbox output limit")
        argv = self.argv
        if python_digit_limit is not None:
            if self.path.suffix != ".py" or not 640 <= python_digit_limit <= 10000:
                raise ValueError("Invalid Python decimal conversion limit")
            argv = [
                *argv[:-1],
                "-X",
                f"int_max_str_digits={python_digit_limit}",
                argv[-1],
            ]
        process = container(
            self.path,
            [
                "python",
                "-I",
                "-c",
                WORKER,
                str(seconds),
                "files" if checker_files else "stdin",
                str(output_limit),
                *argv,
            ],
            data,
            seconds + 20,
        )
        if process.returncode:
            raise RuntimeError(
                "Docker infrastructure error: "
                + process.stderr.decode(errors="replace")[:1600]
            )
        return Result(**json.loads(process.stdout))
