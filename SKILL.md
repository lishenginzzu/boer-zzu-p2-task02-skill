---
name: "第二题-v1"
description: >
  Generate, edit, and verify publication-grade scientific data charts from real
  source tables (CSV/TSV/XLSX/JSON) while preserving cell-level bidirectional
  traceability, editable vector text (SVG/PDF), CJK/Greek glyph coverage, and
  contract-safe JSON delivery. Use when creating or editing bar, line, scatter,
  box, violin, pie, or multi-panel figures, adapting journal styles, or auditing
  labels, units, error bars, and legends. Do not choose statistical tests,
  recalculate significance, or fabricate missing values or baselines.
metadata:
  version: "1.0.0"
  competition: "Bohrium ZZU P2 / challenge-1bd90d8a (source_value_chart)"
  python: ">=3.8 (stdlib fallback included for data/SVG/PNG/delivery helpers)"
---

# 第二题-v1：科研数据图表生成与编辑 Skill

## 1. 任务边界与硬性约束

- **只负责**：从真实源表/实验记录/统计结果生成科研数据图表、按工单调整样式与布局、核查标注与单位、建立图元到源单元格的双向追溯、导出可编辑矢量源文件与高分辨率预览。
- **不负责（严格禁止）**：代选统计检验方法、重算 p 值或显著性、编造缺失数据/样本量/科学实体、将相关性解释为因果关系、伪造对照基线或评测结果。
- **补充条款（`source_value_chart` & `figure03`）**：
  - 图上每个数值必须来自真实输入源表或工单明确指定来源，禁止硬编码示例数值、静默删行或把缺失值悄悄填为 `0`。
  - 若任务涉及 `figure03` 或原始生物学参考来源，必须使用并如实记录输入提供的原始生物学来源。
- **运行预算与容灾**：平台预算为 **64 次模型请求 / 900 秒 / 16384 tokens**。**第 1 轮读完输入后立即创建 `/app/output/result.json` 骨架**；约第 45 次请求或 700 秒时停止非必要美化，优先完成可编辑图稿、预览、质检与契约交付。

---

## 2. 六步闭环执行工作流

所有内置脚本位于 `/skills/weekly-skill/scripts/`（若在本机调试则为当前 Skill 根目录 `scripts/`）。

### Step 1：环境探测与契约骨架（第 1 轮）
1. 读取 `/input/case.json`、`task.md`、`environment/resources.yaml` 及工单文件。
2. 探测运行环境可用库与字体，并**立即原子生成 `result.json` 骨架**（原样保留 `output_contract` 全部键与 `case_id`）：
```bash
python3 /skills/weekly-skill/scripts/probe_env.py \
  --resources /app/environment/resources.yaml \
  --case /input/case.json \
  --out /app/work/env_report.json

python3 /skills/weekly-skill/scripts/build_delivery.py \
  --mode skeleton \
  --case /input/case.json \
  --output-dir /app/output
```

### Step 2：源数据画像与异常预警（第 2 轮）
对每个真实输入数据表运行 `inspect_data.py`（若输入是 PDF/文档，先用真实解析工具提取，不得凭空假定已有答案层）：
```bash
python3 /skills/weekly-skill/scripts/inspect_data.py \
  --input /input/data.csv \
  --out /app/work/data_profile.json
```
- 记录输出中的文件 `sha256`、物理行号（CSV/TSV 含表头第 1 行、数据从第 2 行起；XLSX 含工作表名）、单位/希腊符号与 `warnings`（缺值 `missing_values`、量级跨度 `extreme_scale_span`、长标签 `long_labels`、混合类型 `mixed_types`）。

### Step 3：声明式图表规格与样式绑定（第 3 轮）
编写 `/app/work/chart_spec.json`（参考 `presets/journals.json` 与 `presets/palettes.json`）：
- `journal_preset`：`nature` / `science` / `cell` / `ieee` / `acs` / `cn_journal` / `presentation`
- `column_width`：`single` / `one_and_half` / `double`
- `palette`：`okabe_ito` / `npg` / `wong` / `tol_bright` / `viridis_discrete` / `grayscale_safe`
- 每个 `panel` 必须显式绑定 `data_file`、`x_col`、`y_col`（以及可选 `group_col`、`error_col`、`error_type`、`n_col`、`unit`、`y_scale`、`annotations`）。
- 仅在源表/工单明确给出时才标注 `error_type`（`SD`/`SEM`/`CI95`）、显著性括号与样本量 `n`；缺失则留空并在 `exceptions` 说明。

### Step 4：防乱码可编辑渲染与早落盘（第 4 轮）
优先使用 `chart_engine.py` 直接生成 `.svg`（`<text>` 可编辑）、`.pdf`（`pdf.fonttype=42` 直接导出，避免 SVG→PDF 转丢中文字体）、`.png`（≥300 DPI）、`*_trace_map.json`、`*_font_report.json`、`*_layout_report.json` 和可独立重跑的 `*_reproduce.py`：
```bash
python3 /skills/weekly-skill/scripts/chart_engine.py \
  --spec /app/work/chart_spec.json \
  --out-dir /app/output
```
> **定制图型混合路径**：若遇到特殊定制图型需手写 Matplotlib 脚本，务必在脚本开头调用 `font_manager.configure_editable_rcparams()`，为每个数据图元调用 `artist.set_gid("panel-A__series-X__row-2__col-val")`，再用 `svg_group.py` 按前缀把图元包进 `<g id="...">` 系列层，并直接由 Matplotlib 导出 `.svg` / `.pdf` / `.png`。

### Step 5：双向溯源核验与六大类自动化质检（第 5 轮）
运行 `audit_chart.py`（内部自动调用 `trace_svg.py` 复核每个 SVG ID 与源表单元格数值）：
```bash
python3 /skills/weekly-skill/scripts/audit_chart.py \
  --spec /app/work/chart_spec.json \
  --svg /app/output/figure.svg \
  --png /app/output/figure.png \
  --pdf /app/output/figure.pdf \
  --trace-map /app/output/figure_trace_map.json \
  --font-report /app/output/figure_font_report.json \
  --layout-report /app/output/figure_layout_report.json \
  --out /app/work/audit_report.json
```
- **任一项为 `fail` 时禁止宣称完成**：按返回的具体 `issues` 只修改 `/app/work/chart_spec.json`（或定制脚本）并记录到 `/app/work/edits.json`，重新渲染与复检。
- 支持随时双向反查：
  - 图元 → 源表：`trace_svg.py --trace-map ... --query-id panel-A__series-Control__row-2__col-mean_val`
  - 源行 → 图元：`trace_svg.py --trace-map ... --query-row 2`

### Step 6：契约安全交付（第 6 轮）
```bash
python3 /skills/weekly-skill/scripts/build_delivery.py \
  --mode finalize \
  --case /input/case.json \
  --output-dir /app/output \
  --spec /app/work/chart_spec.json \
  --audit /app/work/audit_report.json \
  --trace-map /app/output/figure_trace_map.json \
  --edits /app/work/edits.json
```
- 验证 `/app/output/result.json` 可被 `json.loads` 解析、完整保留原始 `case_id` 与 `output_contract` 全部键；同时检查 `/app/output/provenance.json` 已记录数据哈希、版本与异常边界。

---

## 3. 常见异常快速处置

| 异常场景 | 处置规则（详见 [error_handling_playbook.md](references/error_handling_playbook.md)） |
|---|---|
| 缺列 / 空值 / NaN | 诚实跳过空行，绝不静默补 `0`；在 `result.json` 如实登记缺失行与 `partial` 状态 |
| 中文方框 / 缺上标 `¹`/`⁻` | 用 `font_manager.py` 探测 CJK 栈；上标/指数改写为 Matplotlib mathtext（如 `$10^{-3}$`） |
| PDF 丢中文 | 必须由 Matplotlib 直接 `savefig(..., format='pdf')` 导出，禁用纯 Python SVG→PDF 转换 |
| 长标签 / 图例遮挡 | 优先用 `barh`、自动换行或旋转；根据 `layout_report.json` 碰撞对调宽画布或移至图外 |
| 量级跨度 ≥ 1000× | 对正值系列切 `y_scale: "log"` 并标注，或拆分子面板；不截断零基准柱状图 |
| `openpyxl` / `pypdf` 缺失 | `inspect_data.py` 与 `audit_chart.py` 内置纯标准库降级读取，但会如实记录降级说明 |
| 缺乏真实同源基线 | 禁止伪造对比提升率；只报告可核验的本轮实测指标 |

---

## 4. 渐进式参考文档与示例

- 图型选择、误差线诚实编码与科学实体规范：[references/chart_selection_and_encoding.md](references/chart_selection_and_encoding.md)
- 六大类质检清单与人工复核要点：[references/audit_checklist.md](references/audit_checklist.md)
- 七类典型异常恢复手册：[references/error_handling_playbook.md](references/error_handling_playbook.md)
- 与基线/通用库/开源 Skill 对比及边界：[references/innovation_and_boundaries.md](references/innovation_and_boundaries.md)
- 依赖版本、字体与色板出处：[references/dependencies_and_sources.md](references/dependencies_and_sources.md)
- **最小合成示例**（非平台正式案例）：[examples/README_EXAMPLES.md](examples/README_EXAMPLES.md)
