#!/usr/bin/env python3
"""Wrap matching SVG elements into semantic <g id="..."> layers and re-verify XML."""

from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def group_svg_elements(
    svg_path: str | Path,
    groups: list[dict[str, str]],
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """
    Wrap elements whose id starts with `match_prefix` into `<g id="group_id">`.
    `groups`: list of {"group_id": "...", "match_prefix": "..."}.
    """
    src = Path(svg_path)
    dst = Path(out_path) if out_path else src

    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    tree = ET.parse(src)
    root = tree.getroot()

    parent_map: dict[ET.Element, ET.Element] = {}
    for parent in root.iter():
        for child in parent:
            parent_map[child] = parent

    results: list[dict[str, Any]] = []
    for spec in groups:
        gid = spec["group_id"]
        prefix = spec["match_prefix"]

        existing = [el for el in root.iter() if el.attrib.get("id") == gid and _local_name(el.tag) == "g"]
        if existing:
            results.append({"group_id": gid, "status": "already_exists", "wrapped_count": len(list(existing[0]))})
            continue

        matches = [
            el
            for el in root.iter()
            if el.attrib.get("id", "").startswith(prefix) and el.attrib.get("id") != gid
        ]
        if not matches:
            results.append({"group_id": gid, "status": "no_matches", "wrapped_count": 0})
            continue

        # Group matches under the common parent of the first match
        first_parent = parent_map.get(matches[0], root)
        same_parent_matches = [el for el in matches if parent_map.get(el) is first_parent]

        g_elem = ET.Element(f"{{{SVG_NS}}}g", {"id": gid})
        insert_idx = list(first_parent).index(same_parent_matches[0])
        for el in same_parent_matches:
            first_parent.remove(el)
            g_elem.append(el)
            parent_map[el] = g_elem
        first_parent.insert(insert_idx, g_elem)
        parent_map[g_elem] = first_parent
        results.append({"group_id": gid, "status": "grouped", "wrapped_count": len(same_parent_matches)})

    dst.parent.mkdir(parents=True, exist_ok=True)
    tree.write(dst, encoding="utf-8", xml_declaration=True)

    # Re-parse to confirm XML integrity and collect all IDs
    verify_tree = ET.parse(dst)
    verify_ids = {el.attrib["id"] for el in verify_tree.getroot().iter() if "id" in el.attrib}
    return {"svg": str(dst), "groups": results, "total_ids_in_svg": len(verify_ids)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Wrap matching SVG primitives into semantic <g id='...'> groups.")
    parser.add_argument("svg", help="Input SVG file path")
    parser.add_argument("--group", required=True, help="Target <g id='...'> name")
    parser.add_argument("--match-prefix", required=True, help="Prefix of child element IDs to wrap")
    parser.add_argument("--out", default=None, help="Output SVG path (defaults to in-place update)")
    args = parser.parse_args()

    res = group_svg_elements(args.svg, [{"group_id": args.group, "match_prefix": args.match_prefix}], out_path=args.out)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
