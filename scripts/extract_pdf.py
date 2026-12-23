# -*- coding: utf-8 -*-
"""extract_pdf.py —— 抽原文：文字、表格、带坐标的文字块，以及每个 span 的字重/斜体标记。

产出（写到 --out 指定目录）：
    source_text.md   按页分隔的纯文本
    source_tables.md 自动抽到的表格（pipe 表，需人工核对表头与表注）
    blocks.json      每页文字块：page / bbox / size / font / spans[
                         text, size, font, flags, weight(bold|medium|italic|regular) ]
                     weight 供 build_spec.py 判定「原文哪里是强调」，译文的 <b> 标注以此为准。

用法：
    python extract_pdf.py 报告.pdf --out _中间件
    python extract_pdf.py 报告.pdf --out _中间件 --pages 1-12
    python extract_pdf.py 扫描件.pdf --out _中间件 --ocr   # 需本机 tesseract
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

try:
    import fitz
except ImportError:  # pragma: no cover
    print("需要 PyMuPDF：pip install pymupdf", file=sys.stderr)
    raise SystemExit(2)


def parse_pages(spec: str, total: int) -> list[int]:
    if not spec:
        return list(range(1, total + 1))
    out = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return sorted(p for p in out if 1 <= p <= total)


def weight_of(span) -> str:
    """把字体名 + flags 归一成四级字重，供版式清单判断强调。"""
    name = (span.get("font") or "").lower()
    flags = span.get("flags", 0)
    if "italic" in name or "oblique" in name or (flags & 2):
        return "italic"
    if "bold" in name or (flags & 16):
        return "bold"
    if "medium" in name or "semibold" in name or "demi" in name:
        return "medium"
    return "regular"


NAME_SIGNAL = re.compile(
    r"(bold|black|heavy|semibold|demi|medium|italic|oblique|light|thin)", re.I)


def ink_darkness(page, rect):
    """按 bbox 面积取平均墨色深度（0–255，越大越黑）。

    Chrome/Skia 导出的 PDF 常用 Type3 子集字体，字体名形如 `Type3 (3961 0 R)`、
    flags 全 0，weight_of() 只能判成 regular——这时改用它按「墨量」比字重。
    """
    r = fitz.Rect(rect)
    if r.width < 4 or r.height < 4:
        return None
    try:
        pix = page.get_pixmap(clip=r, dpi=200, colorspace=fitz.csGRAY)
    except Exception:
        return None
    if not pix.samples:
        return None
    return 255.0 - sum(pix.samples) / len(pix.samples)


def ink_fallback(page, page_blocks, ratio=1.35, min_samples=5):
    """该页字体名不带任何字重信息时，用墨量密度补判加粗。返回补判条数。"""
    spans = [s for b in page_blocks for s in b["spans"]]
    if any(NAME_SIGNAL.search(s.get("font") or "") for s in spans):
        return 0                     # 字体名有信息，按名字判就够了
    by_size = {}
    for s in spans:
        if len(s["text"].strip()) < 8 or s["size"] < 7 or "bbox" not in s:
            continue
        if len(by_size.get(s["size"], ())) >= 60:
            continue
        dark = ink_darkness(page, s["bbox"])
        if dark is not None:
            by_size.setdefault(s["size"], []).append((s, dark))
    n = 0
    for size, arr in by_size.items():
        if len(arr) < min_samples:
            continue
        med = sorted(d for _, d in arr)[len(arr) // 2]
        if med <= 1.0:
            continue
        for s, dark in arr:
            if dark > med * ratio:
                s["weight"] = "bold"
                n += 1
    return n


def tables_markdown(page, pno: int) -> list[str]:
    out = []
    try:
        tabs = page.find_tables()
    except Exception:
        return out
    for i, tab in enumerate(getattr(tabs, "tables", []) or [], 1):
        rows = []
        for row in tab.extract():
            rows.append([(c or "").replace("\n", " ").strip() for c in row])
        if not rows:
            continue
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = [f"\n<!-- 第 {pno} 页 表 {i}（自动抽取，需人工核对行列、表头与表注） -->", ""]
        lines.append("| " + " | ".join(rows[0]) + " |")
        lines.append("|" + "|".join(["---"] * width) + "|")
        for r in rows[1:]:
            lines.append("| " + " | ".join(r) + " |")
        out.append("\n".join(lines))
    return out


def ocr_page(page, pno: int, dpi: int = 300) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise SystemExit(
            "本机没有 tesseract，无法 OCR。请先安装，或用 office_render 渲染页面后 read_image 人工核对。")
    img = page.get_pixmap(dpi=dpi)
    tmp = f"._ocr_p{pno}.png"
    img.save(tmp)
    try:
        res = subprocess.run([exe, tmp, "stdout", "-l", "eng+chi_sim"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        return res.stdout or ""
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out", default="_中间件")
    ap.add_argument("--pages", default="")
    ap.add_argument("--ocr", action="store_true", help="无文字层的页做 OCR（需 tesseract）")
    ap.add_argument("--no-tables", action="store_true")
    ap.add_argument("--no-blocks", action="store_true")
    ap.add_argument("--no-ink-fallback", action="store_true",
                    help="关闭「字体名无字重信息时按墨量补判加粗」（Type3/子集字体默认开启）")
    args = ap.parse_args()

    doc = fitz.open(args.pdf)
    pages = parse_pages(args.pages, doc.page_count)
    os.makedirs(args.out, exist_ok=True)

    texts, tables, blocks = [], [], []
    for pno in pages:
        page = doc[pno - 1]
        txt = page.get_text("text") or ""
        if args.ocr and len(txt.strip()) < 10:
            txt = ocr_page(page, pno)
            texts.append(f"\n\n<!-- ===== 第 {pno} 页（OCR） ===== -->\n\n" + txt)
        else:
            texts.append(f"\n\n<!-- ===== 第 {pno} 页 ===== -->\n\n" + txt)
        if not args.no_tables:
            tables.extend(tables_markdown(page, pno))
        if not args.no_blocks:
            for b in page.get_text("dict").get("blocks", []):
                if b.get("type") != 0:
                    continue
                spans = []
                for line in b.get("lines", []):
                    for s in line.get("spans", []):
                        if not s.get("text"):
                            continue
                        spans.append({
                            "text": s["text"],
                            "size": round(s.get("size", 0), 1),
                            "font": s.get("font", ""),
                            "flags": s.get("flags", 0),
                            "bbox": [round(v, 1) for v in s.get("bbox", [])],
                            "weight": weight_of(s),
                        })
                if not spans:
                    continue
                first = spans[0]
                blocks.append({
                    "page": pno,
                    "bbox": [round(v, 1) for v in b.get("bbox", [])],
                    "size": first["size"],
                    "font": first["font"],
                    "text": "".join(s["text"] for s in spans),
                    "spans": spans,
                })
            if not args.no_ink_fallback:
                n = ink_fallback(page, [b for b in blocks if b["page"] == pno])
                if n:
                    print(f"  p{pno}: 字体名无字重信息，按墨量补判加粗 {n} 段（Type3/子集字体）")

    md = "".join(texts).strip() + "\n"
    with open(os.path.join(args.out, "source_text.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(md)
    with open(os.path.join(args.out, "source_tables.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(tables).strip() + "\n")
    if not args.no_blocks:
        with open(os.path.join(args.out, "blocks.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(blocks, fh, ensure_ascii=False, indent=1)

    n_cjk = len(re.findall(r"[\u4e00-\u9fff]", md))
    print(f"{args.pdf}: {len(pages)} 页 → {args.out}")
    print(f"  文字 {len(md)} 字符（汉字 {n_cjk}）；表格 {len(tables)} 张；文字块 {len(blocks)} 个")
    if len(md.strip()) < 200:
        print("  ! 文字层很薄：可能是扫描件，加 --ocr 或改用 office_render + read_image")
    return 0


if __name__ == "__main__":
    sys.exit(main())
