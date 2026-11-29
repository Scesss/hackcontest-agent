"""Import contest source packages without executing their contents."""

import json
import re
import stat
import zipfile
from pathlib import PurePosixPath

from .contest import apply_overrides, numeric, save, write

MAX_MEMBER_BYTES = 4 * 1024**2
SOURCE_SUFFIXES = {".py", ".cpp", ".cc", ".cxx"}


def samples(statement):
    heading = re.search(r"(?im)^#{1,4}\s+(?:Пример[ыа]?|Examples?)\b", statement)
    if not heading:
        return []
    fence = chr(96) * 3
    blocks = re.findall(
        r"(?ms)^" + fence + r"[^\n]*\n(.*?)^" + fence + r"[ \t]*$",
        statement[heading.end() :],
    )
    return [{"input": a, "output": b} for a, b in zip(blocks[::2], blocks[1::2])]


def selected_ids(only):
    if only is None:
        return None
    values = [only] if isinstance(only, (str, int)) else only
    ids = {numeric(value) for value in values}
    return ids or None


def relative_member(value):
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or ":" in value
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("Expected an exact relative POSIX file path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not path.parts
        or ".." in path.parts
        or path.as_posix() != value
    ):
        raise ValueError("Expected an exact relative POSIX file path")
    return path


def source_members(manifest):
    variants = manifest.get("solutions")
    if not isinstance(variants, dict) or not variants:
        raise ValueError("Expected a nonempty mapping of solution IDs to source paths")
    for sid in variants:
        numeric(sid)
    programs = [manifest.get("reference"), *variants.values()]
    programs.extend(
        manifest[key] for key in ("validator", "checker") if manifest.get(key)
    )
    for value in programs:
        if relative_member(value).suffix not in SOURCE_SUFFIXES:
            raise ValueError(f"Unsupported program source: {value}")
    return list(dict.fromkeys(programs))


def contained_path(folder, name):
    path = folder.resolve() / relative_member(name)
    if path.resolve() != path:
        raise ValueError(f"Source path must stay inside the problem directory: {name}")
    return path


def read_json_object(data, description):
    def unique_object(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key} in {description}")
            result[key] = value
        return result

    value = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {description}")  # noqa: TRY004
    return value


def _official_name(pid, name):
    return re.fullmatch(
        re.escape(pid) + r"-(correct|[1-9][0-9]*)\.(py|cpp|cc|cxx)", name
    )


def _write_problem(pid, members, reader, destination):
    folder = contained_path(destination, f"problems/{pid}")
    archived_override = "overrides.json" in members
    if archived_override:
        data = reader(members["overrides.json"])
        read_json_object(data, f"{pid}/overrides.json")
        write(contained_path(folder, "overrides.json"), data)

    def get(name):
        relative_member(name)
        if name not in members:
            raise ValueError(f"Missing package file {pid}/{name}")
        return reader(members[name])

    if "problem.json" in members:
        manifest = read_json_object(get("problem.json"), f"{pid}/problem.json")
        if numeric(manifest.get("id", pid)) != pid:
            raise ValueError(f"Manifest ID does not match its package directory {pid}")
    else:
        official = {}
        for name in members:
            match = _official_name(pid, name)
            if match:
                role = match[1]
                if role in official:
                    raise ValueError(f"Duplicate source role {pid}/{role}")
                official[role] = name
        if "correct" not in official:
            raise ValueError(f"Incomplete task {pid}: missing reference solution")
        manifest = {
            "reference": official.pop("correct"),
            "solutions": official,
        }
    manifest["id"] = pid

    # Existing explicit stage overrides remain usable for official archives.
    contained_path(folder, "overrides.json")
    original_tools = (manifest.get("validator"), manifest.get("checker"))
    apply_overrides(folder, manifest)
    inherited_tools = tuple(
        manifest.get(key)
        for key in ("validator", "checker")
        if manifest.get(key) not in original_tools
    )

    explicit_statement = manifest.pop("statement_file", None)
    statement_name = explicit_statement
    if statement_name is None and (
        "statement" not in manifest or "statement.md" in members
    ):
        statement_name = "statement.md" if "statement.md" in members else None
    if statement_name is not None:
        if relative_member(statement_name).suffix.lower() not in {".md", ".txt"}:
            raise ValueError(f"Unsupported statement file {statement_name}")
        statement = get(statement_name)
        if "statement" not in manifest or explicit_statement is not None:
            manifest["statement"] = statement.decode("utf-8-sig")
        write(contained_path(folder, statement_name), statement)
    if (
        not isinstance(manifest.get("statement"), str)
        or not manifest["statement"].strip()
    ):
        raise ValueError(f"Incomplete task {pid}: missing statement")
    manifest.setdefault("samples", samples(manifest["statement"]))
    for name in source_members(manifest):
        target = contained_path(folder, name)
        if (
            not archived_override
            and name in inherited_tools
            and name not in members
            and target.is_file()
        ):
            continue
        write(target, get(name))
    manifest_path = contained_path(folder, "problem.json")
    save(manifest_path, manifest)
    return manifest_path


def _load(packages, reader, root, only, allow_empty):
    selected = selected_ids(only)
    ids = [pid for pid, _ in packages if selected is None or pid in selected]
    if not ids:
        if allow_empty:
            return []
        raise ValueError("No numbered task directories matched the requested problems")
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate problem ID in source packages")
    missing = selected - set(ids) if selected is not None else set()
    if missing and not allow_empty:
        raise ValueError(
            "Unknown requested problems: " + ", ".join(sorted(missing, key=int))
        )
    manifests = [
        _write_problem(pid, members, reader, root)
        for pid, members in sorted(packages, key=lambda item: int(item[0]))
        if selected is None or pid in selected
    ]
    save(contained_path(root, "import-errors.json"), {})
    return manifests


def load_archive(path, root, only=None, *, allow_empty=False):
    with zipfile.ZipFile(path) as archive:
        members = {}
        prefixes = {}
        selected = selected_ids(only)

        def read(info):
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(f"Unexpectedly large package file: {info.filename}")
            return archive.read(info)

        for info in archive.infolist():
            if (
                info.is_dir()
                or stat.S_ISLNK(info.external_attr >> 16)
                or info.orig_filename != info.filename
            ):
                continue
            try:
                relative = relative_member(info.filename)
            except ValueError:
                continue
            if relative in members:
                raise ValueError(f"Duplicate archive member {info.filename}")
            members[relative] = info
            parent = relative.parent
            if re.fullmatch(r"[1-9][0-9]{0,8}", parent.name):
                pid = parent.name
            elif relative.name == "problem.json":
                manifest = read_json_object(read(info), relative.as_posix())
                pid = numeric(manifest.get("id"))
            else:
                continue
            if selected is not None and pid not in selected:
                continue
            if relative.name in {"problem.json", "statement.md"} or _official_name(
                pid, relative.name
            ):
                prefixes[parent] = pid

        packages = [
            (
                pid,
                {
                    member.relative_to(prefix).as_posix(): info
                    for member, info in members.items()
                    if member != prefix and member.is_relative_to(prefix)
                },
            )
            for prefix, pid in prefixes.items()
        ]

        return _load(packages, read, root, only, allow_empty)


def load_numbered_directories(directories, root, only=None, *, allow_empty=False):
    packages = []
    for folder in directories:
        pid = numeric(folder.name)
        members = {
            path.relative_to(folder).as_posix(): path
            for path in folder.rglob("*")
            if path.is_file()
            and path.resolve() == folder.resolve() / path.relative_to(folder)
        }
        packages.append((pid, members))

    return _load(packages, _read_local, root, only, allow_empty)


def _read_local(path):
    if path.stat().st_size > MAX_MEMBER_BYTES:
        raise ValueError(f"Unexpectedly large package file: {path.name}")
    return path.read_bytes()


def load_manifest_metadata(path, root, manifest):
    """Materialize an explicit local manifest that has file-based metadata."""
    folder = path.parent
    entries = {"problem.json": path}
    effective = dict(manifest)
    override = contained_path(folder, "overrides.json")
    if override.is_file():
        read_json_object(_read_local(override), str(override))
        apply_overrides(folder, effective)
        entries["overrides.json"] = override
    names = [*source_members(effective), "statement.md"]
    if effective.get("statement_file") is not None:
        names.append(effective["statement_file"])
    for name in names:
        file = contained_path(folder, name)
        if file.is_file():
            entries[name] = file
    return _write_problem(numeric(manifest["id"]), entries, _read_local, root)
