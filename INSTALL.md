# 安装说明 / INSTALL

本文件写给**要安装这个技能的人**，也写给**替用户安装的智能体**。

## 0. 先明确「装好了」的标准

同时满足三条才算成功：

1. 整个文件夹被放到你的技能加载位置（或按宿主机制登记为一个技能）；
2. `python -c "import fitz, fontTools"` 无报错；
3. `python scripts/selftest.py` 最后一行输出 **`ALL OK`**。

缺哪一条就回到对应步骤补；全过之后，执行第 6 节向用户回话。

---

## 1. 落位：判断宿主，选一条路径

**先保留整个目录结构再复制**——`scripts/`、`references/` 是技能的一部分，只复制 `SKILL.md` 会缺能力。

### 路径 A —— 有 `skills` 目录（Claude Code、WorkBuddy 等）

```
检查是否存在： ~/.claude/skills/  或  <工作区>/.claude/skills/  或  <工作区>/skills/
把整个 inplace-research-translator/ 复制进去，得到
  <skills目录>/inplace-research-translator/SKILL.md
```

- **Claude Code**：`~/.claude/skills/<name>/SKILL.md`
- **WorkBuddy**：用它自己的 skills 目录（通常在用户目录下，或在设置里能看到路径）；找不到目录就用它的「导入技能 / 导入文件夹」功能选择本文件夹。

### 路径 B —— 有「技能 / 插件」配置界面（豆包、飞书 aily 等）

按平台流程建一个自定义技能：

| 平台字段 | 填什么 |
|---|---|
| 技能名称 | `inplace-research-translator` |
| 技能描述 | 用 `SKILL.md` frontmatter 里 `description` 的原文 |
| 执行指令 / 提示词 | **`SKILL.md` 的正文**（从 `# 原位保真研报翻译` 开始的全部内容） |
| 参考文档 | 上传 `references/terminology-gov.md` |
| 脚本 / 附件 | 上传 `scripts/` 下的 `.py`（平台不支持附件则跳到第 7 节降级） |

### 路径 C —— 完全没有技能机制（纯对话类）

把整个文件夹放到一个固定、可读的位置，例如 `<工作区>/skills/inplace-research-translator/`，并在每次任务开始时先读一遍 `SKILL.md`，把它当操作手册。提醒用户：这种用法不会自动触发，需要每次明确说「用 inplace-research-translator 做」。

---

## 2. 装 Python（如果还没有）

需要 **Python 3.11 / 3.12（64 位）**。3.13 及以上多数可用（作者在 3.14 上跑过），但未做完整验证。

- Windows：到 https://www.python.org/downloads/ 下载安装包；安装时**务必勾选 `Add python.exe to PATH`**，再选 "Install Now"（个人目录，无需管理员）。
- macOS / Linux：用系统包管理器或 python.org 安装包，确认 `python3 -V` 可用。

验证（新开一个终端窗口）：

```bash
python -V
```

---

## 3. 装依赖

在技能根目录执行：

```bash
python -m pip install pymupdf fonttools
```

国内网络较慢时可用镜像：

```bash
python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pymupdf fonttools
```

验证：

```bash
python -c "import fitz, fontTools; print(fitz.__doc__, fontTools.version)"
```

注意：

- **不要装 PyMuPDF 2.x**：它会连带 onnxruntime / numpy / pymupdf-layout 等 60MB+ 依赖，本技能用不到。`requirements.txt` 已限制 `<2`。
- 本技能不含离线 wheel 包；没有网络时，请让管理员提前把 `pymupdf` 与 `fonttools` 的 wheel 拷来离线安装。

---

## 4. 字体（需要自己下载）

本仓库不放字体文件（两份合计约 43MB）。在技能根目录建 `assets/fonts/`，下载两份 **Noto 可变字体**并**改成固定的文件名**：

| 保存为 | 来源（Google Fonts 官方仓库，SIL OFL 1.1） |
|---|---|
| `assets/fonts/NotoSansSC-VF.ttf` | https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf |
| `assets/fonts/NotoSerifSC-VF.ttf` | https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf |

PowerShell：

```powershell
New-Item -ItemType Directory -Force assets\fonts
curl.exe -L -o "assets\fonts\NotoSansSC-VF.ttf" "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"
curl.exe -L -o "assets\fonts\NotoSerifSC-VF.ttf" "https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf"
```

macOS / Linux：

```bash
mkdir -p assets/fonts
curl -L -o assets/fonts/NotoSansSC-VF.ttf "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"
curl -L -o assets/fonts/NotoSerifSC-VF.ttf "https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf"
```

下完检查大小（应为十几 MB / 二十几 MB，不是几百字节的网页）；也可从 Google Fonts 网站搜 "Noto Sans SC" / "Noto Serif SC" 下载，再改名为上表的文件名。

说明：

- `render_inplace.py` **优先**用 `assets/fonts/` 下的这两份；缺失时才回落系统字体（Windows：微软雅黑 / 宋体；macOS：PingFang / Songti）——能出 PDF，但字形与预期不同。
- 也可用环境变量强制指定（此时 selftest 同样认）：

```bash
REPORT_ZH_SANS_VF=/path/to/NotoSansSC-VF.ttf
REPORT_ZH_SERIF_VF=/path/to/NotoSerifSC-VF.ttf
```

---

## 5. 自检

在技能根目录执行：

```bash
python scripts/selftest.py
```

它会打印四段结果（运行环境 / 依赖 / 中文字体 / 全链路），并在造出来的假研报上跑完「抽取 → 版式清单 → 回填 → 校验」。最后一行必须是：

```
ALL OK —— 环境就绪，可以开始用了。
```

若失败，加 `--keep` 保留中间产物便于排查：

```bash
python scripts/selftest.py --keep
```

---

## 6. 回话给用户

> 装好了，自检通过（Python x.x / pymupdf x.x / 字体就位）。
> 以后把英文 PDF 发我，说一句「把这个 PDF 逐段译成中文，保持原有版式和位置，输出中文 PDF」就行。
> 第一次跑建议先用 2–3 页的报告试，确认观感没问题再上长报告。

同时告诉用户三件事：

- 产物默认写在**当前工作区**下的 `翻译产出/<机构或作者>_<主题>_<日期>/`；
- 生成 PDF 时原文件只读、不会被改动，产物是新文件；
- 若提示「目标文件被占用」，是 PDF 阅读器开着，关掉重试最后一步即可。

---

## 7. 降级路径

| 缺什么 | 还能做什么 | 怎么告诉用户 |
|---|---|---|
| 没有 Python / 装不上依赖 | 只能人工翻译或做文本稿，出不了原位 PDF | 「这台机器缺 Python 依赖，没法生成原位中文 PDF。」 |
| 有 Python，但宿主不能执行命令 | 让用户自己在命令行跑 `scripts/` 里的脚本 | 给出命令让用户复制执行 |
| 宿主不能读写本机文件 | 产物只能落在沙箱里 | 让用户下载产物后自行保存 |
| 扫描件（无文字层） | 抽取结果为空 | 需要 OCR，或请用户提供可选中文字的版本 |

---

## 8. 失败对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: No module named 'fitz'` | 没装 pymupdf | 回到第 3 节 |
| `python` 不是内部或外部命令 | 装 Python 时没勾 "Add python.exe to PATH" | 重装并勾选，或改用 `py -3.12` |
| 自检「字体」一项 `[FAIL]` | `assets/fonts/` 里缺两个 TTF | 按第 4 节下载并改名 |
| `render_inplace.py` 报「找不到中文字体」 | 字体缺失且系统也没有中文字体 | 同第 4 节，或设环境变量 |
| 产物里出现「□□」方框 | 系统回落字体缺字，或译文里混入了控制字符 | 确认 `assets/fonts/` 生效；检查 zh.json 对应条目 |
| `ModuleNotFoundError: No module named 'fontTools'` | 只装了 pymupdf | `pip install fonttools` |
| 生成的 PDF 体积异常大（几十上百 MB） | 装成了 PyMuPDF 2.x 或未做子集化 | 降级到 `pymupdf<2` 后重跑 |
| 字体下载后只有几百字节 / 打不开 | 下到的是 HTML 页面不是字体 | 用第 4 节的 curl 命令，或从 Google Fonts 页面下载 |
