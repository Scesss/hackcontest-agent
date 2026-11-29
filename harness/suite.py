"""Read small local input suites and archive exact checked inputs."""

import io
import zipfile
from collections import defaultdict

from .contest import numeric, write
from .inputs import INPUT_BYTES


def load_suite(root, *, max_bytes=INPUT_BYTES):
    cases = defaultdict(list)
    for path in sorted(root.glob("*/*.in")):
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Suite input is outside the input directory: {path}")
        pid = numeric(path.parent.name)
        with path.open("rb") as stream:
            data = stream.read(max_bytes + 1)
        if not 0 < len(data) <= max_bytes:
            raise ValueError(f"Empty or oversized suite input: {path}")
        cases[pid].append(data)
    return {pid: tuple(dict.fromkeys(inputs)) for pid, inputs in cases.items()}


def pack_checked(output, found):
    if not found:
        return None
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for pair in sorted(found):
            name = pair + ".in"
            archive.writestr(name, (output / "cases" / name).read_bytes())
    path = output / "tests.zip"
    write(path, payload.getvalue())
    return str(path)
