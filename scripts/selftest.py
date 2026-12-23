# -*- coding: utf-8 -*-
"""selftest.py —— 装完跑一次，确认这台机器能出中文 PDF。

用法：
    python scripts/selftest.py          # 在当前目录生成 _selftest/ 并自检
    python scripts/selftest.py --keep   # 保留中间产物，便于排查

退出码：0 = 全部通过；1 = 有环节失败（会打印原因）。
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
FONT_DIR = os.path.join(PKG, "assets", "fonts")


def line(msg=""):
    print(msg, flush=True)


def ok(name, detail=""):
    line(f"  [OK]   {name}" + (f"  —— {detail}" if detail else ""))


def bad(name, detail=""):
    line(f"  [FAIL] {name}" + (f"  —— {detail}" if detail else ""))


def check_env():
    line("1) 运行环境")
    line(f"     Python {platform.python_version()}  ({platform.system()} {platform.machine()})")
    v = sys.version_info
    if v < (3, 9):
        bad("Python 版本", "需要 3.9+，建议 3.12")
        return False
    if v[:2] not in {(3, 11), (3, 12)}:
        line(f"     ! 建议 3.11/3.12，当前 {v.major}.{v.minor}，多数情况仍可用")
    ok("Python 版本", f"{v.major}.{v.minor}")
    return True


def check_deps():
    line("2) 依赖")
    good = True
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            bad("pymupdf", "未安装：python -m pip install pymupdf fonttools")
            return False
    ok("pymupdf", getattr(fitz, "__version__", "unknown"))
    try:
        import fontTools
        ok("fonttools", fontTools.version)
    except ImportError:
        bad("fonttools", "未安装：同上一条命令")
        good = False
    return good


def check_fonts():
    line("3) 中文字体")
    found = {}
    for key, name, envk in (("sans", "NotoSansSC-VF.ttf", "REPORT_ZH_SANS_VF"),
                            ("serif", "NotoSerifSC-VF.ttf", "REPORT_ZH_SERIF_VF")):
        p = os.environ.get(envk) or os.path.join(FONT_DIR, name)
        if os.path.exists(p):
            found[key] = (p, f"{os.path.getsize(p) / 1048576:.1f} MB")
    if len(found) == 2:
        for k, (p, sz) in found.items():
            ok(f"字体 {k}", f"{os.path.basename(p)} ({sz})")
        return True
    for k in ("sans", "serif"):
        if k not in found:
            bad(f"字体 {k}", "缺失；会回落到系统字体，观感变差")
    line("     处理：把 NotoSansSC-VF.ttf / NotoSerifSC-VF.ttf 放到 assets/fonts/（下载见 INSTALL.md 第 4 节）")
    return False


def make_sample(path):
    """造一页假研报：标题 + 正文 + 图表标题 + 页脚，用来跑通全链路。"""
    import pymupdf as fitz
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 90), "The Agentic AI Paradox", fontsize=24, fontname="helv")
    page.insert_text((60, 120), "A self-test sample for inplace-research-translator",
                     fontsize=11, fontname="helv")
    body = ("Agents already move money and approve decisions, raising the stakes "
            "for human oversight. Forty-one percent of organizations allow AI agents "
            "to make material business decisions, while fifty-five percent cite "
            "reliability as a barrier to deployment.")
    y = 160
    for _ in range(3):
        page.insert_textbox(fitz.Rect(60, y, 535, y + 60), body, fontsize=10, fontname="helv")
        y += 70
    page.insert_text((60, 400), "Figure 1. Share of organizations using agents",
                     fontsize=9, fontname="hebo")
    for i, label in enumerate(("Low-risk internal tasks", "Financial transactions",
                               "Signing contracts")):
        page.insert_text((70, 430 + i * 22), label, fontsize=8.5, fontname="helv")
        page.insert_text((360, 430 + i * 22), f"{29 + i * 6}%", fontsize=8.5, fontname="helv")
    page.insert_text((360, 800), "The agentic AI paradox: control isn't a brake; "
                                 "it's an accelerator  |", fontsize=7, fontname="helv")
    page.insert_text((560, 800), "1", fontsize=7, fontname="helv")
    doc.save(path)
    doc.close()


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def check_pipeline(workdir, keep):
    line("4) 全链路（抽取 → 版式清单 → 回填 → 接缝体检）")
    os.makedirs(workdir, exist_ok=True)
    sample = os.path.join(workdir, "sample.pdf")
    make_sample(sample)
    ok("生成样张", os.path.basename(sample))

    py = sys.executable
    rc, out = run([py, os.path.join(HERE, "extract_pdf.py"), sample, "--out", workdir], workdir)
    if rc != 0:
        bad("extract_pdf.py", out.strip().splitlines()[-1] if out.strip() else "")
        return False
    ok("extract_pdf.py")

    rc, out = run([py, os.path.join(HERE, "build_spec.py"), sample, "--work", workdir], workdir)
    if rc != 0:
        bad("build_spec.py", out.strip().splitlines()[-1] if out.strip() else "")
        return False
    ok("build_spec.py")

    spec = json.load(open(os.path.join(workdir, "spec.json"), encoding="utf-8"))
    zh = {x["id"]: "这是自检用的占位译文，用来确认中文字体与回填坐标都正常。"
          for x in spec if x.get("id")}
    json.dump(zh, open(os.path.join(workdir, "zh.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    ok("生成占位译文", f"{len(zh)} 条")

    out_pdf = os.path.join(workdir, "selftest_zh.pdf")
    rc, out = run([py, os.path.join(HERE, "render_inplace.py"), sample, "--work", workdir,
                   "--out", out_pdf, "--footer-zh", "自检页脚 ｜"], workdir)
    if rc != 0 or not os.path.exists(out_pdf):
        bad("render_inplace.py", out.strip().splitlines()[-1] if out.strip() else "")
        return False
    ok("render_inplace.py", f"{os.path.getsize(out_pdf) / 1048576:.2f} MB")

    import pymupdf as fitz
    doc = fitz.open(out_pdf)
    text = doc[0].get_text()
    doc.close()
    han = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if han < 20:
        bad("产物含中文", f"只找到 {han} 个汉字")
        return False
    ok("产物含中文", f"{han} 个汉字 / {len(text)} 字符")

    # 接缝体检：样张是单栏单页，本不该检出续句；这里主要验证新模块能跑通
    rc, out = run([py, os.path.join(HERE, "check_seams.py"),
                   "--work", workdir, "--zh", "zh.json"], workdir)
    if rc == 0:
        ok("check_seams.py", "未检出跨栏/跨页续句（符合预期）")
    elif rc == 1:
        bad("check_seams.py", "样张不应有接缝问题，却报了 FAIL")
        line(out.strip()[-400:])
        return False
    else:
        bad("check_seams.py", f"运行失败 (rc={rc})")
        line(out.strip()[-400:])
        return False

    # 版式体检：样张是占位译文，结论仅供参考，这里主要验证脚本能跑（含符号/底色等新检查）
    rc, out = run([py, os.path.join(HERE, "verify_layout.py"),
                   "--src", sample, "--out", out_pdf, "--work", workdir,
                   "--footer-zh", "自检页脚 ｜"], workdir)
    if rc == 0:
        ok("verify_layout.py", "无问题")
    elif rc == 1:
        ok("verify_layout.py", "运行正常（样张为占位译文，质检结论仅供参考）")
    else:
        bad("verify_layout.py", f"运行异常 (rc={rc})")
        line(out.strip()[-400:])
        return False

    if not keep:
        for f in ("sample.pdf", "selftest_zh.pdf", "source_text.md", "source_tables.md",
                  "blocks.json", "spec.json", "spec_listing.txt", "zh.json"):
            p = os.path.join(workdir, f)
            if os.path.exists(p):
                os.remove(p)
        for f in os.listdir(workdir):
            low = f.lower()
            if "seam" in low or "verify" in low or "report" in low:
                try:
                    os.remove(os.path.join(workdir, f))
                except OSError:
                    pass
    return True


def main() -> int:
    line("=" * 62)
    line(" inplace-research-translator 安装自检")
    line("=" * 62)
    ok_env = check_env()
    ok_dep = check_deps() if ok_env else False
    ok_font = check_fonts()
    line()
    if not (ok_env and ok_dep):
        line("结果：环境不完整，先按上面提示装依赖，再重跑。")
        return 1
    workdir = os.path.join(os.getcwd(), "_selftest")
    ok_pipe = check_pipeline(workdir, "--keep" in sys.argv)
    line()
    if ok_env and ok_dep and ok_pipe:
        if not ok_font:
            line("结果：功能可用，但字体回落到系统字体，成品观感会与作者不一致。")
        else:
            line("ALL OK —— 环境就绪，可以开始用了。")
        return 0
    line("结果：有环节失败，见上面 [FAIL]。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
