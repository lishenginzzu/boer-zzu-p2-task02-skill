# 最小调用示例（仅作合成示例，非平台正式案例答案）

> **声明**：本目录中的 `sample_data.csv` 与 `sample_chart_spec.json` 均为本地编写的**合成示例**，仅用于演示 `第二题-v1` 的调用方法与验证脚本链路，**不是**竞赛平台的正式案例、隐藏测试或预设对照。

## 包含文件

- `sample_data.csv`：合成的生物实验指标表（含中英文标签、`IL-6`、`μM`、`n`、显著性标注）。
- `sample_chart_spec.json`：Nature 双栏双面板图表声明式规格（Panel A：分组柱状图 + SD 误差线 + 显著性括号；Panel B：剂量效应折线图 + SD 误差线）。
- `run_example.py`：一键演示完整 6 步流程（画像 → 骨架 → 渲染 → 六维质检 → 契约打包），输出写入指定的 `--out-dir`，绝不污染 Skill 目录。

## 运行方式

```bash
PYTHONDONTWRITEBYTECODE=1 python examples/run_example.py --out-dir /tmp/chart_demo
```
