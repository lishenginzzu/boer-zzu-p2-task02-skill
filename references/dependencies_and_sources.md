# 依赖版本、字体栈、预设与学术出处

## 1. Python 运行依赖与优雅降级策略

| 依赖 | 用途 | 缺失时的内置降级行为 |
| --- | --- | --- |
| Python >= 3.8 | 全流程脚本运行 | 必需 |
| `matplotlib` | 矢量 SVG/PDF 与高分辨率 PNG 渲染、FT2Font 字形检查 | 核心绘图引擎依赖；纯校验/打包脚本可在无 `matplotlib` 下运行 |
| `numpy` | 坐标数组与误差计算 | 核心绘图引擎依赖 |
| `openpyxl` | 读取 `.xlsx` 工作簿与单元格 | `inspect_data.py` 内置 `zipfile` + `xml.etree.ElementTree` 纯标准库 `.xlsx` 解析兜底 |
| `pypdf` | 读取导出 PDF 的文本层与页数 | `audit_chart.py` 内置 PDF 头部与 `/Font` 对象字节流基础校验兜底 |
| `pandas` / `seaborn` | 非必需 | 所有核心流程均不强依赖 `pandas` 或 `seaborn`，降低容器缺包风险 |

## 2. 字体回退栈与出处

- **Latin 优先栈**：`Arial` → `Helvetica` → `Liberation Sans` → `Nimbus Sans` → `DejaVu Sans`
- **CJK 回退栈**：`Noto Sans CJK SC` → `Noto Sans SC` → `Source Han Sans SC` → `WenQuanYi Micro Hei` → `WenQuanYi Zen Hei` → `Microsoft YaHei` → `SimHei` → `PingFang SC` → `Arial Unicode MS`
- **可编辑配置**：
  - `svg.fonttype = 'none'`：输出真 `<text>` 元素而非几何 `<path>`，可在 Inkscape / Adobe Illustrator 中直接双击改字。
  - `pdf.fonttype = 42` / `ps.fonttype = 42`：嵌入 TrueType 字体子集，确保出版级 PDF 文本层完整。

## 3. 期刊版面预设出处（`presets/journals.json`）

- **Nature**：单栏 89mm / 1.5栏 120mm / 双栏 183mm，推荐无衬线 6–8pt，300 DPI 起。
- **Science**：单栏 55mm / 1.5栏 120mm / 双栏 175mm。
- **Cell**：单栏 85mm / 1.5栏 114mm / 双栏 174mm。
- **IEEE Transactions**：单栏 3.5 in (88.9mm) / 双栏 7.16 in (181.9mm)，600 DPI。
- **ACS Publications**：单栏 84mm / 双栏 178mm，600 DPI。

## 4. 色盲友好色板出处（`presets/palettes.json`）

- `okabe_ito`：Okabe, M. & Ito, K. (2008), *Color Universal Design (CUD)*.
- `wong`：Wong, B. (2011), *Points of view: Color blindness*, Nature Methods 8(6), 441.
- `tol_bright`：Paul Tol (2021), *Colour Schemes*, SRON/EPS/TN/09-002.
- `npg`：参考 `ggsci` Nature Publishing Group 配色方案。
- `viridis_discrete`：Smith, van der Walt & Firing (2015), 感知均匀与灰度单调色图。
