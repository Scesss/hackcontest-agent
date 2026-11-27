"""Import the organizers' ZIP layout without executing any contest material."""

import re
import zipfile
from pathlib import PurePosixPath

from .contest import apply_overrides, numeric, save, write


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


def load_archive(path, root, only=None):
    folders = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            parts = PurePosixPath(info.filename).parts
            if len(parts) != 2 or not parts[0].isdigit() or info.is_dir():
                continue
            pid, filename = parts
            pid = numeric(pid)
            if only and only != pid:
                continue
            match = re.fullmatch(
                re.escape(pid) + r"-(correct|[1-9][0-9]*)\.(py|cpp|cc|cxx)", filename
            )
            if filename != "statement.md" and not match:
                continue
            if info.file_size > 4 * 1024**2:
                raise ValueError(f"Unexpectedly large source or statement: {filename}")
            files = folders.setdefault(pid, {})
            key = match[1] if match else "statement"
            if key in files:
                raise ValueError(f"Duplicate {pid}/{key}")
            files[key] = (filename, archive.read(info))
    if not folders:
        raise ValueError("No official numbered task directories found in the archive")
    manifests = []
    for pid, files in sorted(folders.items(), key=lambda x: int(x[0])):
        if not {"statement", "correct"} <= files.keys():
            raise ValueError(f"Incomplete task {pid}")
        variants = {sid: item[0] for sid, item in files.items() if sid.isdigit()}
        if not variants:
            raise ValueError(f"No candidate solutions in {pid}")
        folder = root / "problems" / pid
        for filename, data in files.values():
            write(folder / filename, data)
        statement = files["statement"][1].decode("utf-8-sig")
        manifest = {
            "id": pid,
            "statement": statement,
            "samples": samples(statement),
            "reference": files["correct"][0],
            "solutions": variants,
        }
        apply_overrides(folder, manifest)
        save(folder / "problem.json", manifest)
        manifests.append(folder / "problem.json")
    save(root / "import-errors.json", {})
    return manifests
