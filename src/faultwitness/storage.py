"""Small, explicit file sets. No recursive project copies or archive extraction."""

import hashlib
import json
import ntpath
import os
import stat
from pathlib import Path, PureWindowsPath


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compact(value):
    """Canonical representation for scan checkpoints and equality checks."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def _unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate JSON key")
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(files):
    return {path: digest(text.encode()) for path, text in files.items()}


def relative(name):
    require(isinstance(name, str) and name and "\\" not in name, "use relative paths with /")
    for part in name.split("/"):
        windows = PureWindowsPath(part)
        require(
            part not in ("", ".", "..")
            and not part.endswith((" ", "."))
            and not windows.drive
            and not any(ord(c) < 32 or c in ':*?"<>|' for c in part)
            and not (
                ntpath.isreserved(part) if hasattr(ntpath, "isreserved") else windows.is_reserved()
            ),
            "unsafe path component",
        )
    return name


def inspect_path(path, directory):
    info = path.lstat()
    require(
        not stat.S_ISLNK(info.st_mode)
        and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
        "links and reparse points are not allowed",
    )
    if directory:
        require(stat.S_ISDIR(info.st_mode), "expected a directory")
    else:
        require(
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected a regular, unlinked file"
        )


def inside(root, name, *, directory=False, create=False):
    path = root
    for part in relative(name).split("/"):
        path /= part
        if path != root / name or directory:
            if create:
                path.mkdir(exist_ok=True)
            inspect_path(path, True)
        elif not create:
            inspect_path(path, False)
    require(path.resolve().is_relative_to(root.resolve()), "path escapes root")
    return path


def location(name, *, new=False):
    root = Path.cwd()
    if os.name == "nt":
        name = name.replace("\\", "/")
    name = name.removeprefix("./")
    relative(name)
    if new:
        parent, _, leaf = name.rpartition("/")
        base = inside(root, parent, directory=True) if parent else root
        return base / leaf
    return inside(root, name, directory=True)


def fresh(path):
    path.mkdir(mode=0o700)
    inspect_path(path, True)


def write_new(path, raw):
    with path.open("xb") as f:
        f.write(raw)


def read_text(root, name):
    return inside(root, name).read_bytes().decode("utf-8")
