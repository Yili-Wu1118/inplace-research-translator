# inplace-research-translator

**把外文研报 PDF 就地译成中文，版式不动。**

英文（或日、德等外文）的研究报告，逐块读原文、逐块写回中文。位置、字号层级、图表、色块、页码、脚注都不动——产出一份和原件同版式的中文 PDF。不重排、不删段，也不是中英对照稿。

## 它做什么

- 多栏、侧栏、彩底引文块、图表标签、页眉页脚、脚注上标、参考文献——典型研报版式
- 被版式切开的一句话（左栏底→右栏顶、上页底→下页顶）按「链」处理：合并翻译，再按原断点切回
- **字族、字重跟随原文**：原文字重是 Light 就排 Light，标题是衬线就排衬线，不改变原文的强调层级
- 项目符号悬挂缩进、脚注上标编号（`<sup>`）、斜体（合成倾斜）
- 交付前两道体检：`verify_layout.py`（版式）+ `check_seams.py`（跨栏/跨页接缝）

## 它不做什么

- 扫描件 / 图片版 PDF（没有文字层，需要 OCR——本技能不含）
- 中英对照、投研导读、摘要——它输出的是纯中文的原位译本
- 只要摘要或要点、不在意版式的场景，直接做文本翻译即可

## 安装

需要 Python 3.11 / 3.12（64 位）+ `pymupdf`（<2）+ `fonttools`，还要下载两份 Noto 可变字体放进 `assets/fonts/`。三步：

```bash
python -m pip install pymupdf fonttools
# 下载字体，见 INSTALL.md 第 4 节
python scripts/selftest.py     # 末行 ALL OK 即可用
```

完整步骤、不同宿主的落位方式、字体下载地址见 **[INSTALL.md](INSTALL.md)**。

## 使用

把 PDF 发给智能体，说一句：

> 把这个 PDF 逐段译成中文，保持原有版式和位置，输出中文 PDF

智能体按 `SKILL.md` 里的五步走：`extract_pdf.py` → `build_spec.py` → 写 `zh.json` → `render_inplace.py` → `verify_layout.py` / `check_seams.py`。

第一次建议拿 2–3 页的短报告试，确认观感再上长篇。

## 目录结构

```
inplace-research-translator/
├── SKILL.md              ← 技能本体（智能体读这个）
├── INSTALL.md            ← 安装手册
├── README.md             ← 本文件
├── CHANGELOG.md          ← 版本记录
├── LICENSE               ← MIT
├── requirements.txt
├── references/
│   └── terminology-gov.md   ← 政务 / 政策术语对照表
├── scripts/              ← 抽取 / 版式清单 / 原位回填 / 版式校验 / 接缝体检 / 自检
└── examples/             ← 一页样例，验证装好没有
```

字体（`assets/fonts/`，不入库）与虚拟环境不进版本库，见 `.gitignore`。

## 已知限制

- 交付前请人工看一眼成品：扫描件不支持；超大描边标题、复杂图表轴、目录页等特殊版式可能需要按 `spec.json` 手动微调坐标。
- 首次用某家机构的新版式，建议先拿 2–3 页试跑再上全篇。
- 字体名缺失或乱码时（Type3 子集等）会回落按角色的兜底字体，日志会打印「字族回落 N 条」。

## 许可

[MIT](LICENSE) © 2026 Yili Wu。

使用的 Noto 字体为 SIL Open Font License 1.1，不在本仓库内，需按 `INSTALL.md` 自行下载。
