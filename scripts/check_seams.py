# -*- coding: utf-8 -*-
"""check_seams.py —— 换栏 / 跨页续句的「接缝体检」。

原位保真模式下，一句话被版式切成两块（左栏底→右栏顶、上页底→下页顶）时，两块各自成条
翻译，最容易出的错是：日期/数字在后段又说一遍、后段以「的/，」断头、前段擅自收句。
本脚本用确定性规则把这类问题挑出来，不看模型判断。

两种用法（互为补充）：

  ① 查成品（推荐，直接读 PDF 里的中文）：
     python scripts/check_seams.py --work _中间件 --out 成品.pdf
  ② 查译稿（还没渲染，查 zh.json）：
     python scripts/check_seams.py --work _中间件 --zh zh.json

产出：<work>/seam_report.md；有 FAIL 时退出码 1（可接进交付门禁）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys

import fitz

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from seams import BODY_KINDS, check_pair, columns, detect_chains   # noqa: E402


def _loc(it) -> str:
    x0, y0, x1, y1 = it["bbox"]
    return f"p{int(it['page']):02d} ({x0:.0f},{y0:.0f})"


def page_columns(spec):
    """按页把正文类条目分栏（与 build_spec 的续句判定同一套几何）。"""
    pages = {}
    for it in spec:
        if it.get("kind") in BODY_KINDS and not it.get("footer"):
            pages.setdefault(it["page"], []).append(it)
    return {p: columns(its) for p, its in pages.items()}


def _column_rect(col):
    x0 = min(float(it["bbox"][0]) for it in col) - 1.0
    x1 = max(float(it["bbox"][2]) for it in col) + 1.0
    return x0, x1


def seam_text(page, item, col, chars: int, tail: bool) -> str:
    """取接缝附近的中文：A 取到本段末尾为止（取末尾 chars 字），B 取本段开头（取前 chars 字）。

    译文若被重排（段落合并/字号微调），逐行 bbox 不一定对得上，所以按「栏」取上下文，
    比精确框更稳。
    """
    x0, x1 = _column_rect(col)
    y0, y1 = float(item["bbox"][1]), float(item["bbox"][3])
    if tail:
        r = fitz.Rect(x0, 0, x1, y1 + 16)
        t = page.get_text("text", clip=r, sort=True).strip()
        return t[-chars:]
    r = fitz.Rect(x0, y0 - 16, x1, page.rect.height)
    t = page.get_text("text", clip=r, sort=True).strip()
    return t[:chars]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="_中间件")
    ap.add_argument("--spec", default="")
    ap.add_argument("--zh", default="zh.json")
    ap.add_argument("--out", default="", help="成品 PDF：直接读页面中文做检查")
    ap.add_argument("--min-dup", type=int, default=6, help="跨缝重复判定的最短字数")
    ap.add_argument("--strict", action="store_true", help="WARN 也算不通过")
    ap.add_argument("--list", action="store_true", help="只列出续句链，不做检查")
    args = ap.parse_args()

    spec_path = args.spec or os.path.join(args.work, "spec.json")
    if not os.path.exists(spec_path):
        print(f"找不到版式清单：{spec_path}")
        return 2
    spec = json.load(open(spec_path, encoding="utf-8-sig"))
    by_id = {it["id"]: it for it in spec if it.get("id")}

    chains = detect_chains(spec)
    print(f"续句链 {len(chains)} 条（spec：{spec_path}）")
    if args.list:
        for a, b in chains:
            print(f"  {_loc(a)} …{a['en'][-46:]!r}")
            print(f"    → {_loc(b)} {b['en'][:46]!r}")
        return 0
    if not chains:
        print("未检出换栏/跨页续句：本文档一句话没有被版式切开，无需接缝检查。")
        return 0

    doc = fitz.open(args.out) if args.out else None
    zh = {}
    if not doc:
        zp = args.zh if os.path.isabs(args.zh) else os.path.join(args.work, args.zh)
        if not os.path.exists(zp):
            print(f"找不到译文：{zp}（或用 --out 指定成品 PDF）")
            return 2
        zh = json.load(open(zp, encoding="utf-8-sig"))

    # 全文「中文字数 / 英文词数」中位数，用于粗判漏译与补写
    ratios = []
    for it in spec:
        z = zh.get(it["id"]) if not doc else None
        if z:
            n_en = max(1, len(re.sub(r"<[^>]+>", "", it["en"]).split()))
            ratios.append(len(re.sub(r"<[^>]+>", "", z)) / n_en)
    base_ratio = statistics.median(ratios) if ratios else None

    rows, fails, warns = [], 0, 0
    cols_by_page = page_columns(spec) if doc else {}
    for a, b in chains:
        if doc:
            ca = next((c for c in cols_by_page.get(a["page"], []) if a in c), None)
            cb = next((c for c in cols_by_page.get(b["page"], []) if b in c), None)
            if ca is None or cb is None:
                zh_a, zh_b = "", ""
            else:
                zh_a = seam_text(doc[a["page"] - 1], a, ca, 60, tail=True)
                zh_b = seam_text(doc[b["page"] - 1], b, cb, 60, tail=False)
        else:
            zh_a, zh_b = zh.get(a["id"], ""), zh.get(b["id"], "")
        problems = check_pair(a["en"], zh_a, b["en"], zh_b, args.min_dup)
        if base_ratio and zh_a and zh_b:
            n_en = max(1, len(re.sub(r"<[^>]+>", "", a["en"] + " " + b["en"]).split()))
            r = len(re.sub(r"<[^>]+>", "", zh_a + zh_b)) / n_en
            if r < base_ratio * 0.5 or r > base_ratio * 1.9:
                problems.append(("WARN", f"这条链的字数比 {r:.1f} 字/词，全文均值 {base_ratio:.1f}（疑漏译或补写）"))
        level = "PASS"
        if any(p[0] == "FAIL" for p in problems):
            level = "FAIL"
            fails += 1
        elif problems:
            level = "WARN"
            warns += 1
        rows.append((a, b, level, problems))

    lines = ["# 换栏 / 跨页接缝体检", "",
             f"- 版式清单：`{os.path.basename(spec_path)}`",
             f"- 检查对象：`{os.path.basename(args.out)}`" if doc else f"- 检查对象：`{args.zh}`",
             f"- 续句链：**{len(chains)}** 条；FAIL {fails}，WARN {warns}", "",
             "## 逐条", "",
             "| # | 前段位置 | 后段位置 | 结论 | 说明 |", "|---|---|---|---|---|"]
    for i, (a, b, level, problems) in enumerate(rows, 1):
        mark = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌"}[level]
        note = "；".join(p[1] for p in problems) or "跨缝衔接正常"
        lines.append(f"| {i} | {_loc(a)} | {_loc(b)} | {mark} {level} | {note} |")
    lines += ["", "## 各链接缝上下文（便于人工复核）", ""]
    for i, (a, b, level, problems) in enumerate(rows, 1):
        if doc:
            ca = next((c for c in cols_by_page.get(a["page"], []) if a in c), None)
            cb = next((c for c in cols_by_page.get(b["page"], []) if b in c), None)
            ta = seam_text(doc[a["page"] - 1], a, ca, 60, tail=True) if ca else ""
            tb = seam_text(doc[b["page"] - 1], b, cb, 60, tail=False) if cb else ""
        else:
            ta, tb = zh.get(a["id"], ""), zh.get(b["id"], "")
        lines.append(f"{i}. …{ta[-40:]} ｜ {tb[:40]}…")
    lines += ["", "## 判定规则", "",
              f"- 跨缝重复：前后两段中文出现 ≥{args.min_dup} 字的重复片段（日期、数字、术语被说了两遍）→ FAIL",
              "- 断头句：后段以「的/，/。/、」等开头 → FAIL",
              "- 擅自收句：前段中文以「。！？」结束，而原文此处并未收句 → WARN",
              "- 字数比异常：该链字数比偏离全文均值 2 倍以上 → WARN"]
    report = "\n".join(lines) + "\n"
    rp = os.path.join(args.work, "seam_report.md")
    open(rp, "w", encoding="utf-8").write(report)
    print(report)
    print(f"报告：{rp}")
    bad = fails > 0 or (args.strict and warns > 0)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
