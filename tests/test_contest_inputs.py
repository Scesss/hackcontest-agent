import json
import stat
import zipfile

import pytest

from harness.archive import load_archive
from harness.contest_inputs import resolve_inputs


def manifest(pid):
    return {
        "id": str(pid),
        "statement": "Read one integer and print it.",
        "reference": "reference.py",
        "solutions": {"1": "variant.py"},
        "compare": {"kind": "tokens"},
    }


def write_manifest(folder, pid, name="problem.json"):
    folder.mkdir(parents=True)
    path = folder / name
    path.write_text(json.dumps(manifest(pid)))
    (folder / "reference.py").write_text("print(input())")
    (folder / "variant.py").write_text("print(0)")
    return path


def official_directory(folder):
    folder.mkdir(parents=True)
    pid = folder.name
    (folder / "statement.md").write_text("Read one integer and print it.")
    (folder / f"{pid}-correct.py").write_text("print(input())")
    (folder / f"{pid}-1.py").write_text("print(0)")
    return folder


def test_resolves_explicit_recursive_and_numbered_inputs_without_api(tmp_path):
    explicit = write_manifest(tmp_path / "single", 5, "manifest.json")
    recursive = tmp_path / "library"
    nested = write_manifest(recursive / "archive" / "named", 7)
    numbered = official_directory(recursive / "8")
    result = resolve_inputs([explicit, recursive], tmp_path / "data")
    assert [json.loads(item.read_text())["id"] for item in result] == ["5", "7", "8"]
    assert result[:2] == [explicit, nested]
    assert result[-1].parent != numbered
    subset = resolve_inputs([explicit, recursive], tmp_path / "data", only=[5, 8])
    assert subset[0] == explicit
    assert json.loads(subset[1].read_text())["id"] == "8"
    assert subset[1] != result[2]
    with pytest.raises(ValueError, match="Unknown requested problems: 9"):
        resolve_inputs([explicit, recursive], tmp_path / "data", only=[5, 9])


def test_zip_imports_metadata_and_explicit_nested_references(tmp_path):
    path = tmp_path / "tasks.zip"
    content = {
        **manifest(4),
        "statement_file": "docs/source.md",
        "reference": "src/answer.py",
        "solutions": {"1": "src/variant.py"},
        "grammar": {"kind": "integer", "value": [1, 10]},
        "complete": True,
    }
    with zipfile.ZipFile(path, "w") as archive:
        prefix = "export/4/"
        archive.writestr(prefix + "problem.json", json.dumps(content))
        archive.writestr(prefix + "docs/source.md", "Task prose")
        archive.writestr(prefix + "src/answer.py", "print(input())")
        archive.writestr(prefix + "src/variant.py", "print(0)")
        archive.writestr(prefix + "src/validate.py", "raise SystemExit(0)")
        archive.writestr(prefix + "src/check.py", "print('OK')")
        archive.writestr(prefix + "ignored.py", "raise RuntimeError")
        archive.writestr(
            prefix + "overrides.json",
            json.dumps(
                {
                    "validator": "src/validate.py",
                    "checker": "src/check.py",
                    "checker_protocol": "json-stdin",
                    "seconds": 1.25,
                }
            ),
        )
    (result,) = resolve_inputs([path], tmp_path / "destination")
    meta = json.loads(result.read_text())
    assert meta["statement"] == "Task prose"
    assert meta["grammar"] == content["grammar"]
    assert meta["seconds"] == 1.25
    assert meta["checker_protocol"] == "json-stdin"
    assert (result.parent / meta["checker"]).is_file()
    assert (result.parent / meta["validator"]).is_file()
    assert not (result.parent / "ignored.py").exists()


@pytest.mark.parametrize("prefix", ["", "descriptive-folder/"])
def test_zip_accepts_explicit_manifest_itself_or_in_a_nonnumbered_folder(
    tmp_path, prefix
):
    path = tmp_path / "task.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(prefix + "problem.json", json.dumps(manifest(4)))
        archive.writestr(prefix + "reference.py", "print(input())")
        archive.writestr(prefix + "variant.py", "print(0)")
        archive.writestr("8/problem.json", "not JSON")
    (result,) = resolve_inputs(path, tmp_path / "destination", only=4)
    assert json.loads(result.read_text())["id"] == "4"


def test_explicit_local_manifest_can_use_file_statement_and_override(tmp_path):
    path = write_manifest(tmp_path / "task", 2, "custom.json")
    contents = manifest(2)
    del contents["statement"]
    contents["statement_file"] = "statement.txt"
    path.write_text(json.dumps(contents))
    (path.parent / "statement.txt").write_text("Read an integer and echo it.")
    (path.parent / "check.py").write_text("raise SystemExit(0)")
    (path.parent / "overrides.json").write_text(json.dumps({"validator": "check.py"}))
    (result,) = resolve_inputs(path, tmp_path / "destination")
    imported = json.loads(result.read_text())
    assert imported["statement"] == "Read an integer and echo it."
    assert imported["validator"] == "check.py"
    assert (result.parent / "check.py").read_text() == "raise SystemExit(0)"


def test_duplicate_json_keys_do_not_replace_preceding_values(tmp_path):
    path = write_manifest(tmp_path / "task", 2)
    path.write_text(path.read_text().replace('"id": "2"', '"id": "2", "id": "5"'))
    with pytest.raises(ValueError, match="Duplicate JSON key id"):
        resolve_inputs(path, tmp_path / "destination")


def test_numbered_source_discovery_does_not_follow_links(tmp_path):
    actual = official_directory(tmp_path / "outside" / "4")
    collection = tmp_path / "directory"
    collection.mkdir()
    (collection / "4").symlink_to(actual, target_is_directory=True)
    with pytest.raises(ValueError, match="No problem manifests or numbered sources"):
        resolve_inputs(collection, tmp_path / "destination")


def test_archive_keeps_existing_explicit_stage_validator_overrides(tmp_path):
    path = tmp_path / "tasks.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("1/1-correct.py", "print(input())")
        archive.writestr("1/1-1.py", "print(0)")
        archive.writestr("1/statement.md", "Read an integer.")
    destination = tmp_path / "existing"
    folder = destination / "problems" / "1"
    folder.mkdir(parents=True)
    (folder / "validator.py").write_text("raise SystemExit(0)")
    (folder / "overrides.json").write_text(json.dumps({"validator": "validator.py"}))
    (result,) = load_archive(path, destination)
    assert json.loads(result.read_text())["validator"] == "validator.py"


@pytest.mark.parametrize(
    "reference",
    ["../outside.py", "/outside.py", r"C:\outside.py", "src//ref.py", "./ref.py"],
)
def test_zip_rejects_referenced_nonexact_paths(tmp_path, reference):
    path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "4/problem.json", json.dumps({**manifest(4), "reference": reference})
        )
        archive.writestr("4/variant.py", "print(0)")
        archive.writestr("outside.py", "print(7)")
    with pytest.raises(ValueError, match="exact relative POSIX"):
        load_archive(path, tmp_path / "destination")
    assert not (tmp_path / "destination" / "outside.py").exists()


def test_zip_does_not_treat_a_symlink_as_its_referenced_source(tmp_path):
    path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("4/problem.json", json.dumps(manifest(4)))
        link = zipfile.ZipInfo("4/reference.py")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "../outside.py")
        archive.writestr("4/variant.py", "print(0)")
    with pytest.raises(ValueError, match="Missing package file 4/reference.py"):
        load_archive(path, tmp_path / "destination")


def test_duplicate_ids_in_different_inputs_are_rejected(tmp_path):
    first = write_manifest(tmp_path / "first", 4)
    second = official_directory(tmp_path / "second" / "4")
    with pytest.raises(ValueError, match="Duplicate problem ID 4"):
        resolve_inputs([first, second], tmp_path / "destination")


def test_zip_with_same_id_beneath_two_wrappers_is_rejected_before_writing(tmp_path):
    path = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for prefix in ("a/4/", "b/4/"):
            archive.writestr(prefix + "problem.json", json.dumps(manifest(4)))
            archive.writestr(prefix + "reference.py", "print(input())")
            archive.writestr(prefix + "variant.py", "print(0)")
    with pytest.raises(ValueError, match="Duplicate problem ID"):
        load_archive(path, tmp_path / "destination")
    assert not (tmp_path / "destination").exists()


def test_numbered_target_link_cannot_redirect_import(tmp_path):
    path = tmp_path / "tasks.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("4/problem.json", json.dumps(manifest(4)))
        archive.writestr("4/reference.py", "print(input())")
        archive.writestr("4/variant.py", "print(0)")
    destination = tmp_path / "destination"
    sibling = destination / "problems" / "5"
    sibling.mkdir(parents=True)
    (sibling.parent / "4").symlink_to(sibling, target_is_directory=True)
    with pytest.raises(ValueError, match="Source path must stay"):
        load_archive(path, destination)
    assert not (sibling / "problem.json").exists()
