# 七类典型异常与恢复手册

## 1. 缺列或表头重复（`duplicate_headers` / `missing_columns`）
- **表现**：`inspect_data.py` 报告缺列或重复列名。
- **处置**：绝不猜测列名或编造列；检查是否存在多行合并表头或前导说明行，若确实缺失则降级为 `partial` 并在 `result.json` 的 `exceptions` 列出缺失字段。

## 2. 空值 / NaN / 非数值混杂（`missing_values` / `mixed_types`）
- **表现**：数据列含 `NA`、`--`、`<LOD` 或空白。
- **处置**：`chart_engine.py` 自动跳过空值并在 `panels[].skipped_missing_rows` 记录行号；如含 `<LOD` 等定性描述，须在图表注记或 `provenance.json` 中如实声明，不擅自改写成具体数值。

## 3. 极端量级跨度（`extreme_scale_span` ≥ 1000×）
- **表现**：高低组相差三个数量级以上，低值柱子压成一条线。
- **处置**：若所有值为正且工单允许，将 `y_scale` 设为 `"log"` 并在 `y_label` 注明 `(log scale)`；否则拆分为高/低值两个面板并注明坐标差异。

## 4. 长标签与轴刻度拥挤（`long_labels`）
- **表现**：x 轴类别名超过 14 字符或类别多于 6 个导致互相挤压。
- **处置**：`chart_engine.py` 会自动换行并适度旋转；更佳方案是将 `type` 改为 `"barh"`（水平条形图）或调宽 `column_width` 为 `"double"`。

## 5. 中文字体缺失 / 上下标方框（`missing_glyphs`）
- **表现**：容器缺中文系统字体，或 `Microsoft YaHei` / `Noto Sans SC` 缺少 `U+207B`（`⁻`）、`U+00B9`（`¹`）。
- **处置**：先运行 `font_manager.py --prefer-cjk --check-text "..."` 定位缺字码位；对上标/下标一律改用 Matplotlib mathtext（`$10^{-3}$`）；若容器完全无任何 CJK 字体，则在 `exceptions` 如实登记缺字体，不隐瞒乱码。

## 6. 文本 / 图例碰撞遮挡（`layout_report.overlaps` 非空）
- **表现**：图例压住数据点、标题压住面板编号 `A`/`B`。
- **处置**：设置 `legend.loc` 为 `"upper right"`/`"lower right"` 或图外顶部，增大 `height_mm` 或减少图例字号后重跑 `chart_engine.py`。

## 7. PDF 丢失文本或导出器缺失
- **表现**：纯 Python SVG→PDF 转换后中文变成方框，或容器缺少外部 `cairosvg`/`resvg`。
- **处置**：始终使用 Matplotlib 原生 `fig.savefig(..., format="pdf")`（已强制 `pdf.fonttype=42`）；如某些极端环境某格式导出失败，保留真实已成功的 `.svg`/`.png` 并在 `exceptions` 如实说明失败格式及原因。
