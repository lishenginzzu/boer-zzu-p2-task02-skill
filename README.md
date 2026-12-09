# 第二题-v1：科研数据图表生成与编辑 Skill

面向 Bohrium 郑州大学第二期赛题 02（`challenge-1bd90d8a`，补充工单 `source_value_chart`）设计的高分科研数据图表 Skill。目标是在受限容器预算内，稳定完成**真实源表读取 → 期刊级排版绘图 → 双向图元溯源 → 防乱码可编辑矢量/预览导出 → 六维自动化质检 → 契约安全交付**全闭环。

## 核心能力

1. **零硬编码数据驱动**：所有数值直接读取 CSV / TSV / XLSX / JSON 源表（含无 `openpyxl` 时的标准库 XLSX 降级读取），保留 1-based 物理行号与 SHA-256 指纹。
2. **双层语义 SVG ID 与双向溯源**：在 SVG 中注入值级 ID（`panel-{id}__series-{s}__row-{r}__col-{c}`）与系列级 `<g id="...">` 图层，生成 `*_trace_map.json`，支持从图元反查源单元格、从源行正查图元，并做 `1e-6` 容差数值回检。
3. **字体防乱码与真可编辑导出**：强制 `svg.fonttype = 'none'` 与 `pdf.fonttype = 42`，渲染前用 FreeType `get_charmap()` 逐字预检中英文、希腊符号与上下标覆盖；直接由 Matplotlib 导出 PDF 文本层，避免 SVG→PDF 丢失中文字形。
4. **六大类自动化质检门禁**：在 `audit_chart.py` 中自动核验科学实体（整词单位匹配）、空间防重叠（包围盒碰撞检测）、数据编码与溯源、图例语义（`series`/`categories`/`none`）与显著性标注、SVG 可编辑性、PNG/PDF 导出合规（解析 `IHDR`/`pHYs` DPI 与 PDF 文本层）。
5. **契约安全原子交付**：支持先建 `result.json` 骨架、后原子更新，完整保留 `/input/case.json` 的 `case_id` 与全部 `output_contract` 字段。

## 目录结构

```text
第二题-v1/
├── SKILL.md                          # Agent 入口指令与六步闭环工作流
├── README.md                         # 使用说明与工程结构
├── SUBMISSION.md                     # 好任务 / 好作品 / 好效果 / 边界说明
├── presets/
│   ├── journals.json                 # Nature/Science/Cell/IEEE/ACS/中文核心/汇报预设
│   └── palettes.json                 # Okabe-Ito/NPG/Wong/Tol/Viridis/灰度安全色板
├── scripts/
│   ├── probe_env.py                  # 环境、字体、resources.yaml 与 case.json 探测
│   ├── inspect_data.py               # 源表画像、SHA-256 与 5 类异常预警
│   ├── font_manager.py               # 可编辑 rcParams 与 FreeType 逐字覆盖检查
│   ├── chart_engine.py               # 声明式多面板科研图表渲染引擎
│   ├── svg_group.py                  # SVG 系列级 <g id="..."> 包装器
│   ├── trace_svg.py                  # SVG <-> 源表双向追溯校验与正反查询
│   ├── audit_chart.py                # 六大类自动化质检门禁
│   └── build_delivery.py             # 契约安全 result.json 与 provenance.json 构建器
├── references/                       # 图型编码、质检清单、异常手册、对比边界与依赖出处
├── examples/                         # 最小合成示例（明确标为示例，非正式案例答案）
└── tests/                            # 本地单元测试套件
```

## 快速上手

```bash
# 运行最小合成示例（输出到指定临时目录，不污染 Skill 目录）
python examples/run_example.py --out-dir /tmp/chart_demo

# 运行内置单元测试
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v
```

## 依赖与适用边界

- **推荐依赖**：Python >= 3.8、`matplotlib`、`numpy`（可选增强：`pandas`、`openpyxl`、`pypdf`）。当缺少 `openpyxl` 或 `pypdf` 时，`inspect_data.py` 与 `audit_chart.py` 会自动启用纯 Python 标准库降级路径。
- **边界声明**：本 Skill 不负责选择统计检验方法、重算 p 值或设计实验方案；未提供基线时不伪造对比增益。
