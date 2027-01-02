"""Local inputs, output boundaries and reproducible process environment."""

import ast
import fnmatch
import importlib.metadata
import os
import platform
import sys
import tomllib
from pathlib import Path

from . import __version__
from .plan import test_file
from .storage import digest, encode, inspect_path, relative, require

IGNORED = {
    ".git",
    ".hg",
    ".svn",
    ".tox",
    ".nox",
    "__pycache__",
    "build",
    "dist",
    "venv",
    "env",
    "node_modules",
    "site-packages",
    "faultwitness-report",
    "htmlcov",
    ".local",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
}
VENDOR = {"vendor", "vendored", "_vendor", "third_party", "third-party", "external"}


def local_path(name, create=False):
    path = Path(name)
    require(".." not in path.parts, "avoid parent traversal, use an absolute path")
    require(
        not path.drive.startswith("\\\\") and not (path.drive and not path.is_absolute()),
        "use a local drive and a full path",
    )
    path = Path(os.path.abspath(path))
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= relative(part)
        if create and not current.exists():
            current.mkdir(mode=0o700)
        inspect_path(current, True)
    require(path != Path(path.anchor), "choose a project directory below the drive root")
    return path


def snapshot(root, excludes, output):
    files = {}

    def walk(directory):
        for item in sorted(directory.iterdir()):
            name = item.name.casefold()
            key = item.relative_to(root).as_posix()
            if (
                item == output
                or name in IGNORED
                or name.startswith((".venv", ".env", ".coverage"))
                or name.endswith((".egg-info", ".pyc", ".pyo", ".pem", ".key", ".pfx"))
                or any(fnmatch.fnmatchcase(key, pattern) for pattern in excludes)
            ):
                continue
            folder = item.is_dir()
            inspect_path(item, folder)
            relative(key)
            if folder:
                if not ((item / "pyvenv.cfg").exists() or (item / ".faultwitness-output").exists()):
                    walk(item)
            else:
                files[key] = item.read_bytes()

    walk(root)
    require(len(files) == len({p.casefold() for p in files}), "ambiguous file names")
    return files


def inputs(files):
    return {p: digest(data) for p, data in files.items()}


def source_map(files):
    return {p: raw.decode("utf-8") for p, raw in files.items() if p.endswith(".py")}


def _pytest_source(path, data):
    """Recognize Python syntax, not comments, docs or unittest suite factories."""
    if Path(path).name == "conftest.py":
        return True
    if not path.endswith(".py"):
        return False
    try:
        tree = ast.parse(data, filename=path)
    except (SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            x.name.split(".")[0] == "pytest" for x in node.names
        ):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and node.module
            and node.module.split(".")[0] == "pytest"
        ):
            return True

    # Legacy unittest libraries can define a module-level test_suite() factory.
    # A name alone is not evidence that pytest is required.
    aliases = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for x in node.names:
                if x.name == "unittest" or x.name.startswith("unittest."):
                    aliases[x.asname or "unittest"] = x.name if x.asname else "unittest"
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "unittest" or node.module.startswith("unittest."):
                for x in node.names:
                    aliases[x.asname or x.name] = node.module + "." + x.name

    # Do not silently classify a factory when a recognized import was rebound.
    # Conservative: assignments in nested scopes may also disable the exception.
    # A user can select the genuinely intended framework explicitly.
    rebound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
               and isinstance(n.ctx, (ast.Store, ast.Del))}
    rebound.update(n.name for n in tree.body
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
    for node in tree.body:
        if isinstance(node, ast.Import):
            rebound.update((x.asname or x.name.split('.')[0]) for x in node.names
                           if x.name != 'unittest' and not x.name.startswith('unittest.'))
        elif isinstance(node, ast.ImportFrom) and (node.level or not node.module or
                (node.module != 'unittest' and not node.module.startswith('unittest.'))):
            rebound.update(x.asname or x.name for x in node.names)
    aliases = {name: value for name, value in aliases.items() if name not in rebound}

    def dotted(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, "")
        if isinstance(node, ast.Attribute):
            prefix = dotted(node.value)
            return prefix + "." + node.attr if prefix else ""
        return ""

    def suite_factory(node):
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:]
        return bool(
            node.name == "test_suite"
            and not isinstance(node, ast.AsyncFunctionDef)
            and len(body) == 1
            and isinstance(body[0], ast.Return)
            and isinstance(body[0].value, ast.Call)
            and dotted(body[0].value.func)
            in {
                "unittest.TestSuite",
                "unittest.makeSuite",
                "unittest.findTestCases",
                "unittest.defaultTestLoader.loadTestsFromTestCase",
                "unittest.defaultTestLoader.loadTestsFromModule",
                "unittest.defaultTestLoader.loadTestsFromName",
                "unittest.defaultTestLoader.loadTestsFromNames",
                "unittest.defaultTestLoader.discover",
            }
            and aliases
        )

    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test")
        and not suite_factory(node)
        for node in tree.body
    )


def settings(files, adapter):
    config = tomllib.loads(files.get("pyproject.toml", b"").decode("utf-8"))
    tool = config.get("tool", {})
    options = tool.get("faultwitness", {})
    if adapter == "auto":
        adapter = options.get("adapter", "auto")
    if adapter == "auto":
        use_pytest = (
            "pytest" in tool
            or any(p in files for p in ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml"))
            or b"[tool:pytest]" in files.get("setup.cfg", b"")
            or b"[pytest]" in files.get("tox.ini", b"")
        )
        for path, data in files.items():
            if test_file(path) and _pytest_source(path, data):
                use_pytest = True
        adapter = "pytest" if use_pytest else "unittest"
    require(adapter in ("pytest", "unittest"), "select --adapter unittest or pytest")
    roots = options.get("source-roots", [])
    require(isinstance(roots, list), "source-roots must be a list")
    return adapter, list(dict.fromkeys([relative(p) for p in roots] + ["src"]))


def targets(sources, test_paths=()):
    for path, source in sources.items():
        parts = path.casefold().split("/")
        if (
            test_file(path)
            or path in test_paths
            or parts[-1] in ("setup.py", "conf.py")
            or VENDOR.intersection(parts)
            or any(p.startswith(".") for p in parts)
        ):
            continue
        try:
            tree = ast.parse(source, path)
        except SyntaxError:
            yield path
            continue
        if not any(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
            for n in tree.body
        ):
            yield path


def environment_key():
    # Version alone misses local edits and editable wheels. Hash installed module bytes.
    deps = []
    for dist in importlib.metadata.distributions():
        records = []
        for f in dist.files or []:
            if ".." in f.parts or f.is_absolute():
                continue
            if "__pycache__" in f.parts or f.suffix.lower() in (".pyc", ".pyo"):
                continue
            path = Path(f.locate())
            if path.is_file():
                records.append((str(f), digest(path.read_bytes())))
        deps.append((dist.name, dist.version, digest(encode(sorted(records)))))
    return dict(
        tool=__version__,
        python=sys.version,
        os=platform.platform(),
        executable=digest(Path(sys._base_executable).read_bytes()),
        dependencies=sorted(deps),
        driver=inputs({p.name: p.read_bytes() for p in Path(__file__).parent.glob("*.py")}),
    )
