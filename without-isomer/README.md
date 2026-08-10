# 连续版 NUBASE2020 核素图

本项目直接读取 `nuclide-chart-materials\nubase2020.txt`，生成一张连续的标准
N-Z 核素图：

- 横轴：中子数 N
- 纵轴：质子数 Z
- 格内内容和配色参照 `核素图_中科大出版社_20250113.svg`
- 数据以材料文件夹中的新版 `nubase2020.txt` 为准
- 默认不绘制“仅有寿命上下界但质量未知”的蓝色圆形标记
- 保留“已发现但没有实验测量质量”的红色三角标记

## 直接运行

双击 `run_chart.bat`。

程序会自动读取：

```text
C:\Users\18124\Desktop\nuclide-chart-materials\nubase2020.txt
```

并生成：

- `nubase2020_continuous_chart.svg`
- `nubase2020_continuous_chart.pdf`（已验收的 A3 横向矢量版）
- `nubase2020_continuous_chart_preview.png`（整图预览）
- `cleaned_display_data.csv`
- `chart_stats.json`

SVG 是矢量文件，可以使用 Edge、Chrome、Inkscape 或 Illustrator 打开并任意放大。

## 命令行

```powershell
python draw_nuclide_chart.py "C:\path\nubase2020.txt" `
  --output nubase2020_continuous_chart.svg `
  --csv cleaned_display_data.csv `
  --stats chart_stats.json
```

不绘制红色未知质量三角：

```powershell
python draw_nuclide_chart.py nubase2020.txt --no-red-mass-markers
```

## 核素格内容

每个格子显示：

1. 左上：质量数 A
2. 右上：元素符号
3. 左侧：质量误差
4. 中下：半衰期
5. 底部：最多两条丰度或衰变分支；超过两条时使用 `...`

稳定核使用白字黑底。其余颜色依照正式矢量图的图例。

程序只使用 Python 标准库，不需要安装 ROOT、matplotlib、pandas 或 PyQt。
