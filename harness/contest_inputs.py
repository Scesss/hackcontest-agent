"""Resolve caller-provided contest manifests, numbered directories and ZIPs."""

import uuid
import zipfile
from pathlib import Path

from .archive import (
    contained_path,
    load_archive,
    load_manifest_metadata,
    load_numbered_directories,
    read_json_object,
    selected_ids,
    source_members,
)
from .contest import numeric


def _registered_manifest(path, manifest):
    statement = manifest.get("statement")
    if not isinstance(statement, str) or not statement.strip():
        raise ValueError(f"Missing statement in manifest {path}")
    for name in source_members(manifest):
        source = contained_path(path.parent, name)
        if not source.is_file():
            raise ValueError(f"Missing source file {name} in manifest {path}")
    return path


def _numbered_sources(directory, manifest_parents):
    roots = [directory] if directory.name.isdigit() else directory.iterdir()
    return [
        folder
        for folder in roots
        if folder.name.isdigit()
        and folder.is_dir()
        and not folder.is_symlink()
        and folder.resolve() not in manifest_parents
        and (folder / "statement.md").is_file()
    ]


def resolve_inputs(inputs, destination, *, only=None):
    """Return explicit manifests with unique IDs, without calling the contest API."""
    if isinstance(inputs, (str, Path)):
        inputs = [inputs]
    selected = selected_ids(only)
    resolved = {}
    run_imports = Path(destination).resolve() / "imports" / uuid.uuid4().hex
    for index, requested in enumerate(inputs):
        path = Path(requested).resolve(strict=True)
        # Separate imports prevent a package from replacing another's sources.
        target = run_imports / str(index + 1)
        if path.is_file() and (
            path.suffix.lower() == ".zip" or zipfile.is_zipfile(path)
        ):
            manifests = load_archive(
                path, target, selected, allow_empty=selected is not None
            )
        elif path.is_file() and path.suffix.lower() == ".json":
            manifests = [path]
        elif path.is_dir():
            manifests = sorted(path.rglob("problem.json"))
            if any(manifest.resolve() != manifest for manifest in manifests):
                raise ValueError(
                    f"Manifest must stay inside its input directory: {path}"
                )
            parents = {manifest.parent.resolve() for manifest in manifests}
            directories = _numbered_sources(path, parents)
            if directories:
                manifests.extend(
                    load_numbered_directories(
                        directories, target, selected, allow_empty=selected is not None
                    )
                )
            if not manifests and (not directories or selected is None):
                raise ValueError(f"No problem manifests or numbered sources in {path}")
        else:
            raise ValueError(
                f"Expected a problem manifest, numbered directory or ZIP: {path}"
            )
        for manifest in manifests:
            meta = read_json_object(manifest.read_bytes(), str(manifest))
            pid = numeric(meta.get("id"))
            if selected is not None and pid not in selected:
                continue
            if pid in resolved:
                raise ValueError(
                    f"Duplicate problem ID {pid}: {resolved[pid]} and {manifest}"
                )
            needs_metadata = not manifest.is_relative_to(target) and (
                "statement_file" in meta
                or "statement" not in meta
                or (manifest.parent / "overrides.json").exists()
            )
            resolved[pid] = (
                load_manifest_metadata(manifest, target, meta)
                if needs_metadata
                else _registered_manifest(manifest, meta)
            )
    if not resolved:
        raise ValueError("No input tasks matched the requested problem IDs")
    if selected is not None and (missing := selected - resolved.keys()):
        raise ValueError(
            "Unknown requested problems: " + ", ".join(sorted(missing, key=int))
        )
    return list(resolved.values())
