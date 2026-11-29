import subprocess
import time
import uuid
from types import SimpleNamespace

from harness import sandbox


def test_launch_propagates_only_the_current_run_label(monkeypatch, tmp_path):
    source = tmp_path / "candidate.py"
    source.write_text("print(4)")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(sandbox.subprocess, "run", run)
    monkeypatch.setenv(sandbox.WORKER_RUN_ID_ENV, "test-run")
    sandbox.container(source, ["true"], b"", 1)
    monkeypatch.delenv(sandbox.WORKER_RUN_ID_ENV)
    sandbox.container(source, ["true"], b"", 1)
    assert all("--init" in argv for argv in calls)
    assert calls[0][calls[0].index("--label") + 1] == (
        f"{sandbox.WORKER_RUN_LABEL}=test-run"
    )
    assert "--label" not in calls[1]


def test_expired_cleanup_never_invokes_docker(monkeypatch):
    def run(*args, **kwargs):
        raise AssertionError("Expired cleanup must not invoke Docker")

    monkeypatch.setattr(sandbox.subprocess, "run", run)
    assert sandbox.cleanup_worker_containers("expired", time.monotonic() - 1) == 0
    assert sandbox.cleanup_worker_containers("", time.monotonic() + 2) == 0


def test_remove_uses_only_remaining_budget_and_full_ids(monkeypatch):
    now = iter((8.0, 9.5))
    monkeypatch.setattr(sandbox, "time", SimpleNamespace(monotonic=lambda: next(now)))
    container_id = "f" * 64
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs["timeout"]))
        output = f"{container_id}\n--all\n" if argv[1] == "ps" else f"{container_id}\n"
        return subprocess.CompletedProcess(argv, 0, output, "")

    monkeypatch.setattr(sandbox.subprocess, "run", run)
    assert sandbox.cleanup_worker_containers("test-run", 10.0) == 1
    assert calls[0][1] == 2.0
    assert calls[1] == (["docker", "rm", "--force", "--", container_id], 0.5)


def test_cleanup_removes_exact_docker_run_label():
    run_id = uuid.uuid4().hex
    other_run = run_id + "-different"

    def start(group):
        return subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "--detach",
                "--network",
                "none",
                "--init",
                "--label",
                f"{sandbox.WORKER_RUN_LABEL}={group}",
                sandbox.IMAGE,
                "sleep",
                "15",
            ],
            text=True,
            timeout=4,
        ).strip()

    started = []
    try:
        started.append(start(run_id))
        started.append(start(other_run))
        assert sandbox.cleanup_worker_containers(run_id, time.monotonic() + 4) == 1
        remaining = subprocess.check_output(
            ["docker", "ps", "--no-trunc", "--quiet"], text=True, timeout=4
        ).split()
        assert started[0] not in remaining
        assert started[1] in remaining
    finally:
        if started:
            subprocess.run(
                ["docker", "rm", "--force", "--", *started],
                capture_output=True,
                check=False,
                timeout=4,
            )
