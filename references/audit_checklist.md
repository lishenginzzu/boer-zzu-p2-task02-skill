# 六大类质检清单（对应 `audit_chart.py`）

每次交付前必须全部满足以下六类检查；仅通过“文件存在”不能证明图表合格。

## 1. 科学实体（`scientific_entities`）
- [ ] 标题、轴标签、分组名中的基因名、蛋白名、化合物、物种拉丁名拼写与原始材料完全一致。
- [ ] 单位符号与量级（如 `μM`、`pg/mL`、`g`）在文本中以整词形式存在，无误匹配或截断。

## 2. 空间关系（`spatial_layout`）
- [ ] 多面板子图编号（`A`, `B`, `C`）位置整齐，无遮挡坐标轴标题。
- [ ] `layout_report.json` 中标题、轴标签、刻度标签与图例之间无像素级包围盒重叠。
- [ ] SVG 画布宽高与预设栏宽（如 Nature 单栏 89mm / 双栏 183mm）匹配。

## 3. 数据编码与溯源（`data_encoding`）
- [ ] `trace_svg.py` 核验通过：100% 的绘图数值与源表物理行/列误差 ≤ `1e-6`。
- [ ] `*_trace_map.json` 中每个 `element_id` 都能在 SVG XML 中真实定位。
- [ ] 误差线已标注 `SD`/`SEM`/`CI`，纵轴显示范围完整覆盖数据与误差棒，无异常截断。
- [ ] 缺失值未被静默替换为 `0`。

## 4. 图例与标注（`legends_and_annotations`）
- [ ] x/y 轴均具备清晰标签与单位（饼图除外）。
- [ ] 图例项数与语义匹配（`series` 按系列、`categories` 按类别、`none` 不冗余）。
- [ ] 工单要求的所有显著性标记与样本量 `n` 均已标注且来源可查。

## 5. 可编辑源文件（`editable_source`）
- [ ] SVG 中 `<text>` 节点数量 > 0，文字未被转曲为 `<path>`。
- [ ] SVG 中存在系列级 `<g id="...">` 分组层，方便 Illustrator/Inkscape 二次编辑。
- [ ] 全文无 `□`（`U+25A1`）或 `\ufffd` 乱码字符，`font_report.json` 字形覆盖 `passed: true`。

## 6. 导出合规（`export_compliance`）
- [ ] `.svg`、`.pdf`、`.png` 均真实存在且非空。
- [ ] PNG 实际解析 `IHDR` 像素尺寸与 `pHYs` 元数据 DPI ≥ 300，且非白底纯空白图。
- [ ] PDF 由绘图库直接导出，且文本层可检索到关键标题/轴标签。
