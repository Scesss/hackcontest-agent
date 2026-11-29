import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import zipfile
from functools import partial
from pathlib import Path

import pytest

from harness import __main__ as cli
from harness import competition
from harness.outbox import Outbox
from harness.sandbox import IMAGE, WORKER_RUN_LABEL

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def judge_image():
    if shutil.which("docker") is None:
        pytest.skip("Docker is unavailable")
    inspect = subprocess.run(
        ["docker", "image", "inspect", IMAGE], capture_output=True, check=False
    )
    if inspect.returncode:
        pytest.skip(f"The local {IMAGE} judge image is unavailable")


def write_task(root, task_id):
    folder = root / str(task_id)
    folder.mkdir(parents=True)
    manifest = folder / "problem.json"
    manifest.write_text(
        json.dumps(
            {
                "id": str(task_id),
                "statement": "Read one integer x (1 <= x <= 5) and print it.",
                "grammar": {"kind": "integer", "value": [1, 5]},
                "complete": True,
                "reference": "reference.py",
                "solutions": {"1": "variant.py"},
                "compare": {"kind": "tokens"},
            }
        )
    )
    (folder / "reference.py").write_text("print(int(input()))\n")
    (folder / "variant.py").write_text("print(int(input()) + 1)\n")
    return manifest


def contest_args(root):
    return [
        "contest",
        "--data",
        str(root / "data"),
        "--runs",
        str(root / "runs"),
        "--jobs",
        "3",
        "--time-limit",
        "420",
        "--budget",
        "2",
        "--requests",
        "0",
    ]


def load_output(stdout):
    run_line, summary_line = stdout.strip().splitlines()
    assert run_line.startswith("Run: ")
    output = Path(run_line.removeprefix("Run: "))
    summary = json.loads(summary_line)
    assert json.loads((output / "summary.json").read_text()) == summary
    return output, summary


def test_shared_quota_keeps_initial_requests_for_unstarted_tasks():
    with sqlite3.connect(":memory:", isolation_level=None) as db:
        db.execute("CREATE TABLE quota (remaining INTEGER)")
        db.execute("INSERT INTO quota VALUES (4)")
        db.execute("CREATE TABLE reservations (problem TEXT, remaining INTEGER)")
        db.executemany(
            "INSERT INTO reservations VALUES (?,1)", [("1",), ("2",), ("3",)]
        )
        assert competition._claim_request(db, "1")
        assert competition._claim_request(db, "1")
        assert not competition._claim_request(db, "1")
        assert competition._claim_request(db, "3")
        assert competition._claim_request(db, "2")
        assert not competition._claim_request(db, "3")


@pytest.mark.docker
@pytest.mark.parametrize("input_kind", ["manifest", "zip", "multiple"])
def test_contest_cli_checks_local_inputs_offline(judge_image, tmp_path, input_kind):
    first = write_task(tmp_path / "tasks", 7)
    inputs = [first]
    expected_ids = {"7"}
    if input_kind == "zip":
        archive_path = tmp_path / "tasks.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            for file in first.parent.iterdir():
                archive.write(file, f"export/7/{file.name}")
        inputs = [archive_path]
    elif input_kind == "multiple":
        inputs.append(write_task(tmp_path / "tasks", 12))
        expected_ids.add("12")

    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness",
            *contest_args(tmp_path),
            "--dry-run",
            *map(str, inputs),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert run.returncode == 0, run.stderr
    output, report = load_output(run.stdout)
    assert report["tasks"] == report["worker_limit"] == len(expected_ids)
    assert report["time_limit_seconds"] == (360 if len(expected_ids) == 1 else 420)
    assert set(report["found"]) == {f"{task_id}-1" for task_id in expected_ids}
    assert report["verdicts"] == {"wrong_answer": len(expected_ids)}
    assert report["model_requests"] == 0
    assert report["unfinished_tasks"] == []
    assert not (tmp_path / "data" / "final" / "outbox-qwen").exists()
    for task_id in expected_ids:
        proof = json.loads(
            (output / task_id / "cases" / f"{task_id}-1.json").read_text()
        )
        assert proof["proposal"]["provider"] == "deterministic"
        assert proof["expected"] != proof["actual"]


def ignore_worker_stop(manifest, output, cache, database, settings, quota, deadline):
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    (output.parent / "worker.pid").write_text(str(os.getpid()))
    time.sleep(30)


def test_contest_runner_reaps_hanging_worker_at_search_deadline(monkeypatch, tmp_path):
    manifest = write_task(tmp_path / "tasks", 7)
    output = tmp_path / "run"
    monkeypatch.setattr(competition, "_run_task", ignore_worker_stop)
    started = time.monotonic()
    report = competition.run_tasks(
        [manifest],
        output,
        tmp_path / "cache",
        competition.WorkerSettings(
            jobs=1, model_jobs=1, requests=0, probes=1, rounds=1, seed=0, live=False
        ),
        started + 1.2,
        started + 2.5,
    )
    assert time.monotonic() - started < 2.7
    pid = int((output / "worker.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert report["deadline_reached"]
    assert report["unfinished_tasks"] == ["7"]
    assert report["found"] == {}


@pytest.mark.docker
def test_contest_deadline_removes_its_running_docker_container(judge_image, tmp_path):
    manifest = write_task(tmp_path / "tasks", 7)
    (manifest.parent / "variant.py").write_text("import time\ntime.sleep(20)\n")
    task = json.loads(manifest.read_text())
    task["seconds"] = 30
    manifest.write_text(json.dumps(task))
    started = time.monotonic()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness",
            *contest_args(tmp_path),
            "--dry-run",
            "--time-limit",
            "3",
            str(manifest),
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=8,
    )
    assert time.monotonic() - started < 3.5
    assert result.returncode == 2, result.stderr
    output, report = load_output(result.stdout)
    assert report["deadline_reached"] and report["unfinished_tasks"] == ["7"]
    remaining = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label={WORKER_RUN_LABEL}={output.name}"],
        check=True,
        capture_output=True,
        timeout=3,
    )
    assert remaining.stdout == b""


@pytest.mark.docker
def test_contest_cli_worker_queues_case_and_parent_submits(
    judge_image, monkeypatch, tmp_path, capsys
):
    manifest = write_task(tmp_path / "tasks", 7)
    submitted = []
    calls = []
    parent_pid = os.getpid()

    class FakeClient:
        def __init__(self, data, deadline):
            self.deadline = deadline

        def __call__(self, command, *args):
            assert os.getpid() == parent_pid
            calls.append(command)
            if command == "progress":
                return {"results": {}}
            if command == "submit":
                path, flag, key = args
                assert flag == "--key"
                assert path.stem == key
                with zipfile.ZipFile(path) as payload:
                    assert payload.namelist() == ["7-1.in"]
                    submitted.append(payload.read("7-1.in"))
                return {"submission_id": "fixture"}
            assert command == "status"
            assert args == ("fixture",)
            return {"status": "done", "results": {"7-1": "accepted"}}

    monkeypatch.setattr(cli, "Client", FakeClient)
    monkeypatch.setattr(cli, "token", lambda: "local-fixture")
    monkeypatch.setattr(
        cli, "Outbox", partial(Outbox, clock=lambda: 100 * time.monotonic())
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["harness", *contest_args(tmp_path), "--wait", "3", str(manifest)],
    )
    assert cli.main() == 0
    output, report = load_output(capsys.readouterr().out)
    assert calls == ["progress", "submit", "status", "progress"]
    assert submitted == [(output / "7" / "cases" / "7-1.in").read_bytes()]
    assert 1 <= int(submitted[0]) <= 5
    assert report["outbox"] == {"accepted": 1}
    assert report["verdicts"] == {"wrong_answer": 1}
    assert report["model_requests"] == 0
    assert not report["pending"]
