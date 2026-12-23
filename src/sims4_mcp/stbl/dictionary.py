"""High-level STBL dictionary creation for the MCP tools."""

from __future__ import annotations

from pathlib import Path

from .. import config
from ..dbpf.retail import RETAIL_LOCALES, build_locale_stbls
from .stbl import make_key


def create_dictionary(strings: list[dict], base_name: str,
                      generate_all_locales: bool = True,
                      output_dir: str | None = None) -> dict:
    """Hash string references, build STBL resources and write them.

    ``strings`` items: ``{"key": "<reference>", "text": "...",
    "locale": "en_us"}``.  ``locale`` defaults to ``en_us``.

    Returns the key map (reference -> hex key) plus written file paths.
    """
    by_locale: dict[str, dict[str, str]] = {}
    key_map: dict[str, str] = {}
    for item in strings:
        ref = item.get("key") or item.get("reference") or item.get("name")
        text = item.get("text") or item.get("value") or ""
        locale = (item.get("locale") or "en_us").lower()
        if not ref:
            raise ValueError(f"string entry missing 'key': {item!r}")
        if locale not in RETAIL_LOCALES:
            raise ValueError(
                f"unknown locale {locale!r}; choose from {sorted(RETAIL_LOCALES)}")
        by_locale.setdefault(locale, {})[ref] = text
        key_map[ref] = f"0x{make_key(ref):08X}"

    if not generate_all_locales:
        by_locale = {"en_us": by_locale.get("en_us", {})}

    out_root = (Path(output_dir).expanduser() if output_dir
                else config.cache_dir() / "stbl" / base_name)
    out_root.mkdir(parents=True, exist_ok=True)

    written: list[dict] = []
    resources = build_locale_stbls(base_name, by_locale)
    if not generate_all_locales:
        resources = resources[:1]  # en_us comes first

    for instance, blob in resources:
        path = out_root / f"{base_name}_{instance:016X}.stbl"
        path.write_bytes(blob)
        written.append({"instance": f"0x{instance:016X}",
                        "path": str(path), "size": len(blob)})

    return {"base_name": base_name, "keys": key_map,
            "locales": sorted(by_locale), "files": written,
            "output_dir": str(out_root)}
