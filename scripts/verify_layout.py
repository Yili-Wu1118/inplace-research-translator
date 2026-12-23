# -*- coding: utf-8 -*-
"""verify_layout.py —— 原位成品的版式/内容门禁，并可与「参考产物」逐级对照。

检查项（硬门禁）：
  1. 页数、页面尺寸与原件一致；
  2. 译文覆盖：spec 里每个条目（页脚除外）都能在成品里找到对应中文（按首 8 字比对，忽略空白）；
  3. 层级结构：按 spec 的 kind 统计各级条数（title/subtitle/heading/tabletitle/runin/caption/cell/footnote），
     与译文覆盖数逐级核对，缺级即报；
  4. 强调覆盖：原文 Medium/Italic/Bold 的片段，在对应条目译文里应有 <b> 标记（覆盖率 ≥ 90%）；
     斜体另做软提示（`.emph` 里 style=italic 的条目是否带 `<i>`），不作硬门禁；
  5. 字体白名单：只允许中文字体（NotoSansSC / NotoSerifSC 等，可用 --allow-font 追加）；
  6. 页脚已译：给了 --footer-zh 时，页面底部不应再有成段英文；
  7. 版面：文字块重叠 = 0、行首标点 = 0；
  7b. 孤立项目符号：每个深色小圆点（矢量图形）8pt 内要能找到同栏段落的**首行**，找不到即错位
      （段落做了纵向调整、圆点没跟着动；已被白色盖住的旧点不计）；
  7c. 图框外底色溢出：图表页图框左右各 1.5–8pt 的边带里不应有成片灰块（覆盖矩形越界的痕迹）；
  8. 体积：默认阈值 4 MB（--max-mb 可调）。
软门禁（与 --ref 参考 PDF 对比）：
  9. 页数、页面尺寸一致；标题层级直方图（字号桶）逐桶对比。

用法：
    python verify_layout.py --src 原文.pdf --out 成品.pdf --work _中间件 --zh zh.json \
        [--footer-zh "…"] [--ref 参考.pdf] [--max-mb 4]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

import fitz

CLOSE = "。，、；：）」』》〉】”’！？"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def strip_tags(s: str) -> str:
    return norm(re.sub(r"<[^>]+>", "", s or ""))


def heading_hist(doc, body_size: float) -> Counter:
    """按字号桶统计「比正文大」的 span，用于与原版/参考稿对照层级。"""
    hist = Counter()
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    if s["text"].strip() and s["size"] >= body_size + 0.8:
                        hist[round(s["size"] * 2) / 2] += 1
    return hist


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default="_中间件")
    ap.add_argument("--zh", default="zh.json")
    ap.add_argument("--footer-zh", default="")
    ap.add_argument("--ref", default=None)
    ap.add_argument("--max-mb", type=float, default=4.0)
    ap.add_argument("--allow-font", action="append", default=[])
    args = ap.parse_args()

    spec = json.load(open(os.path.join(args.work, "spec.json"), encoding="utf-8-sig"))
    zh_path = args.zh if os.path.isabs(args.zh) else os.path.join(args.work, args.zh)
    zh = json.load(open(zh_path, encoding="utf-8-sig"))
    src = fitz.open(args.src)
    out = fitz.open(args.out)

    problems, notes = [], []
    if src.page_count != out.page_count:
        problems.append(f"页数不一致：原文 {src.page_count} / 成品 {out.page_count}")
    for i in range(min(src.page_count, out.page_count)):
        a, b = src[i].rect, out[i].rect
        if abs(a.width - b.width) > 1 or abs(a.height - b.height) > 1:
            problems.append(f"第 {i+1} 页尺寸不一致：{a} vs {b}")

    flat = norm("".join(p.get_text() for p in out))

    # 2/3 覆盖与层级
    kinds = Counter()
    covered = defaultdict(int)
    missing = []
    footers = [it for it in spec if it.get("footer")]
    for it in spec:
        if it.get("footer"):
            continue
        kinds[it["kind"]] += 1
        z = zh.get(it["id"])
        if not z:
            missing.append(it["id"])
            continue
        key = strip_tags(z)[:8]
        if key and key in flat:
            covered[it["kind"]] += 1
        else:
            missing.append(it["id"])
    for k, n in kinds.items():
        if covered[k] < n:
            problems.append(f"{k}: 覆盖 {covered[k]}/{n}")
    if missing:
        notes.append(f"未覆盖 {len(missing)} 条：{missing[:8]}")

    # 4 强调覆盖
    emph_items = [it for it in spec if it.get("emph_lead")]
    hit = 0
    miss_bold = []
    for it in emph_items:
        z = zh.get(it["id"], "")
        if "<b>" in z:
            hit += 1
        else:
            miss_bold.append(it["id"])
    rate = hit / len(emph_items) if emph_items else 1.0
    if emph_items and rate < 0.9:
        problems.append(f"原文强调位置未加粗：{hit}/{len(emph_items)}（{rate:.0%}）")
    notes.append(f"原文段首强调 {len(emph_items)} 条，译文含加粗 {hit}（{rate:.0%}）"
                 + (f"；缺加粗：{miss_bold[:8]}" if miss_bold else ""))

    # 4b 斜体覆盖（软提示：中文常用「」代替斜体，不设硬门禁）
    ital_items = [it for it in spec
                  if any(e.get("style") == "italic" for e in (it.get("emph") or []))]
    if ital_items:
        hit_i = sum(1 for it in ital_items if "<i>" in (zh.get(it["id"]) or ""))
        notes.append(f"原文斜体片段 {len(ital_items)} 条，译文含 <i> {hit_i}"
                     f"（{hit_i / len(ital_items):.0%}）")

    # 5 字体白名单
    allow = ["notosanssc", "notoserifsc", "sourcehans", "simsun", "simhei", "microsoftyahei", "msyh"] + \
            [a.lower() for a in args.allow_font]
    fonts = Counter()
    for page in out:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for sp in l["spans"]:
                    if sp["text"].strip():
                        fonts[sp["font"]] += 1
    bad = [f for f in fonts if not any(a in f.lower().replace(" ", "") for a in allow)]
    if bad:
        notes.append(f"非白名单字体（可能是未替换的原文页脚/图内文字）：{bad}")

    # 6 页脚
    if args.footer_zh:
        for pno in range(out.page_count):
            page = out[pno]
            bottom = [l for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
                      if l["bbox"][1] > page.rect.height * 0.93]
            for l in bottom:
                t = "".join(s["text"] for s in l["spans"])
                if re.search(r"(?:[A-Za-z][A-Za-z'\-]*[ ,]){3,}[A-Za-z]", t):
                    problems.append(f"第 {pno+1} 页页脚仍有英文：{t.strip()[:40]}")
                    break

    # 7 版面
    over = 0
    for page in out:
        bs = [b for b in page.get_text("blocks") if b[6] == 0]
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                a, b = bs[i][:4], bs[j][:4]
                if min(a[2], b[2]) - max(a[0], b[0]) > 4 and min(a[3], b[3]) - max(a[1], b[1]) > 4:
                    over += 1
    if over:
        problems.append(f"文字块重叠 {over} 对")
    bad_head = [l for l in "".join(p.get_text() for p in out).split("\n")
                if l.strip() and l[0] in CLOSE]
    if bad_head:
        problems.append(f"行首标点 {len(bad_head)} 行：{bad_head[:3]}")

    # 7b 孤立项目符号（符号是矢量图形时，段落平移后会对不上）
    orphans = []
    for pno, page in enumerate(out, 1):
        dots = []
        for dr in page.get_drawings():
            r = dr["rect"]
            if 1.0 < r.width < 9.0 and 1.0 < r.height < 9.0:
                f = dr.get("fill")
                if f and len(f) == 3 and max(f) < 0.6:      # 深色实心小点
                    dots.append(r)
        if not dots:
            continue
        lines = []
        for b in page.get_text("dict")["blocks"]:
            ls = [l for l in b.get("lines", [])
                  if "".join(s["text"] for s in l["spans"]).strip()]
            if ls:                                   # 只取每个段落的**首行**
                lines.append(ls[0]["bbox"])
        for d in dots:
            ok = any(abs(bb[1] - d.y0) <= 8 and 1 <= bb[0] - d.x1 <= 32 for bb in lines)
            if ok:
                continue
            # 被白色覆盖的旧符号不算（画面上已看不见）
            pix = page.get_pixmap(dpi=144, clip=d, colorspace=fitz.csGRAY)
            if pix.samples and sum(pix.samples) / len(pix.samples) > 200:
                continue
            orphans.append((pno, round(d.x0), round(d.y0)))
    if orphans:
        problems.append(f"孤立项目符号 {len(orphans)} 个（符号与段落错位）：{orphans[:5]}")
    else:
        notes.append("孤立项目符号 0 个")

    # 7c 图框外底色溢出（覆盖矩形越界会在页边留下灰块）
    bleed = []
    for pno, page in enumerate(out, 1):
        for info in page.get_image_info():
            x0, y0, x1, y1 = info["bbox"]
            if x1 - x0 < 200 or y1 - y0 < 100:
                continue
            for clip in (fitz.Rect(x1 + 1.5, y0 + 2, min(x1 + 8, page.rect.x1), y1 - 2),
                         fitz.Rect(max(x0 - 8, 0), y0 + 2, x0 - 1.5, y1 - 2)):
                if clip.is_empty:
                    continue
                pix = page.get_pixmap(dpi=72, clip=clip, colorspace=fitz.csGRAY)
                s = pix.samples
                if not s:
                    continue
                frac = sum(1 for v in s if 235 <= v <= 250) / len(s)
                if frac > 0.05:
                    bleed.append((pno, round(frac * 100)))
                    break
    if bleed:
        problems.append(f"图框外底色溢出 {len(bleed)} 页：{bleed[:5]}")
    else:
        notes.append("图框外底色溢出 0 页")

    # 8 体积
    mb = os.path.getsize(args.out) / 1048576
    if mb > args.max_mb:
        problems.append(f"文件 {mb:.2f} MB 超过阈值 {args.max_mb} MB")

    # 9 与参考稿对照
    ref_lines = []
    if args.ref:
        ref = fitz.open(args.ref)
        if ref.page_count != out.page_count:
            notes.append(f"参考稿页数 {ref.page_count} vs 成品 {out.page_count}（不要求一致，仅供参考）")
        body_size = next((it["size"] for it in spec if it["kind"] == "body"), 10.0)
        h_out = heading_hist(out, body_size)
        h_ref = heading_hist(ref, body_size)
        sizes = sorted(set(h_out) | set(h_ref), reverse=True)
        ref_lines = ["| 字号 | 成品段数 | 参考稿段数 |", "|---|---|---|"]
        for s in sizes:
            ref_lines.append(f"| {s:g} | {h_out.get(s,0)} | {h_ref.get(s,0)} |")

    # 报告
    lines = [f"# 版式校验报告", "",
             f"- 原文：`{os.path.basename(args.src)}`（{src.page_count} 页）",
             f"- 成品：`{os.path.basename(args.out)}`（{out.page_count} 页，{mb:.2f} MB）", "",
             "## 层级结构（spec 判定 / 译文覆盖）", "",
             "| 层级 | 条目 | 已覆盖 |", "|---|---|---|"]
    for k in ("title", "subtitle", "heading", "tabletitle", "runin", "caption", "body", "cell", "footnote"):
        if kinds.get(k):
            lines.append(f"| {k} | {kinds[k]} | {covered[k]} |")
    lines += ["", "## 检查结论", ""]
    lines += ["- ❌ " + p for p in problems] or ["- ✅ 硬门禁全部通过"]
    lines += ["- ℹ️ " + n for n in notes]
    if ref_lines:
        lines += ["", "## 与参考稿的标题字号分布", ""] + ref_lines
    report = "\n".join(lines) + "\n"
    rp = os.path.join(args.work, "qa_report.md")
    open(rp, "w", encoding="utf-8").write(report)

    print(report)
    print(f"报告：{rp}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
