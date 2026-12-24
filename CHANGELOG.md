# 更新记录 / CHANGELOG

## v1.1.3 — 2026-12（Type3 字族识别；不要照抄原文的折行）

### 字体

- 从 Type3 字体的 `/FontDescriptor` 读 `/FontFamily`、`/FontName`、`/FontWeight`，补认字族与字重；
  PyMuPDF 1.25.x 的 span 名为 `Unnamed-T3` 时，用 `/Widths` 字宽指纹判断 sans / serif。
- 修 `face_key()` 用家族首字母做键的冲突（sans 与 serif 都是 s，同字重两族互相覆盖）。
- 可变字体没有的命名字重（如 800）取最近的已有实例。

### 提示词

- SKILL.md 写法约束新增第 18 条：不要照原文的折行位置插 `<br/>`，段落内换行交给渲染器。

## v1.1.2 — 2026-12（首个公开版本）

`inplace-research-translator` 的第一个公开版本，版本号承接内部版 v1.1.2。
本仓库只做一件事：把外文 PDF 研报逐块替换成中文，保留原版式。

### 功能

- 五步流程：`extract_pdf.py` → `build_spec.py` → 写 `zh.json` → `render_inplace.py` → `verify_layout.py` / `check_seams.py`
- **字族、字重跟随原文**（`--font-map source`，默认）；原文没有可识别的字体名时回落按角色的兜底映射
- `--weight-floor` 默认 `0`（不抬升字重）；**除非用户明确要求，不得自行调整**（见 SKILL.md「硬性规则（字体参数）」）
- 原文强调（Medium / Italic / Bold）落到译文：`<b>`、`<i>`、`<sup>`；上标脚注编号按 0.58 倍字号、0.34 倍基线抬升绘制
- 项目符号悬挂缩进；矢量圆点等装饰按新段落位置重新对位
- 换栏 / 跨页续句按「链」处理：合并翻译，再按原断点切回；`check_seams.py` 做接缝体检
- `verify_layout.py` 版式校验：层级条数、强调覆盖率、文字重叠、行首标点、图框外底色、孤立符号、成品体积
- 政务 / 政策术语对照表：`references/terminology-gov.md`
- `scripts/selftest.py` 一键自检：运行环境 / 依赖 / 中文字体 / 全链路

### 与内部版的差异

- 技能更名为 `inplace-research-translator`；
- 只保留「原位保真」模式；不再包含双语对照 Markdown 模式及其两份参考文档；
- 仓库不放字体与离线 wheel，改为首次安装时按 `INSTALL.md` 下载字体、用 pip 安装依赖。

### 已知边界

- 原文用的是 Type3 子集、字体名为空或乱码时认不出字族，会回落按角色的映射（日志打印「字族回落 N 条」）；不影响出字。
- 原文斜体需要在译文里写 `<i>…</i>` 才会用合成倾斜绘制。
- 扫描件（没有文字层）不支持，需要 OCR。
