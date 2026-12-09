#!/usr/bin/env python3
"""Declarative multi-panel scientific chart engine with editable vector export and bidirectional traceability."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import textwrap
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib.pyplot as plt
import numpy as np

from font_manager import check_glyph_coverage, configure_editable_rcparams
from inspect_data import load_table
from svg_group import group_svg_elements


MM_TO_INCH = 1.0 / 25.4
SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_id(text: Any) -> str:
    cleaned = SAFE_ID_RE.sub("_", str(text).strip()).strip("_")
    return cleaned or "item"


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return None if (math.isnan(val) or math.isinf(val)) else float(val)
    s = str(val).strip()
    if s.lower() in {"", "na", "n/a", "nan", "null", "none", "-", "--", "missing"}:
        return None
    try:
        num = float(s.replace(",", ""))
        return None if (math.isnan(num) or math.isinf(num)) else num
    except ValueError:
        return None


def _resolve_path(path_str: str, base_dir: Path) -> Path:
    p = Path(path_str)
    if p.is_absolute() or p.exists():
        return p
    cand = base_dir / p
    return cand if cand.exists() else p


def _wrap_labels(labels: list[str], width: int = 14) -> list[str]:
    return [textwrap.fill(str(lb), width=width, break_long_words=False) if len(str(lb)) > width else str(lb) for lb in labels]


def _detect_overlaps(fig: plt.Figure) -> list[dict[str, Any]]:
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes: list[tuple[str, Any]] = []
    for ax_idx, ax in enumerate(fig.axes):
        title_txt = ax.get_title()
        if title_txt:
            boxes.append((f"ax{ax_idx}:title", ax.title.get_window_extent(renderer)))
        if ax.get_xlabel():
            boxes.append((f"ax{ax_idx}:xlabel", ax.xaxis.label.get_window_extent(renderer)))
        if ax.get_ylabel():
            boxes.append((f"ax{ax_idx}:ylabel", ax.yaxis.label.get_window_extent(renderer)))
        leg = ax.get_legend()
        if leg is not None and leg.get_visible():
            boxes.append((f"ax{ax_idx}:legend", leg.get_window_extent(renderer)))
        for t_idx, txt_art in enumerate(ax.texts):
            if txt_art.get_visible() and txt_art.get_text().strip():
                boxes.append((f"ax{ax_idx}:text[{t_idx}]:{txt_art.get_text().strip()[:16]}", txt_art.get_window_extent(renderer)))

    overlaps: list[dict[str, Any]] = []
    for i in range(len(boxes)):
        name_a, bb_a = boxes[i]
        if bb_a.width <= 0 or bb_a.height <= 0:
            continue
        for j in range(i + 1, len(boxes)):
            name_b, bb_b = boxes[j]
            if bb_b.width <= 0 or bb_b.height <= 0:
                continue
            if bb_a.overlaps(bb_b):
                # Ignore zero-area edge touch
                ix = max(0.0, min(bb_a.x1, bb_b.x1) - max(bb_a.x0, bb_b.x0))
                iy = max(0.0, min(bb_a.y1, bb_b.y1) - max(bb_a.y0, bb_b.y0))
                if ix > 1.0 and iy > 1.0:
                    overlaps.append({"artist_a": name_a, "artist_b": name_b, "overlap_px": [round(ix, 1), round(iy, 1)]})
    return overlaps


def _draw_significance_bracket(
    ax: plt.Axes,
    x1: float,
    x2: float,
    y: float,
    label: str,
    height: float,
    fontsize: float,
    lw: float,
) -> None:
    ax.plot([x1, x1, x2, x2], [y, y + height, y + height, y], color="#222222", linewidth=lw, clip_on=False)
    ax.text((x1 + x2) / 2.0, y + height * 1.15, label, ha="center", va="bottom", fontsize=fontsize, color="#111111")


def _infer_legend_mode(panel_type: str, has_groups: bool, explicit_mode: str | None) -> str:
    if explicit_mode:
        return explicit_mode
    if panel_type == "pie":
        return "categories"
    if has_groups:
        return "series"
    return "none"


def render_from_spec(
    spec_path: str | Path,
    out_dir: str | Path,
    presets_dir: str | Path | None = None,
) -> dict[str, Any]:
    spec_p = Path(spec_path).resolve()
    spec = json.loads(spec_p.read_text(encoding="utf-8"))
    spec_dir = spec_p.parent

    if presets_dir is None:
        presets_dir = Path(__file__).resolve().parent.parent / "presets"
    else:
        presets_dir = Path(presets_dir)

    journals = json.loads((presets_dir / "journals.json").read_text(encoding="utf-8"))
    palettes = json.loads((presets_dir / "palettes.json").read_text(encoding="utf-8"))

    journal_name = spec.get("journal_preset", "nature")
    j_preset = journals.get(journal_name, journals["nature"])
    palette_name = spec.get("palette", j_preset.get("default_palette", "okabe_ito"))
    pal = palettes.get(palette_name, palettes["okabe_ito"])
    colors = pal["colors"]

    prefer_cjk = bool(spec.get("prefer_cjk", j_preset.get("prefer_cjk", False)))
    # Auto-enable CJK preference if any CJK characters appear in spec strings
    spec_text_blob = json.dumps(spec, ensure_ascii=False)
    if any("\u4e00" <= ch <= "\u9fff" for ch in spec_text_blob):
        prefer_cjk = True

    font_cfg = configure_editable_rcparams(prefer_cjk=prefer_cjk)

    col_width_key = spec.get("column_width", "double")
    width_mm = float(spec.get("width_mm") or j_preset["column_widths_mm"].get(col_width_key, 183))
    nrows = int(spec.get("layout", {}).get("nrows", 1))
    ncols = int(spec.get("layout", {}).get("ncols", len(spec.get("panels", [])) or 1))
    aspect = float(spec.get("aspect_ratio", j_preset.get("default_aspect_ratio", 0.68)))
    height_mm = float(spec.get("height_mm") or (width_mm * aspect * (nrows / max(1, ncols)) * (1.0 if ncols == 1 else 0.85)))

    dpi = int(spec.get("dpi", j_preset.get("dpi", 300)))
    transparent = bool(spec.get("transparent_bg", False))
    fs = j_preset["font_sizes"]
    lw = j_preset["line_widths"]
    spines_cfg = j_preset.get("spines", {"top": False, "right": False})

    fig, axes_grid = plt.subplots(
        nrows=nrows,
        ncols=ncols,
        figsize=(width_mm * MM_TO_INCH, height_mm * MM_TO_INCH),
        squeeze=False,
        constrained_layout=True,
    )
    axes_flat = list(axes_grid.ravel())

    panels = spec.get("panels", [])
    for idx in range(len(panels), len(axes_flat)):
        axes_flat[idx].set_visible(False)

    source_files_meta: dict[str, Any] = {}
    series_entries: list[dict[str, Any]] = []
    value_entries: list[dict[str, Any]] = []
    element_to_source: dict[str, Any] = {}
    source_to_elements: dict[str, list[str]] = {}
    all_texts: list[str] = []
    render_warnings: list[dict[str, Any]] = []
    svg_group_specs: list[dict[str, str]] = []
    panel_summaries: list[dict[str, Any]] = []

    if spec.get("title"):
        fig.suptitle(spec["title"], fontsize=fs["title"] + 1.0, fontweight="bold")
        all_texts.append(str(spec["title"]))

    for p_idx, panel in enumerate(panels):
        if p_idx >= len(axes_flat):
            break
        ax = axes_flat[p_idx]
        pid = str(panel.get("id", chr(65 + p_idx)))
        ptype = str(panel.get("type", "bar")).lower()

        data_path = _resolve_path(panel["data_file"], spec_dir)
        sheet = panel.get("sheet")
        loaded = load_table(data_path, sheet=sheet)
        meta = loaded["meta"]
        records = loaded["records"]
        source_files_meta[panel["data_file"]] = {
            "resolved_path": str(data_path),
            "sha256": meta["sha256"],
            "sheet": meta.get("sheet"),
            "row_count": len(records),
        }

        x_col = panel.get("x_col")
        y_col = panel.get("y_col")
        group_col = panel.get("group_col")
        error_col = panel.get("error_col")
        error_type = panel.get("error_type")
        n_col = panel.get("n_col")
        unit = panel.get("unit", "")
        x_scale = str(panel.get("x_scale", "linear")).lower()
        y_scale = str(panel.get("y_scale", "linear")).lower()

        if error_col and not error_type:
            render_warnings.append(
                {"panel": pid, "code": "missing_error_type", "message": f"error_col '{error_col}' used without explicit error_type (SD/SEM/CI)."}
            )

        # Apply optional row filter from panel.filter: {"column": "...", "equals": "..."} or {"in": [...]}
        flt = panel.get("filter")
        if isinstance(flt, dict) and flt.get("column"):
            fcol = flt["column"]
            if "equals" in flt:
                records = [r for r in records if str(r.get(fcol, "")).strip() == str(flt["equals"]).strip()]
            elif "in" in flt:
                allowed = {str(v).strip() for v in flt["in"]}
                records = [r for r in records if str(r.get(fcol, "")).strip() in allowed]

        # Build series grouping
        if group_col:
            groups_order: list[str] = []
            for r in records:
                g = str(r.get(group_col, "")).strip() or "Default"
                if g not in groups_order:
                    groups_order.append(g)
        else:
            groups_order = [str(panel.get("series_name") or y_col or f"Series_{pid}")]

        legend_mode = _infer_legend_mode(ptype, has_groups=bool(group_col), explicit_mode=panel.get("legend", {}).get("mode"))
        legend_labels_expected: list[str] = []
        plotted_numeric_vals: list[float] = []
        skipped_rows: list[int] = []
        x_tick_coords: dict[str, float] = {}

        if ptype in ("bar", "barh"):
            categories: list[str] = []
            for r in records:
                cat = str(r.get(x_col, "")).strip()
                if cat not in categories:
                    categories.append(cat)

            n_groups = max(1, len(groups_order))
            total_w = 0.78
            bar_w = total_w / n_groups
            x_base = np.arange(len(categories), dtype=float)
            for idx_c, c_name in enumerate(categories):
                x_tick_coords[c_name] = float(x_base[idx_c])

            for g_idx, g_name in enumerate(groups_order):
                color = colors[g_idx % len(colors)]
                offset = (g_idx - (n_groups - 1) / 2.0) * bar_w
                series_gid = f"panel-{_safe_id(pid)}__series-{_safe_id(g_name)}"
                series_prefix = f"panel-{_safe_id(pid)}__series-{_safe_id(g_name)}__row-"
                svg_group_specs.append({"group_id": series_gid, "match_prefix": series_prefix})
                series_rows: list[int] = []

                g_records = [r for r in records if (str(r.get(group_col, "")).strip() == g_name if group_col else True)]
                by_cat = {str(r.get(x_col, "")).strip(): r for r in g_records}

                labeled_once = False
                for c_idx, cat in enumerate(categories):
                    rec = by_cat.get(cat)
                    if rec is None:
                        continue
                    srow = int(rec["__source_row__"])
                    y_val = _to_float(rec.get(y_col))
                    if y_val is None:
                        skipped_rows.append(srow)
                        continue
                    err_val = _to_float(rec.get(error_col)) if error_col else None
                    pos = float(x_base[c_idx] + offset)
                    gid = f"{series_prefix}{srow}__col-{_safe_id(y_col)}"

                    lbl = g_name if (not labeled_once and legend_mode == "series") else None
                    if lbl:
                        labeled_once = True
                        legend_labels_expected.append(lbl)

                    if ptype == "bar":
                        bars = ax.bar(
                            [pos],
                            [y_val],
                            width=bar_w * 0.9,
                            color=color,
                            edgecolor="#222222",
                            linewidth=0.5,
                            label=lbl,
                            zorder=3,
                        )
                        bars[0].set_gid(gid)
                        if err_val is not None:
                            ax.errorbar(
                                [pos],
                                [y_val],
                                yerr=[err_val],
                                fmt="none",
                                ecolor="#222222",
                                elinewidth=lw["error_bar"],
                                capsize=2.5,
                                capthick=lw["error_bar"],
                                zorder=4,
                            )
                    else:
                        bars = ax.barh(
                            [pos],
                            [y_val],
                            height=bar_w * 0.9,
                            color=color,
                            edgecolor="#222222",
                            linewidth=0.5,
                            label=lbl,
                            zorder=3,
                        )
                        bars[0].set_gid(gid)
                        if err_val is not None:
                            ax.errorbar(
                                [y_val],
                                [pos],
                                xerr=[err_val],
                                fmt="none",
                                ecolor="#222222",
                                elinewidth=lw["error_bar"],
                                capsize=2.5,
                                capthick=lw["error_bar"],
                                zorder=4,
                            )

                    plotted_numeric_vals.append(y_val)
                    if err_val is not None:
                        plotted_numeric_vals.extend([y_val + err_val, y_val - err_val])
                    series_rows.append(srow)
                    src_cell = {"file": panel["data_file"], "sheet": meta.get("sheet"), "row": srow, "column": y_col}
                    val_record = {
                        "level": "value",
                        "panel": pid,
                        "series": g_name,
                        "category": cat,
                        "element_id": gid,
                        "value": y_val,
                        "error_col": error_col,
                        "error_value": err_val,
                        "error_type": error_type,
                        "color": color,
                        "source_cell": src_cell,
                    }
                    value_entries.append(val_record)
                    element_to_source[gid] = src_cell
                    skey = f"{panel['data_file']}:row:{srow}:{y_col}"
                    source_to_elements.setdefault(skey, []).append(gid)

                series_entries.append(
                    {
                        "level": "series",
                        "panel": pid,
                        "series": g_name,
                        "element_id": series_gid,
                        "data_col": y_col,
                        "rows": series_rows,
                        "unit": unit,
                        "axis": "x" if ptype == "barh" else "y",
                        "legend_mode": legend_mode,
                        "categories": categories,
                    }
                )

            disp_cats = _wrap_labels(categories, width=14)
            if ptype == "bar":
                ax.set_xticks(x_base)
                rot = 25 if (len(categories) > 6 or max((len(c) for c in categories), default=0) > 12) else 0
                ax.set_xticklabels(disp_cats, fontsize=fs["tick_label"], rotation=rot, ha="right" if rot else "center")
            else:
                ax.set_yticks(x_base)
                ax.set_yticklabels(disp_cats, fontsize=fs["tick_label"])
            all_texts.extend(disp_cats)

        elif ptype in ("line", "scatter"):
            x_is_numeric = all(_to_float(r.get(x_col)) is not None for r in records if str(r.get(x_col, "")).strip() != "")
            cat_map: dict[str, int] = {}
            if not x_is_numeric:
                for r in records:
                    c = str(r.get(x_col, "")).strip()
                    if c not in cat_map:
                        cat_map[c] = len(cat_map)
                x_tick_coords.update({k: float(v) for k, v in cat_map.items()})

            for g_idx, g_name in enumerate(groups_order):
                color = colors[g_idx % len(colors)]
                series_gid = f"panel-{_safe_id(pid)}__series-{_safe_id(g_name)}"
                series_prefix = f"panel-{_safe_id(pid)}__series-{_safe_id(g_name)}__row-"
                svg_group_specs.append({"group_id": series_gid, "match_prefix": series_prefix})
                g_records = [r for r in records if (str(r.get(group_col, "")).strip() == g_name if group_col else True)]

                xs: list[float] = []
                ys: list[float] = []
                errs: list[float] = []
                rows_used: list[int] = []
                cats_used: list[str] = []

                for rec in g_records:
                    srow = int(rec["__source_row__"])
                    yv = _to_float(rec.get(y_col))
                    xv = _to_float(rec.get(x_col)) if x_is_numeric else float(cat_map[str(rec.get(x_col, "")).strip()])
                    if yv is None or xv is None:
                        skipped_rows.append(srow)
                        continue
                    xs.append(xv)
                    ys.append(yv)
                    ev = _to_float(rec.get(error_col)) if error_col else None
                    errs.append(ev if ev is not None else 0.0)
                    rows_used.append(srow)
                    cats_used.append(str(rec.get(x_col, "")).strip())

                if not xs:
                    continue

                lbl = g_name if legend_mode == "series" else None
                if lbl:
                    legend_labels_expected.append(lbl)

                if ptype == "line":
                    line_artists = ax.plot(xs, ys, color=color, linewidth=lw["data"], label=lbl, zorder=3)
                    line_artists[0].set_gid(f"{series_gid}__line")
                    if error_col and any(e > 0 for e in errs):
                        ax.errorbar(
                            xs,
                            ys,
                            yerr=errs,
                            fmt="none",
                            ecolor=color,
                            elinewidth=lw["error_bar"],
                            capsize=2.5,
                            zorder=3,
                        )

                # Individual point markers with traceable IDs
                raster = len(xs) > 5000
                for p_i, (xv, yv, srow, cat_lbl) in enumerate(zip(xs, ys, rows_used, cats_used)):
                    gid = f"{series_prefix}{srow}__col-{_safe_id(y_col)}"
                    sc = ax.scatter(
                        [xv],
                        [yv],
                        color=color,
                        edgecolors="#FFFFFF",
                        linewidths=0.5,
                        s=22 if ptype == "line" else 28,
                        zorder=4,
                        label=(lbl if (ptype == "scatter" and p_i == 0) else None),
                        rasterized=raster,
                    )
                    sc.set_gid(gid)
                    plotted_numeric_vals.append(yv)
                    if error_col and errs[p_i] > 0:
                        plotted_numeric_vals.extend([yv + errs[p_i], yv - errs[p_i]])
                    src_cell = {"file": panel["data_file"], "sheet": meta.get("sheet"), "row": srow, "column": y_col}
                    value_entries.append(
                        {
                            "level": "value",
                            "panel": pid,
                            "series": g_name,
                            "category": cat_lbl,
                            "element_id": gid,
                            "value": yv,
                            "x_value": xv,
                            "error_col": error_col,
                            "error_value": errs[p_i] if error_col else None,
                            "error_type": error_type,
                            "color": color,
                            "source_cell": src_cell,
                        }
                    )
                    element_to_source[gid] = src_cell
                    skey = f"{panel['data_file']}:row:{srow}:{y_col}"
                    source_to_elements.setdefault(skey, []).append(gid)

                series_entries.append(
                    {
                        "level": "series",
                        "panel": pid,
                        "series": g_name,
                        "element_id": series_gid,
                        "data_col": y_col,
                        "rows": rows_used,
                        "unit": unit,
                        "axis": "y",
                        "legend_mode": legend_mode,
                        "categories": cats_used if not x_is_numeric else [],
                    }
                )

            if not x_is_numeric and cat_map:
                cats_sorted = list(cat_map.keys())
                ax.set_xticks(list(cat_map.values()))
                ax.set_xticklabels(_wrap_labels(cats_sorted, 14), fontsize=fs["tick_label"])
                all_texts.extend(cats_sorted)

        elif ptype == "pie":
            labels_pie: list[str] = []
            vals_pie: list[float] = []
            rows_pie: list[int] = []
            for r in records:
                srow = int(r["__source_row__"])
                v = _to_float(r.get(y_col))
                if v is None or v <= 0:
                    skipped_rows.append(srow)
                    continue
                labels_pie.append(str(r.get(x_col, "")).strip())
                vals_pie.append(v)
                rows_pie.append(srow)

            wedges, _texts, _autotexts = ax.pie(
                vals_pie,
                labels=None,
                autopct="%1.1f%%",
                colors=[colors[i % len(colors)] for i in range(len(vals_pie))],
                textprops={"fontsize": fs["tick_label"]},
            )
            series_gid = f"panel-{_safe_id(pid)}__series-pie"
            series_prefix = f"panel-{_safe_id(pid)}__series-pie__row-"
            svg_group_specs.append({"group_id": series_gid, "match_prefix": series_prefix})
            for i, (w, lbl_p, v_p, srow) in enumerate(zip(wedges, labels_pie, vals_pie, rows_pie)):
                gid = f"{series_prefix}{srow}__col-{_safe_id(y_col)}"
                w.set_gid(gid)
                w.set_label(lbl_p)
                legend_labels_expected.append(lbl_p)
                plotted_numeric_vals.append(v_p)
                src_cell = {"file": panel["data_file"], "sheet": meta.get("sheet"), "row": srow, "column": y_col}
                value_entries.append(
                    {
                        "level": "value",
                        "panel": pid,
                        "series": "pie",
                        "category": lbl_p,
                        "element_id": gid,
                        "value": v_p,
                        "color": colors[i % len(colors)],
                        "source_cell": src_cell,
                    }
                )
                element_to_source[gid] = src_cell
                source_to_elements.setdefault(f"{panel['data_file']}:row:{srow}:{y_col}", []).append(gid)
            series_entries.append(
                {
                    "level": "series",
                    "panel": pid,
                    "series": "pie",
                    "element_id": series_gid,
                    "data_col": y_col,
                    "rows": rows_pie,
                    "unit": unit,
                    "axis": "radial",
                    "legend_mode": "categories",
                    "categories": labels_pie,
                }
            )
            all_texts.extend(labels_pie)

        elif ptype in ("box", "violin"):
            categories_bv: list[str] = []
            grouped_vals: dict[str, list[tuple[int, float]]] = {}
            for r in records:
                srow = int(r["__source_row__"])
                cat = str(r.get(x_col, "")).strip()
                v = _to_float(r.get(y_col))
                if v is None:
                    skipped_rows.append(srow)
                    continue
                if cat not in grouped_vals:
                    grouped_vals[cat] = []
                    categories_bv.append(cat)
                grouped_vals[cat].append((srow, v))

            data_arrays = [[v for _, v in grouped_vals[c]] for c in categories_bv]
            positions = np.arange(1, len(categories_bv) + 1)
            if ptype == "box":
                bp = ax.boxplot(data_arrays, positions=positions, patch_artist=True, widths=0.55)
                for idx_b, patch in enumerate(bp["boxes"]):
                    patch.set_facecolor(colors[idx_b % len(colors)])
                    patch.set_alpha(0.75)
                    patch.set_gid(f"panel-{_safe_id(pid)}__box-{_safe_id(categories_bv[idx_b])}")
            else:
                vp = ax.violinplot(data_arrays, positions=positions, showmeans=True, showmedians=True)
                for idx_v, body in enumerate(vp["bodies"]):
                    body.set_facecolor(colors[idx_v % len(colors)])
                    body.set_alpha(0.75)
                    body.set_gid(f"panel-{_safe_id(pid)}__violin-{_safe_id(categories_bv[idx_v])}")

            for idx_c, cat in enumerate(categories_bv):
                pos = float(positions[idx_c])
                series_gid = f"panel-{_safe_id(pid)}__series-{_safe_id(cat)}"
                series_prefix = f"panel-{_safe_id(pid)}__series-{_safe_id(cat)}__row-"
                svg_group_specs.append({"group_id": series_gid, "match_prefix": series_prefix})
                rows_used = []
                for srow, v in grouped_vals[cat]:
                    gid = f"{series_prefix}{srow}__col-{_safe_id(y_col)}"
                    sc = ax.scatter([pos], [v], color="#222222", s=10, alpha=0.65, zorder=5)
                    sc.set_gid(gid)
                    plotted_numeric_vals.append(v)
                    rows_used.append(srow)
                    src_cell = {"file": panel["data_file"], "sheet": meta.get("sheet"), "row": srow, "column": y_col}
                    value_entries.append(
                        {
                            "level": "value",
                            "panel": pid,
                            "series": cat,
                            "category": cat,
                            "element_id": gid,
                            "value": v,
                            "color": colors[idx_c % len(colors)],
                            "source_cell": src_cell,
                        }
                    )
                    element_to_source[gid] = src_cell
                    source_to_elements.setdefault(f"{panel['data_file']}:row:{srow}:{y_col}", []).append(gid)
                series_entries.append(
                    {
                        "level": "series",
                        "panel": pid,
                        "series": cat,
                        "element_id": series_gid,
                        "data_col": y_col,
                        "rows": rows_used,
                        "unit": unit,
                        "axis": "y",
                        "legend_mode": "none",
                        "categories": [cat],
                    }
                )
            ax.set_xticks(positions)
            ax.set_xticklabels(_wrap_labels(categories_bv, 14), fontsize=fs["tick_label"])
            all_texts.extend(categories_bv)

        else:
            raise ValueError(f"Unsupported panel type '{ptype}' in panel '{pid}'")

        # Styling & Axes
        if ptype != "pie":
            ax.spines["top"].set_visible(bool(spines_cfg.get("top", False)))
            ax.spines["right"].set_visible(bool(spines_cfg.get("right", False)))
            ax.spines["left"].set_linewidth(lw["axis"])
            ax.spines["bottom"].set_linewidth(lw["axis"])
            ax.tick_params(direction=j_preset.get("tick_direction", "out"), labelsize=fs["tick_label"], width=lw["axis"])
            if x_scale == "log":
                ax.set_xscale("log")
            if y_scale == "log":
                ax.set_yscale("log")
            if panel.get("y_lim"):
                ax.set_ylim(panel["y_lim"])
            elif ptype == "bar" and plotted_numeric_vals and min(plotted_numeric_vals) >= 0 and y_scale == "linear":
                ax.set_ylim(0, max(plotted_numeric_vals) * 1.22)
            if panel.get("x_lim"):
                ax.set_xlim(panel["x_lim"])

        if panel.get("x_label"):
            ax.set_xlabel(panel["x_label"], fontsize=fs["axis_label"])
            all_texts.append(str(panel["x_label"]))
        if panel.get("y_label"):
            ax.set_ylabel(panel["y_label"], fontsize=fs["axis_label"])
            all_texts.append(str(panel["y_label"]))
        if panel.get("title"):
            ax.set_title(panel["title"], fontsize=fs["title"], fontweight="bold", pad=6)
            all_texts.append(str(panel["title"]))

        # Panel letter (A, B, ...) when multiple panels or explicitly requested
        if len(panels) > 1 or panel.get("show_panel_label", False):
            ax.text(
                -0.12,
                1.06,
                pid,
                transform=ax.transAxes,
                fontsize=fs["panel_label"],
                fontweight="bold",
                va="bottom",
                ha="left",
            )
            all_texts.append(pid)

        leg_cfg = panel.get("legend", {})
        show_leg = leg_cfg.get("show", legend_mode != "none")
        leg_loc = str(leg_cfg.get("loc", "best")).lower()

        # Sample size n annotations from source column if requested (placed away from legend)
        if n_col and ptype != "pie" and records:
            n_vals = [str(r.get(n_col, "")).strip() for r in records if str(r.get(n_col, "")).strip()]
            unique_n = sorted(set(n_vals))
            if len(unique_n) == 1:
                n_note = f"n = {unique_n[0]}"
                place_left = show_leg and bool(legend_labels_expected) and ("right" in leg_loc or leg_loc == "best")
                n_x, n_ha = (0.02, "left") if place_left else (0.98, "right")
                ax.text(n_x, 0.96, n_note, transform=ax.transAxes, ha=n_ha, va="top", fontsize=fs["annotation"], color="#333333")
                all_texts.append(n_note)

        # Significance brackets strictly from spec annotations
        anns = panel.get("annotations", {})
        sigs = anns.get("significance", []) if isinstance(anns, dict) else []
        if sigs and plotted_numeric_vals:
            y_top = max(plotted_numeric_vals)
            y_span = max(1e-9, (max(plotted_numeric_vals) - min(0.0, min(plotted_numeric_vals))))
            for s_idx, sig in enumerate(sigs):
                x1 = sig.get("x1")
                x2 = sig.get("x2")
                if isinstance(x1, str) and x1 in x_tick_coords:
                    x1 = x_tick_coords[x1]
                if isinstance(x2, str) and x2 in x_tick_coords:
                    x2 = x_tick_coords[x2]
                if x1 is None or x2 is None:
                    continue
                y_pos = float(sig.get("y") or (y_top + y_span * (0.06 + 0.11 * s_idx)))
                lbl_sig = str(sig.get("label", ""))
                _draw_significance_bracket(ax, float(x1), float(x2), y_pos, lbl_sig, y_span * 0.03, fs["annotation"], lw["error_bar"])
                all_texts.append(lbl_sig)
            if not panel.get("y_lim"):
                cur_lo, cur_hi = ax.get_ylim()
                headroom_base = 0.44 if (show_leg and legend_labels_expected) else 0.18
                needed_hi = y_top + y_span * (headroom_base + 0.14 * len(sigs))
                if needed_hi > cur_hi:
                    ax.set_ylim(cur_lo, needed_hi)
        elif n_col and ptype != "pie" and plotted_numeric_vals and not panel.get("y_lim") and y_scale == "linear":
            cur_lo, cur_hi = ax.get_ylim()
            y_top = max(plotted_numeric_vals)
            y_span = max(1e-9, y_top - cur_lo)
            needed_hi = y_top + y_span * 0.18
            if needed_hi > cur_hi:
                ax.set_ylim(cur_lo, needed_hi)

        # Legend
        if show_leg and legend_labels_expected:
            leg_kwargs: dict[str, Any] = {
                "frameon": False,
                "fontsize": fs["legend"],
                "loc": leg_cfg.get("loc", "best"),
                "title": leg_cfg.get("title"),
                "title_fontsize": fs["legend"],
            }
            if leg_cfg.get("ncol"):
                leg_kwargs["ncol"] = int(leg_cfg["ncol"])
            ax.legend(**leg_kwargs)
            all_texts.extend(legend_labels_expected)

        panel_summaries.append(
            {
                "panel": pid,
                "type": ptype,
                "legend_mode": legend_mode,
                "expected_legend_labels": legend_labels_expected,
                "plotted_min": min(plotted_numeric_vals) if plotted_numeric_vals else None,
                "plotted_max": max(plotted_numeric_vals) if plotted_numeric_vals else None,
                "y_lim": list(ax.get_ylim()) if ptype != "pie" else None,
                "skipped_missing_rows": sorted(set(skipped_rows)),
            }
        )

    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    stem = spec.get("output_stem", "figure")

    # Pre-save glyph coverage check and overlap audit
    font_cov = check_glyph_coverage(all_texts, prefer_cjk=prefer_cjk)
    font_report = {**font_cfg, "coverage": font_cov}
    overlaps = _detect_overlaps(fig)
    layout_report = {
        "width_mm": width_mm,
        "height_mm": height_mm,
        "dpi": dpi,
        "overlaps": overlaps,
        "overlap_count": len(overlaps),
        "passed": len(overlaps) == 0,
    }

    svg_file = out_path / f"{stem}.svg"
    pdf_file = out_path / f"{stem}.pdf"
    png_file = out_path / f"{stem}.png"

    fig.savefig(svg_file, format="svg", transparent=transparent, bbox_inches="tight")
    fig.savefig(pdf_file, format="pdf", transparent=transparent, bbox_inches="tight")
    fig.savefig(png_file, format="png", dpi=dpi, transparent=transparent, bbox_inches="tight")
    plt.close(fig)

    # Post-pass: wrap value primitives into series <g id="..."> layers
    if svg_group_specs:
        group_svg_elements(svg_file, svg_group_specs, out_path=svg_file)

    trace_map = {
        "schema_version": "1.0",
        "output_stem": stem,
        "source_files": source_files_meta,
        "panels": panel_summaries,
        "content_map": {
            "series": series_entries,
            "values": value_entries,
        },
        "element_to_source": element_to_source,
        "source_to_elements": source_to_elements,
    }

    trace_map_file = out_path / f"{stem}_trace_map.json"
    font_report_file = out_path / f"{stem}_font_report.json"
    layout_report_file = out_path / f"{stem}_layout_report.json"
    reproduce_file = out_path / f"{stem}_reproduce.py"

    trace_map_file.write_text(json.dumps(trace_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    font_report_file.write_text(json.dumps(font_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    layout_report_file.write_text(json.dumps(layout_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Write a standalone reproducible runner script
    script_dir = Path(__file__).resolve().parent
    reproduce_src = f"""#!/usr/bin/env python3
\"\"\"Standalone reproducible render script for {stem}.\"\"\"
import sys
from pathlib import Path

SCRIPTS_DIR = Path({repr(str(script_dir))})
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from chart_engine import render_from_spec

if __name__ == "__main__":
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    render_from_spec({repr(str(spec_p))}, out_dir, presets_dir={repr(str(presets_dir))})
"""
    reproduce_file.write_text(reproduce_src, encoding="utf-8")

    return {
        "svg": str(svg_file),
        "pdf": str(pdf_file),
        "png": str(png_file),
        "trace_map": str(trace_map_file),
        "font_report": str(font_report_file),
        "layout_report": str(layout_report_file),
        "reproduce_script": str(reproduce_file),
        "warnings": render_warnings,
        "font_passed": font_cov["passed"],
        "layout_passed": layout_report["passed"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render scientific charts from a declarative chart_spec.json.")
    parser.add_argument("--spec", required=True, help="Path to chart_spec.json")
    parser.add_argument("--out-dir", required=True, help="Directory for rendered outputs")
    parser.add_argument("--presets-dir", default=None, help="Optional presets directory")
    args = parser.parse_args()

    res = render_from_spec(args.spec, args.out_dir, presets_dir=args.presets_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
