"""``.ts4script`` packager.

A ``.ts4script`` is a plain ZIP archive of Python modules placed in the
game's ``Mods`` folder.  The packager:

1. collects every ``.py`` under the source dir (skipping caches),
2. runs each through the Python 3.7 gatekeeper,
3. writes ``mod_version.py`` with ``minimum_script_version`` /
   ``maximum_script_version`` (57 == current game),
4. zips everything with deterministic timestamps.

The game only auto-imports ``.pyc`` files from a ``.ts4script``.  A small
``<module>_loader.pyc`` stub therefore imports the mod's entry module, whose
``.py`` source the game then compiles itself.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .gatekeeper import check_source
from .pyc import build_py37_import_stub_pyc

SCRIPT_VERSION = 57


@dataclass
class FileCheck:
    path: str
    compatible: bool
    issues: list[dict] = field(default_factory=list)


@dataclass
class PackageResult:
    output_path: str
    file_count: int
    bytes_written: int
    compatible: bool
    files: list[FileCheck] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "output_path": self.output_path,
            "file_count": self.file_count,
            "bytes_written": self.bytes_written,
            "compatible": self.compatible,
            "errors": self.errors,
            "files": [{"path": f.path, "compatible": f.compatible,
                       "issues": f.issues} for f in self.files],
        }


_SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "build", "dist"}


def collect_sources(source_dir: str) -> list[Path]:
    root = Path(source_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"source_dir is not a directory: {source_dir}")
    files = []
    for p in root.rglob("*.py"):
        if any(part in _SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        files.append(p)
    return sorted(files)


def validate_sources(source_dir: str) -> list[FileCheck]:
    checks = []
    root = Path(source_dir)
    for p in collect_sources(source_dir):
        result = check_source(p.read_text(encoding="utf-8", errors="replace"),
                              filename=str(p))
        checks.append(FileCheck(
            path=p.relative_to(root).as_posix(),
            compatible=result.compatible,
            issues=result.as_dict()["issues"]))
    return checks


def resolve_entry_module(source_dir: str, module_name: str | None) -> str:
    """The top-level module the loader imports; ValueError when it cannot be one."""
    names = set()
    root = Path(source_dir)
    for p in collect_sources(source_dir):
        parts = p.relative_to(root).parts
        if len(parts) == 1 and p.stem != "mod_version":
            names.add(p.stem)
        elif len(parts) == 2 and parts[1] == "__init__.py":
            names.add(parts[0])
    found = ", ".join(sorted(names)) or "none"
    if module_name is None:
        if len(names) != 1:
            raise ValueError(
                "module_name is required unless source_dir has exactly one "
                f"top-level module; found: {found}. A package folder needs "
                "an __init__.py")
        module_name = names.pop()
    elif module_name not in names:
        raise ValueError(
            f"module_name {module_name!r} is not a top-level module in "
            f"{source_dir}, so the game could not load this mod; found: "
            f"{found}. A package folder needs an __init__.py")
    if not (module_name.isascii() and module_name.isidentifier()):
        raise ValueError(f"{module_name!r} is not a valid Python module name")
    return module_name


def _mod_version_source(module_name: str) -> str:
    return (
        "# -*- coding: utf-8 -*-\n"
        "minimum_script_version = {v}\n"
        "maximum_script_version = {v}\n"
        "add_file_extension = True\n"
        "package_name = {name!r}\n".format(v=SCRIPT_VERSION,
                                           name=module_name)
    )


def build_ts4script(source_dir: str, output_path: str,
                    module_name: str | None = None,
                    strict: bool = True,
                    emit_py37_loader: bool = False) -> PackageResult:
    """Validate and bundle a ``.ts4script`` archive.

    ``strict=True`` (default) refuses to write the archive when any file
    fails the 3.7 gatekeeper.  With ``strict=False`` the archive is still
    written and the incompatibilities are reported.  Nothing is written when
    ``module_name`` does not name a top-level module of the source dir.
    """
    root = Path(source_dir)
    checks = validate_sources(source_dir)
    errors = []
    incompatible = [c for c in checks if not c.compatible]
    if strict and incompatible:
        for c in incompatible:
            errors.append(f"{c.path}: "
                          f"{', '.join(i['construct'] for i in c.issues)}")
        return PackageResult(output_path=output_path, file_count=0,
                             bytes_written=0, compatible=False,
                             files=checks, errors=errors)

    try:
        module_name = resolve_entry_module(source_dir, module_name)
    except ValueError as e:
        return PackageResult(output_path=output_path, file_count=0,
                             bytes_written=0, compatible=False,
                             files=checks, errors=errors + [str(e)])

    buf = io.BytesIO()
    written = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        has_mod_version = False
        for p in collect_sources(source_dir):
            arcname = p.relative_to(root).as_posix()
            if arcname == "mod_version.py":
                has_mod_version = True
            zf.writestr(arcname, p.read_bytes())
            written += 1
        if not has_mod_version:
            zf.writestr("mod_version.py", _mod_version_source(module_name))
            written += 1
        if emit_py37_loader:
            loader_name = f"{module_name}_loader.pyc"
            zf.writestr(loader_name, build_py37_import_stub_pyc(module_name))
            written += 1

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buf.getvalue())
    return PackageResult(
        output_path=str(out), file_count=written,
        bytes_written=len(buf.getvalue()), compatible=not incompatible,
        files=checks, errors=errors)


def read_ts4script(path: str) -> list[dict]:
    """List the archive contents (name, size, crc)."""
    entries = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            entries.append({"name": info.filename,
                            "size": info.file_size,
                            "crc": f"0x{info.CRC:08X}"})
    return entries
