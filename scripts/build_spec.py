# -*- coding: utf-8 -*-
"""build_spec.py —— 把 blocks.json 整理成「逐段可回填」的版式清单 spec.json。

做四件事：
  1. 逐行块合并成段落（同一段被切成「首行 + 余下几行」）；
  2. 表格按 find_tables 的单元格矩形拆开（一格一条），表头行单独按列切；
  3. 判定层级：title / subtitle / heading / tabletitle / runin / caption / body / cell / footnote，
     阈值按本页正文字号自适应，不写死 12/13pt；
  4. 记录回填所需的三类几何信息：强调区间（原文 Medium/Italic/Bold）、项目符号悬挂缩进、单元格内边距。

用法：
    python build_spec.py 报告.pdf --work _中间件
产出：
    <work>/spec.json + <work>/spec_listing.txt
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from collections import defaultdict

import fitz

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from seams import detect_chains          # noqa: E402  换栏 / 跨页续句识别


# ---------------------------------------------------------------- 基础工具
def overlap_ratio(a, b):
    x = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    w = min(a[2] - a[0], b[2] - b[0])
    return x / w if w > 0 else 0.0


def join_text(a: str, b: str) -> str:
    a, b = a.rstrip(), b.lstrip()
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-") and b[:1].islower():
        return a + b
    return a + " " + b


def merge_blocks(blocks, gap_max=2.5, x_tol=24):
    out = []
    for b in blocks:
        if out:
            prev = out[-1]
            gap = b["bbox"][1] - prev["bbox"][3]
            same_col = abs(b["bbox"][0] - prev["bbox"][0]) <= x_tol or overlap_ratio(b["bbox"], prev["bbox"]) > 0.6
            if 0 <= gap <= gap_max and same_col and abs(b["size"] - prev["size"]) < 1.0:
                prev["bbox"] = [min(prev["bbox"][0], b["bbox"][0]), prev["bbox"][1],
                                max(prev["bbox"][2], b["bbox"][2]), b["bbox"][3]]
                prev["text"] = join_text(prev["text"], b["text"])
                prev["spans"] = prev.get("spans", []) + b.get("spans", [])
                prev["rects"] = prev.get("rects", [prev["bbox"]]) + [b["bbox"]]
                continue
        out.append(dict(b, rects=[b["bbox"]]))
    return out


def words_in(page, rect, pad=1.5):
    x0, y0, x1, y1 = rect
    ws = [w for w in page.get_text("words")
          if w[0] >= x0 - pad and w[2] <= x1 + pad and w[1] >= y0 - pad and w[3] <= y1 + pad]
    ws.sort(key=lambda w: (round(w[1], 1), w[0]))
    lines, cur_y, cur = [], None, []
    for w in ws:
        if cur_y is None or abs(w[1] - cur_y) > 4:
            if cur:
                lines.append(" ".join(cur))
            cur, cur_y = [w[4]], w[1]
        else:
            cur.append(w[4])
    if cur:
        lines.append(" ".join(cur))
    return " ".join(lines).strip(), (ws[0][0], ws[0][1]) if ws else (None, None)


# ---------------------------------------------------------------- 表格
def table_parts(page):
    """返回 cells=[{rect,text,pad_x,pad_y}]、表的 bbox 列表、列边界。"""
    try:
        tabs = page.find_tables()
    except Exception:
        return [], [], []
    cells, boxes = [], []
    edges = []
    for tab in getattr(tabs, "tables", []) or []:
        boxes.append(list(tab.bbox))
        rects = [c for c in tab.cells if c]
        if not rects:
            continue
        edges = sorted({round(c[0], 1) for c in rects} | {round(c[2], 1) for c in rects})
        rows = defaultdict(list)
        for c in rects:
            rows[round(c[1], 1)].append(c)
        for y in sorted(rows):
            for c in sorted(rows[y], key=lambda r: r[0]):
                txt, (tx, ty) = words_in(page, c)
                if not txt:
                    continue
                cells.append({
                    "rect": [round(v, 1) for v in c],
                    "text": txt,
                    "pad_x": round(max(2.0, tx - c[0]), 1) if tx is not None else 4.0,
                    "pad_y": round(max(1.0, ty - c[1]), 1) if ty is not None else 2.8,
                })
    return cells, boxes, edges


def header_cells(page, boxes, edges, blocks_for_header):
    """find_tables 常漏掉表头行：取表上方那一行块，按列边界切开。"""
    if not boxes or len(edges) < 2:
        return [], None
    top = min(b[1] for b in boxes)
    cand = [b for b in blocks_for_header
            if b["bbox"][3] <= top + 2 and b["bbox"][1] >= top - 24
            and b["bbox"][2] - b["bbox"][0] > (edges[1] - edges[0])]
    if not cand:
        return [], None
    hb = max(cand, key=lambda b: b["bbox"][3])
    # 表头矩形要一路延伸到表格上边框（find_tables 的 bbox 顶边），
    # 否则只有文字本身的高度（约 11pt），中文会被压到 7pt 才放得下。
    y0, y1 = hb["bbox"][1] - 1.0, max(top, hb["bbox"][3] + 1.0)
    out = []
    for i in range(len(edges) - 1):
        rect = [edges[i], y0, edges[i + 1], y1]
        txt, (tx, ty) = words_in(page, rect, pad=0.5)
        if txt:
            out.append({"rect": [round(v, 1) for v in rect], "text": txt,
                        "pad_x": round(max(2.0, tx - rect[0]), 1) if tx is not None else 4.0,
                        "pad_y": 1.6})
    return out, hb


# ---------------------------------------------------------------- 层级判定
def classify(size, text, width, body, runin, followed_by_table):
    if size >= body * 2.2:
        return "title"
    if size > body + 0.8:
        if followed_by_table:
            return "tabletitle"        # 表题：紧接表格的加粗行，常与章节标题同字号区间
        if size >= body * 1.3:
            return "subtitle"
        return "heading"
    if size <= body - 0.9:
        return "footnote"
    if runin:
        return "runin"
    if re.match(r"^(table|figure|exhibit|表|图)\s*\d", text.strip(), re.I) and width < 90:
        return "caption"
    return "body"


def emphasis_of(spans):
    """原文里 Medium / Italic / Bold 的片段（供译文加粗/斜体）。"""
    out, buf, cur = [], "", None
    for s in spans:
        w = s.get("weight", "regular")
        style = None
        if w in ("bold", "medium"):
            style = "bold"
        elif w == "italic":
            style = "italic"
        if style != cur:
            if buf.strip() and cur:
                out.append({"text": buf.strip(), "style": cur})
            buf, cur = "", style
        buf += s.get("text", "")
    if buf.strip() and cur:
        out.append({"text": buf.strip(), "style": cur})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--work", default="_中间件")
    args = ap.parse_args()

    blocks = json.load(open(os.path.join(args.work, "blocks.json"), encoding="utf-8-sig"))
    doc = fitz.open(args.pdf)

    body = statistics.median([b["size"] for b in blocks if b["size"] > 0]) or 10.0
    spec, listing = [], []

    page_items = []                     # [(pno, items)]：等全部页建完再标续句、编 id
    for pno in range(1, doc.page_count + 1):
        page = doc[pno - 1]
        pb = [b for b in blocks if b["page"] == pno]
        cells, boxes, edges = table_parts(page)
        head, head_blk = header_cells(page, boxes, edges, pb)
        cells = head + cells
        table_top = min((b[1] for b in boxes), default=1e9)

        def in_table(bb):
            return any(bb[0] >= x0 - 2 and bb[1] >= y0 - 2 and bb[2] <= x1 + 2 and bb[3] <= y1 + 2
                       for x0, y0, x1, y1 in boxes)

        keep = [b for b in pb if not in_table(b["bbox"]) and not (head_blk and b is head_blk)]
        merged = merge_blocks(keep)

        # 段落级条目
        raw = []
        for b in merged:
            text = b["text"]
            is_runin = bool(re.match(r"^\s*\d+\.\s", text)) and (
                b.get("spans") and b["spans"][0].get("weight") in ("bold", "medium"))
            near_table = any(0 <= (tbl_y - b["bbox"][3]) <= 90 for tbl_y in
                             ([min(x[1] for x in boxes)] if boxes else []))
            raw.append({
                "page": pno,
                "bbox": [round(v, 1) for v in b["bbox"]],
                "rects": [[round(v, 1) for v in r] for r in b.get("rects", [b["bbox"]])],
                "kind": classify(b["size"], text, b["bbox"][2] - b["bbox"][0], body, is_runin, near_table),
                "size": round(b["size"], 1),
                "en": text,
                "emph": emphasis_of(b.get("spans", [])),
            })

        # 脚注碎片合并（同页、下方紧接、左边界接近）
        merged_fn = []
        for it in raw:
            if it["kind"] == "footnote" and merged_fn and merged_fn[-1]["kind"] == "footnote":
                prev = merged_fn[-1]
                gap = it["bbox"][1] - prev["bbox"][3]
                if -1 <= gap <= 3 and abs(it["bbox"][0] - prev["bbox"][0]) <= 45:
                    prev["bbox"] = [min(prev["bbox"][0], it["bbox"][0]), prev["bbox"][1],
                                    max(prev["bbox"][2], it["bbox"][2]), it["bbox"][3]]
                    prev["rects"] += it["rects"]
                    prev["en"] = join_text(prev["en"], it["en"])
                    prev["emph"] += it["emph"]
                    continue
            merged_fn.append(it)
        raw = merged_fn

        # 只把「段首的加粗/中黑引题」当作必须加粗的强调；书名、术语斜体不强制
        for it in raw:
            em = it.get("emph") or []
            head = re.sub(r"^[\s\t—–\-]+", "", it["en"])
            head = re.sub(r"\s+", "", head)[:24]
            if em and em[0]["style"] in ("bold", "italic"):
                lead = re.sub(r"\s+", "", em[0]["text"])
                if lead and head.startswith(lead[:12]) and len(lead) <= max(8, len(it["en"]) * 0.6):
                    it["emph_lead"] = True

        items = []
        for it in raw:
            if it["kind"] == "body" and it["en"].lstrip().startswith(("—", "–", "-")):
                it["hang"] = round(1.8 * it["size"], 1)
            items.append(it)

        # 表格字号取表格区域内文字块的中位字号（原文多为 8.5），不要落到正文 9.5
        tbl_sizes = [b["size"] for b in pb if boxes and any(
            b["bbox"][0] >= x0 - 2 and b["bbox"][1] >= y0 - 2 and b["bbox"][2] <= x1 + 2
            and b["bbox"][3] <= y1 + 2 for x0, y0, x1, y1 in boxes)]
        cell_size = round(statistics.median(tbl_sizes), 1) if tbl_sizes else round(body - 1.0, 1)

        for c in cells:
            items.append({"page": pno, "bbox": c["rect"], "rects": [c["rect"]], "kind": "cell",
                          "size": cell_size, "en": c["text"], "emph": [],
                          "pad_x": c["pad_x"], "pad_y": c["pad_y"]})

        page_items.append((pno, items))

    # 换栏 / 跨页续句：同一句被版式切成两块时互相标注，译者按「链」合并翻译再切分
    chains = detect_chains([it for _, its in page_items for it in its])
    for a, b in chains:
        a["cont"] = "next"
        b["cont"] = "prev"

    for pno, items in page_items:
        for i, it in enumerate(items):
            it["id"] = f"p{pno:03d}_{i:02d}"
        spec.extend(items)
        listing.append(f"===== page {pno} （正文字号 {body:.1f}） =====")
        for it in items:
            em = "".join(e["text"] for e in it.get("emph", []))
            tag = ""
            if it.get("cont") == "prev":
                tag = "   ⟵ 续上栏 / 上页（与上一条同一句）"
            elif it.get("cont") == "next":
                tag = "   续下栏 / 下页 →（与下一条同一句）"
            listing.append(f"{it['id']} [{it['kind']:10s}] sz{it['size']:4.1f} "
                           f"{[round(v) for v in it['bbox']]} {it['en']}"
                           + (f"   <emph>{em[:40]}</emph>" if em else "") + tag)

    # 页脚（running footer）：同一段文字在多页底部重复出现 → 标记为页脚，记录页码
    groups = defaultdict(list)
    for it in spec:
        if it["kind"] == "footnote":
            key = re.sub(r"^\d{1,3}", "", it["en"].strip())[:60]
            groups[re.sub(r"\s+", "", key)].append(it)
    for key, items in groups.items():
        if len({it["page"] for it in items}) >= max(2, doc.page_count * 0.5):
            for it in items:
                m = re.match(r"^(\d{1,3})", it["en"].strip())
                if m:
                    it["footer"] = m.group(1)

    json.dump(spec, open(os.path.join(args.work, "spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    open(os.path.join(args.work, "spec_listing.txt"), "w", encoding="utf-8").write("\n".join(listing))
    kinds = defaultdict(int)
    for it in spec:
        kinds[it["kind"]] += 1
    print(f"条目 {len(spec)} 个；正文字号 {body:.1f}；层级分布 {dict(kinds)}")
    print(f"续句链 {len(chains)} 处（换栏/跨页，清单里带「续下栏 →」标记）")
    print(f"清单：{os.path.join(args.work, 'spec_listing.txt')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
