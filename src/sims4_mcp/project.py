"""Project-directory compilation helpers.

A ``project_dir`` passed to ``build_package`` may contain:

- ``*.xml`` tuning in the game's own form: instance tuning
  ``<I c="Buff" i="buff" m="buffs.buff" n="me:buff_X" s="123">`` or module
  tuning ``<M n="some.module" s="456">``.  ``i`` gives the resource type and
  ``s`` the instance.
- ``*.stbl.json`` string dictionaries::

      {"base_name": "mymod",
       "locales": {"en_us": {"ref:string": "Text"},
                   "de_de": {"ref:string": "Text"}}}

- ``*.bin`` binary resources with a sidecar ``*.tgi`` file containing
  ``0xTYPE-0xGROUP-0xINSTANCE``.  SimData goes here; it is not generated.

Everything is assembled into one retail DBPF 2.1 package.  Any file that
cannot be built fails the whole build instead of being left out.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .crypto.fnv import fnv64
from .dbpf.retail import (RETAIL_STBL_GROUP, RetailResource,
                          build_locale_stbls, write_retail_package)
from .models import TGI, TYPE_SIMDATA, TYPE_STBL, TYPE_TUNING_GENERIC
from .tdesc import tdesc
from .tuning.resource_types import tuning_resource_type

TUNING_GROUP = 0x00000000
_SIMDATA_MAGIC = b"DATA"


@dataclass
class TuningInfo:
    class_name: str
    instance: int
    type_id: int
    name: str

    @property
    def tgi(self) -> TGI:
        return TGI(type=self.type_id, group=TUNING_GROUP,
                   instance=self.instance)


@dataclass
class BuildReport:
    entries: list[RetailResource] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tuning: list[TuningInfo] = field(default_factory=list)
    stbl_resources: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "entry_count": len(self.entries),
            "tuning": [{"class": t.class_name,
                        "tgi": str(t.tgi),
                        "name": t.name} for t in self.tuning],
            "stbl_resources": self.stbl_resources,
            "warnings": self.warnings,
        }


def parse_tuning_info(xml_bytes: bytes) -> TuningInfo:
    """Identify a tuning document; ValueError when the game could not load it."""
    root = etree.fromstring(xml_bytes)
    tag = etree.QName(root).localname
    name = root.get("n") or ""
    if tag not in ("I", "M"):
        raise ValueError(
            f"root element is <{tag}>, but the game only loads <I c=... i=... "
            "m=... n=... s=...> (instance) or <M n=... s=...> (module) tuning")
    missing = [a for a in (("c", "i", "m", "n") if tag == "I" else ("n",))
               if not root.get(a)]
    if missing:
        raise ValueError(f"<{tag}> has no {', '.join(missing)} attribute")
    raw = root.get("s") or ""
    if not (raw.isascii() and raw.isdigit() and 0 < int(raw) < 1 << 64):
        raise ValueError(
            f's="{raw}" is not a decimal 64-bit instance ID; for this name '
            f'use s="{fnv64(name, high_bit=True)}"')
    if tag == "M":
        class_name, type_id = "Module", TYPE_TUNING_GENERIC
    else:
        class_name, kind = root.get("c"), root.get("i")
        type_id = tuning_resource_type(kind)
        if type_id is None:
            raise ValueError(f'i="{kind}" is not a tuning type the game loads')
    return TuningInfo(class_name=class_name, instance=int(raw),
                      type_id=type_id, name=name)


def simdata_warning(info: TuningInfo) -> str | None:
    """Explain a missing SimData resource when the class exports client data."""
    schema = tdesc.query_class(info.class_name)
    if not schema or not any(f["export"] in ("client_binary", "all")
                             for f in schema["fields"]):
        return None
    return (f"{info.name}: {info.class_name} has fields the game's UI reads "
            "from SimData, and none was supplied, so names or icons may be "
            "missing in game. Add SimData made with Sims 4 Studio as a .bin "
            f"with a .tgi sidecar using instance 0x{info.instance:016X}.")


def _stbl_entries(path: Path, report: BuildReport) -> list[RetailResource]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    # flat form {"strings": {"ref": "text"}} means en_us only
    locales = payload.get("locales") or {"en_us": payload.get("strings", {})}
    built = build_locale_stbls(
        payload.get("base_name") or path.name.removesuffix(".stbl.json"),
        locales)
    if not built:
        raise ValueError("contains no strings")
    report.stbl_resources.extend(f"0x{inst:016X}" for inst, _ in built)
    return [RetailResource(TYPE_STBL, RETAIL_STBL_GROUP, inst, blob)
            for inst, blob in built]


def _binary_entry(path: Path) -> RetailResource:
    sidecar = path.with_suffix(".tgi")
    if not sidecar.is_file():
        raise ValueError(f"missing sidecar {sidecar.name}")
    tgi = TGI.from_string(sidecar.read_text().strip())
    data = path.read_bytes()
    if tgi.type == TYPE_SIMDATA and not data.startswith(_SIMDATA_MAGIC):
        raise ValueError("not SimData in the game's format (no DATA header)")
    return RetailResource(tgi.type, tgi.group, tgi.instance, data)


def build_project(project_dir: str) -> BuildReport:
    root = Path(project_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"project_dir not found: {project_dir}")
    report = BuildReport()
    errors: list[str] = []
    sources: dict[TGI, Path] = {}

    for pattern in ("*.xml", "*.stbl.json", "*.bin"):
        for path in sorted(root.rglob(pattern)):
            try:
                if pattern == "*.xml":
                    data = path.read_bytes()
                    info = parse_tuning_info(data)
                    report.tuning.append(info)
                    entries = [RetailResource(info.type_id, TUNING_GROUP,
                                              info.instance, data)]
                elif pattern == "*.bin":
                    entries = [_binary_entry(path)]
                else:
                    entries = _stbl_entries(path, report)
            except (etree.XMLSyntaxError, ValueError, OSError) as e:
                errors.append(f"{path.relative_to(root)}: {e}")
                continue
            for entry in entries:
                other = sources.setdefault(entry.tgi, path)
                if other is not path:
                    errors.append(
                        f"{path.relative_to(root)}: {entry.tgi} is already "
                        f"used by {other.relative_to(root)}")
            report.entries.extend(entries)

    if errors:
        raise ValueError("package not built:\n" + "\n".join(errors))
    if not report.entries:
        raise ValueError(f"no buildable resources found in {project_dir}")
    simdata = {t.instance for t in sources if t.type == TYPE_SIMDATA}
    report.warnings += [w for t in report.tuning if t.instance not in simdata
                        if (w := simdata_warning(t))]
    return report


def write_project_package(project_dir: str, output_path: str) -> BuildReport:
    report = build_project(project_dir)
    write_retail_package(report.entries, output_path)
    return report
