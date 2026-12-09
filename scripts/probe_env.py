#!/usr/bin/env python3
"""Probe runtime environment, Python packages, fonts, resources.yaml, and case.json."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any


OPTIONAL_PACKAGES = [
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "seaborn",
    "openpyxl",
    "PIL",
    "pypdf",
    "pdfplumber",
    "cairosvg",
]

CLI_RENDERERS = ["resvg", "rsvg-convert", "inkscape", "pdftoppm", "gs"]

LATIN_FONT_CANDIDATES = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "Nimbus Sans",
    "DejaVu Sans",
]

CJK_FONT_CANDIDATES = [
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "Arial Unicode MS",
]


def _pkg_version(name: str) -> dict[str, Any]:
    try:
        mod = importlib.import_module(name)
        ver = getattr(mod, "__version__", "installed")
        return {"available": True, "version": str(ver)}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}


def _probe_fonts() -> dict[str, Any]:
    try:
        os.environ.setdefault("MPLBACKEND", "Agg")
        from matplotlib import font_manager

        names = sorted({f.name for f in font_manager.fontManager.ttflist})
        name_map = {n.lower(): n for n in names}
        latin = [name_map[c.lower()] for c in LATIN_FONT_CANDIDATES if c.lower() in name_map]
        cjk = [name_map[c.lower()] for c in CJK_FONT_CANDIDATES if c.lower() in name_map]
        if not cjk:
            cjk = [
                n
                for n in names
                if any(k in n.lower() for k in ("cjk", "han", "yahei", "simhei", "hei", "song", "pingfang", "noto sans sc"))
            ][:8]
        return {
            "total_fonts": len(names),
            "latin_candidates_found": latin,
            "cjk_candidates_found": cjk,
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}", "latin_candidates_found": [], "cjk_candidates_found": []}


def _read_text_lines(path: Path) -> list[str]:
    return [line.rstrip("\n") for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]


def _inspect_case(case_path: Path) -> dict[str, Any]:
    data = json.loads(case_path.read_text(encoding="utf-8"))
    contract = data.get("output_contract")
    contract_keys = list(contract.keys()) if isinstance(contract, dict) else []
    return {
        "path": str(case_path),
        "case_id": data.get("case_id"),
        "top_keys": list(data.keys()),
        "output_contract_keys": contract_keys,
        "raw_output_contract": contract,
    }


def probe_environment(resources_path: str | None = None, case_path: str | None = None) -> dict[str, Any]:
    """Collect runtime environment facts without modifying any workspace files."""
    packages = {pkg: _pkg_version(pkg) for pkg in OPTIONAL_PACKAGES}
    cli_tools = {tool: shutil.which(tool) for tool in CLI_RENDERERS}
    result: dict[str, Any] = {
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "platform": platform.platform(),
        },
        "packages": packages,
        "cli_renderers": {k: v for k, v in cli_tools.items() if v},
        "fonts": _probe_fonts(),
        "resources_yaml": None,
        "case_summary": None,
    }

    if resources_path:
        rp = Path(resources_path)
        if rp.exists():
            result["resources_yaml"] = {"path": str(rp), "lines": _read_text_lines(rp)[:120]}
        else:
            result["resources_yaml"] = {"path": str(rp), "exists": False}

    if case_path:
        cp = Path(case_path)
        if cp.exists():
            try:
                result["case_summary"] = _inspect_case(cp)
            except Exception as exc:  # noqa: BLE001
                result["case_summary"] = {"path": str(cp), "error": f"{type(exc).__name__}: {exc}"}
        else:
            result["case_summary"] = {"path": str(cp), "exists": False}

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe runtime Python packages, fonts, resources.yaml, and case.json.")
    parser.add_argument("--resources", default=None, help="Optional path to environment/resources.yaml")
    parser.add_argument("--case", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args()

    report = probe_environment(resources_path=args.resources, case_path=args.case)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
