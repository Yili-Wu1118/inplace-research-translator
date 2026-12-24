# -*- coding: utf-8 -*-
"""render_inplace.py —— 原位替换：redact 原文字层，在同一位框回填中文。

对标版式保真的几个硬要求：
  * 层级用字：title/display → 衬线粗体；heading/tabletitle → 无衬线粗体；正文 → 无衬线常规（略大于原字号）；
    段首小标题（runin）→ 无衬线粗体；项目符号首句 → 粗体；
  * **逐条沿用原文颜色**：深色底页的白字、黄色强调块、蓝色链接，都按原文 span 取样后回填，
    否则四大报告那种「白字压在深色照片上」的页面会出现黑底黑字；
  * **旋转文字**（散点图纵轴标题）按原方向竖排；
  * **扉页超大展示字**按上下文空档自动定字号（汉字墨迹比英文大写字高得多，同字号会压住引题）；
  * 项目符号悬挂缩进；表格单元格按原文内边距排字，不贴线；
  * 脚注编号走真上标（<sup>），字号 0.58 倍、基线抬升 0.34 倍，且不另起一行；
  * 西文/数字/URL 不劈开（`AI` 不会被拆成 `A` / `I`），行首不出现「。，）」；
  * 字体按用字子集化、逐页只 insert_font 一次；目标文件被占用时先写 .new.pdf。

用法：
    python render_inplace.py 报告.pdf --work _中间件 [--spec spec.json] [--zh zh.json]
                                [--out 成品.pdf] [--footer-zh "页脚眉题中文"]
                                [--clean-lineart 8,23,26]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)                       # 技能根目录
FONT_DIR = os.path.join(PKG, "assets", "fonts")

# 字体优先级：包内 assets/fonts → 环境变量 → 系统已装 Noto → 系统中文黑体/宋体
SANS_VF = os.environ.get("REPORT_ZH_SANS_VF",
                         os.path.join(FONT_DIR, "NotoSansSC-VF.ttf"))
SERIF_VF = os.environ.get("REPORT_ZH_SERIF_VF",
                          os.path.join(FONT_DIR, "NotoSerifSC-VF.ttf"))
FALLBACK_SANS = [
    os.path.join(FONT_DIR, "NotoSansSC-VF.ttf"),
    r"C:\Windows\Fonts\NotoSansSC-VF.ttf",
    r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]
FALLBACK_SERIF = [
    os.path.join(FONT_DIR, "NotoSerifSC-VF.ttf"),
    r"C:\Windows\Fonts\NotoSerifSC-VF.ttf",
    r"C:\Windows\Fonts\simsun.ttc", r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]

CLOSE = "，。、；：）」』》〉】”’！？%·"
SUP_SCALE = 0.58      # 上标字号 = 正文字号 × 0.58（原件 5.5pt vs 正文 9.5pt）
SUP_RISE = 0.34       # 上标基线抬升 = 正文字号 × 0.34
SHEAR = fitz.Matrix(1, 0, 0.18, 1, 0, 0)

FACE_OF = {"sans": "cn", "sans_bold": "cnb", "serif": "cs", "serif_bold": "cns"}

# kind -> (字体档, 字号增量)
STYLE = {
    "title":      ("serif_bold", 0.0),
    "display":    ("serif_bold", 0.0),
    "heading":    ("sans_bold", 0.0),
    "kicker":     ("sans_bold", 0.0),
    "deck":       ("sans", 0.0),
    "lede":       ("serif", 0.0),
    "quote":      ("serif", 0.0),
    "quoteattr":  ("sans", 0.0),
    "subtitle":   ("sans", 0.0),
    "tabletitle": ("sans_bold", 0.0),
    "caption":    ("sans", 0.0),
    "body":       ("sans", 0.7),
    "runin":      ("sans", 0.0),
    "cell":       ("sans", 0.0),
    "footnote":   ("sans", 0.0),
    "rot":        ("sans", 0.0),
}
TAG_COLORS = {"y": "#ffe600", "u": "#215e9e", "r": "#e60028"}

# 从原文字体名推断字族与字重（名字里通常就写着 Sans / Serif / Light / Bold）
SERIF_HINT = ("bower", "serif", "times", "georgia", "garamond", "minion", "caslon",
              "baskerville", "palatino", "roman", "book", "song", "ming", "kai", "sung")
WEIGHT_HINT = (("extralight", 250), ("ultralight", 250), ("thin", 200),
               ("light", 300), ("regular", 400), ("normal", 400), ("book", 400),
               ("medium", 500), ("semibold", 600), ("demibold", 600),
               ("extrabold", 800), ("heavy", 800), ("black", 900), ("bold", 700))


def family_of(name):
    """-> 'serif' / 'sans' / None（认不出时返回 None，由调用方回落角色映射）。"""
    n = (name or "").lower()
    if "sans" in n:
        return "sans"
    if any(h in n for h in SERIF_HINT):
        return "serif"
    return None


def weight_of(name):
    n = (name or "").lower()
    for k, w in WEIGHT_HINT:          # 顺序有意为之：extralight 先于 light，semibold 先于 bold
        if k in n:
            return w
    return None


def _font_descriptor(doc, xref):
    """读 /FontDescriptor，返回 (FontFamily, FontName, FontWeight) 或 None。

    Type3 子集字体的 span["font"] 只有 "Type3 (15 0 R)"，看不出 Sans/Serif；
    但字体对象仍带着 /FontDescriptor，里面的 FontFamily / FontName / FontWeight
    就是字族与字重的线索。
    """
    try:
        obj = doc.xref_object(xref, compressed=True)
        m = re.search(r"/FontDescriptor\s+(\d+)\s+0\s+R", obj)
        if not m:
            return None
        fd = doc.xref_object(int(m.group(1)), compressed=True)
        fam = re.search(r"/FontFamily\s*\(([^)]*)\)", fd)
        nm = re.search(r"/FontName\s*/([^\s/<>]+)", fd)
        wt = re.search(r"/FontWeight\s+(\d+)", fd)
        return (fam.group(1) if fam else "",
                nm.group(1) if nm else "",
                int(wt.group(1)) if wt else None)
    except Exception:
        return None


def _family_hints(doc):
    """同族互推：SabonLTPro-Roman 能认成 serif，那么 FontFamily=Sabon LT Pro 这一族都算 serif。"""
    hints, seen = {}, set()
    for page in doc:
        try:
            fonts = page.get_fonts(full=True)
        except Exception:
            continue
        for f in fonts:
            xref = f[0]
            if xref in seen:
                continue
            seen.add(xref)
            d = _font_descriptor(doc, xref)
            if not d:
                continue
            famname, fname, _ = d
            fam = family_of(fname) or family_of(famname)
            if fam and famname:
                hints.setdefault(famname, fam)
    return hints


def _type3_width_hints(doc, page):
    """PyMuPDF 1.25.x 的 Type3 span 字体名统一是 "Unnamed-T3"，看不出 xref。

    这时用字宽指纹：拿每个候选 Type3 字体的 /Widths，按 trace 里的字符 gid 算一遍理论宽度，
    与实际 bbox 宽度比，误差最小且同为 serif（或同为 sans）的那一族的字族可用。
    字重分不清（同族的 regular/bold 宽度常常完全一样），所以只返回字族。
    返回 {(x0,y0,x1,y1)取整: fam 或 None}，按 span bbox 取用。
    """
    try:
        fonts = [f for f in page.get_fonts(full=True) if f[2] == "Type3"]
    except Exception:
        return {}
    if not fonts:
        return {}

    widths = {}
    for f in fonts:
        s = doc.xref_get_key(f[0], "Widths")[1]
        if not isinstance(s, str):
            continue
        w = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", s)]
        if w:
            widths[f[0]] = w
    if not widths:
        return {}

    hints = _family_hints(doc)
    fams = {}
    for x in widths:
        d = _font_descriptor(doc, x)
        fam = None
        if d:
            fam = family_of(d[1]) or family_of(d[0]) or hints.get(d[0])
        fams[x] = fam

    out = []
    for t in page.get_texttrace():   # 这里返回 [(bbox, fam)]，用中心点落区匹配（get_text 的 bbox 与 trace 有 0.1pt 级差异）
        if t.get("font") != "Unnamed-T3":
            continue
        bw = t["bbox"][2] - t["bbox"][0]
        if bw <= 0 or not t.get("chars"):
            continue
        gids = [c[1] for c in t["chars"]]
        errs = {}
        for x, w in widths.items():
            if any(g >= len(w) for g in gids):
                continue
            calc = sum(w[g] for g in gids) * t["size"] / 1000.0
            errs[x] = abs(calc - bw) / bw
        if not errs:
            continue
        m = min(errs.values())
        near = {fams[x] for x, e in errs.items() if e <= m + 0.02}   # 2 个百分点内的都算候选
        near.discard(None)
        fam = next(iter(near)) if len(near) == 1 else None
        out.append((tuple(t["bbox"]), fam))
    return out


def _width_hint_for(hints, bbox):
    """在 [(bbox, fam)] 里找中心点落在 bbox 内的那条提示。"""
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    for tb, fam in hints:
        if tb[0] - 1 <= cx <= tb[2] + 1 and tb[1] - 1 <= cy <= tb[3] + 1:
            return fam
    return None


def face_key(fam, wght):
    # 注意 "sans" 和 "serif" 首字母都是 s，不能取 fam[0]（会让同字重的两款字形互相覆盖）
    return "%s%d" % ("s" if fam == "sans" else "r", int(wght))     # s400 / r700


# ------------------------------------------------------------------ 字体
def first_existing(paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def instance_face(src, dst, wght):
    """可变字体 → 静态字重；普通字体直接复制。"""
    if os.path.exists(dst):
        return dst
    from fontTools.ttLib import TTFont
    font = TTFont(src)
    if "fvar" in font:
        from fontTools.varLib.instancer import instantiateVariableFont
        try:
            instantiateVariableFont(font, {"wght": wght}, inplace=True, updateFontNames=True)
        except ValueError:
            # 这款可变字体没有该字重的命名实例（Noto Sans SC 只有 100/300/350/400/500/700/900，
            # 没有 600/800）：重来一遍，取最接近的命名实例，保证字形与字体名一致。
            avail = [int(i.coordinates["wght"]) for i in font["fvar"].instances
                     if "wght" in i.coordinates]
            if not avail:
                raise
            near = min(avail, key=lambda v: (abs(v - wght), v))
            font = TTFont(src)
            instantiateVariableFont(font, {"wght": near}, inplace=True, updateFontNames=True)
        font.save(dst)
    else:
        if src.lower().endswith(".ttc"):
            from fontTools.ttLib import TTCollection
            TTCollection(src).fonts[0].save(dst)
        else:
            font.save(dst)
    return dst


def subset_face(src, dst, chars):
    from fontTools import subset as fsub
    from fontTools.ttLib import TTFont
    font = TTFont(src)
    opts = fsub.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    sub = fsub.Subsetter(options=opts)
    sub.populate(text=chars)
    sub.subset(font)
    font.save(dst)
    return dst


# ------------------------------------------------------------------ 原文取样
def spans_of(page):
    """取本页所有 span：bbox / 字号 / 颜色 / 基线原点。"""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            for s in ln.get("spans", []):
                if not s["text"].strip():
                    continue
                c = s.get("color", 0)
                out.append({"bbox": s["bbox"], "size": s["size"],
                            "color": f"#{c:06x}", "text": s["text"],
                            "font": s.get("font", ""), "origin": s.get("origin")})
    return out


def spans_in(spans, bbox):
    """只取「中心落在条目框内」的 span，避免把相邻块的颜色/基线带进来。"""
    bx = bbox
    hit = []
    for s in spans:
        r = s["bbox"]
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        if bx[0] - 1 <= cx <= bx[2] + 1 and bx[1] - 1 <= cy <= bx[3] + 1:
            hit.append(s)
    if hit:
        return hit
    return [s for s in spans
            if not (s["bbox"][2] <= bx[0] or s["bbox"][0] >= bx[2]
                    or s["bbox"][3] <= bx[1] or s["bbox"][1] >= bx[3])]


def color_for(spans, bbox):
    tally = {}
    for s in spans_in(spans, bbox):
        tally[s["color"]] = tally.get(s["color"], 0) + len(s["text"].strip())
    if not tally:
        return None
    return max(tally.items(), key=lambda kv: kv[1])[0]


def origin_for(spans, bbox):
    """首行最左 span 的基线原点（同排各 span 顶边会差零点几磅，先定行再取最左）。"""
    ss = [s for s in spans_in(spans, bbox) if s.get("origin")]
    if not ss:
        return None
    top = min(z["bbox"][1] for z in ss)
    first = [z for z in ss if z["bbox"][1] <= top + 3.0]
    s = min(first, key=lambda z: z["bbox"][0])
    return [round(float(s["origin"][0]), 2), round(float(s["origin"][1]), 2)]


# ------------------------------------------------------------------ 标记解析
def plain(zh):
    """去掉标记，只留文字（字体子集化取样用）。"""
    return re.sub(r"<[^>]+>", "", zh)


def parse(zh):
    """-> [(文字, 粗体, 颜色|None, 上标, 斜体)]；"\\n" 表示强制换行。"""
    runs, stack = [], []
    bold, sup, ital, col, buf = 0, 0, 0, None, ""

    def flush():
        nonlocal buf
        if buf:
            runs.append((buf, bool(bold), col, bool(sup), bool(ital)))
            buf = ""

    for m in re.finditer(
            r"<br\s*/?>|<b>|</b>|<i>|</i>|<sup>|</sup>|<([yur])>|</([yur])>|([^<]+)", zh, re.S):
        tok = m.group(0)
        if tok.startswith("<br"):
            flush(); runs.append(("\n", False, col, False, False)); continue
        if tok == "<b>":
            flush(); bold += 1; continue
        if tok == "</b>":
            flush(); bold = max(0, bold - 1); continue
        if tok == "<i>":
            flush(); ital += 1; continue
        if tok == "</i>":
            flush(); ital = max(0, ital - 1); continue
        if tok == "<sup>":
            flush(); sup += 1; continue
        if tok == "</sup>":
            flush(); sup = max(0, sup - 1); continue
        if m.group(1):
            flush(); stack.append(col); col = TAG_COLORS[m.group(1)]; continue
        if m.group(2):
            flush(); col = stack.pop() if stack else None; continue
        buf += m.group(3)
    flush()
    return runs


def is_cjk(ch):
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF) or (0x3400 <= o <= 0x4DBF) or (0xF900 <= o <= 0xFAFF) \
        or (0x3000 <= o <= 0x303F) or (0xFF00 <= o <= 0xFFEF) \
        or o in (0x2018, 0x2019, 0x201C, 0x201D, 0x2014)


def tokenize(text):
    """中文逐字断行；西文/数字/URL 作为整词，不从中间劈开。"""
    toks, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == " ":
            j = i + 1
            while j < n and text[j] == " ":
                j += 1
            toks.append(text[i:j]); i = j
        elif is_cjk(ch):
            toks.append(ch); i += 1
        else:
            j = i
            while j < n and text[j] != " " and not is_cjk(text[j]):
                j += 1
            toks.append(text[i:j]); i = j
    return toks


def wrap(runs, F, size, width):
    lines, cur, w = [], [], 0.0
    for text, bold, col, sup, ital in runs:
        if text == "\n":
            lines.append(cur); cur, w = [], 0.0
            continue
        f = F[(bold, col)]
        fs = size * SUP_SCALE if sup else size
        for tok in tokenize(text):
            tw = f.text_length(tok, fs)
            if tw > width:
                buf = ""
                for ch in tok:
                    cw = f.text_length(ch, fs)
                    if w + cw > width and (cur or buf):
                        if buf:
                            cur.append((buf, bold, col, sup, ital)); buf = ""
                        lines.append(cur); cur, w = [], 0.0
                    buf += ch
                    w += cw
                if buf:
                    cur.append((buf, bold, col, sup, ital))
                continue
            # 避头点允许探出一点；上标必须贴住前一个字，不另起一行
            if (w + tw > width and cur and tok.strip()
                    and tok[0] not in CLOSE and not sup):
                lines.append(cur); cur, w = [], 0.0
            cur.append((tok, bold, col, sup, ital)); w += tw
    if cur:
        lines.append(cur)
    return [ln for ln in lines if ln]


def draw(page, x, y, line, F, size, colors, fnames, rotate=0, stroke=False, bw=0.0):
    for text, bold, col, sup, ital in line:
        fname = fnames[(bold, col)]
        fs = size * SUP_SCALE if sup else size
        yy = y - size * SUP_RISE if sup else y
        kw = {}
        if ital and not sup and rotate in (0, 180):
            kw["morph"] = (fitz.Point(x, yy), SHEAR)   # 合成倾斜（中文字体多无斜体字面）
        page.insert_text((x, yy), text, fontname=fname, fontsize=fs,
                         color=colors[(bold, col)], rotate=rotate,
                         render_mode=1 if stroke else 0, border_width=bw, **kw)
        w = F[(bold, col)].text_length(text, fs)
        if rotate in (0, 180):
            x += w
        else:
            y -= w


# ------------------------------------------------------------------ 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--work", default="_中间件")
    ap.add_argument("--spec", default="", help="版式清单；缺省自动找 spec_final.json / spec.json")
    ap.add_argument("--zh", default="zh.json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--footer-zh", default="", help="页脚眉题的中文（省略则不改页脚）")
    ap.add_argument("--weight-floor", type=int, default=0,
                    help="字重下限：默认 0＝完全照原文。除非用户明确要求，不要改默认值；用户同意时可传 350（DemiLight，最近的一档加重）或 400（Regular）")
    ap.add_argument("--font-map", choices=("source", "role"), default="source",
                    help="字族/字重怎么定：source=跟原文（默认）；role=按条目角色固定映射（旧行为）")
    ap.add_argument("--clean-lineart", default="",
                    help="这些页把矢量线一并擦掉（如参考文献页原有的链接下划线）")
    args = ap.parse_args()
    clean = {int(x) for x in re.split(r"[,，\s]+", args.clean_lineart) if x.strip().isdigit()}

    spec_path = args.spec
    if not spec_path:
        for cand in ("spec_final.json", "spec.json"):
            p = os.path.join(args.work, cand)
            if os.path.exists(p):
                spec_path = p
                break
    if not spec_path:
        raise SystemExit(f"找不到版式清单：{args.work}/spec.json")
    spec = json.load(open(spec_path, encoding="utf-8-sig"))
    zh_path = args.zh if os.path.isabs(args.zh) else os.path.join(args.work, args.zh)
    zh = json.load(open(zh_path, encoding="utf-8-sig"))

    fdir = os.path.join(args.work, "fonts")
    os.makedirs(fdir, exist_ok=True)
    sans_src = first_existing([SANS_VF] + FALLBACK_SANS)
    serif_src = first_existing([SERIF_VF] + FALLBACK_SERIF)
    if not sans_src or not serif_src:
        raise SystemExit("找不到中文字体：请确认 assets/fonts/ 下的两个 TTF 存在，"
                         "或设置 REPORT_ZH_SANS_VF / REPORT_ZH_SERIF_VF")
    chars = "".join(plain(v) for v in zh.values()) + args.footer_zh
    chars += "0123456789．.%％—–·、，。：；（）「」“”’《》©｜"

    todo = [x for x in spec if zh.get(x["id"]) or x.get("footer")]
    missing = [x["id"] for x in spec
               if not zh.get(x["id"]) and not x.get("footer") and x["kind"] != "skip"]

    doc = fitz.open(args.pdf)
    # 先取样原文颜色与基线，再擦除
    sampled = {}
    for pno in range(1, doc.page_count + 1):
        sampled[pno] = spans_of(doc[pno - 1])
    for x in todo:
        sp = sampled.get(x["page"], [])
        if not x.get("color"):
            x["color"] = color_for(sp, x["bbox"]) or "#2e2e38"
        if not x.get("origin"):
            o = origin_for(sp, x["bbox"])
            if o:
                x["origin"] = o
    # 字族 / 字重：默认跟原文走（--font-map source），认不出时回落「按角色」的旧映射
    fallback_fam = fallback_w = desc_hits = 0
    desc_cache = {}
    fam_hints = [None]
    t3_hints = {}

    def descriptor_face(fontname):
        """字体名认不出时，从 /FontDescriptor 补认字族与字重。 -> (fam, wght) / (None, None)"""
        m = re.search(r"\((\d+)\s+0\s+R\)", fontname or "")
        if not m:
            return None, None
        xref = int(m.group(1))
        if xref in desc_cache:
            return desc_cache[xref]
        fam = wght = None
        d = _font_descriptor(doc, xref)
        if d:
            famname, fname, wt = d
            fam = family_of(fname) or family_of(famname)
            if fam is None:
                if fam_hints[0] is None:
                    fam_hints[0] = _family_hints(doc)
                fam = fam_hints[0].get(famname)
            if wt is not None and 1 <= wt <= 900:
                wght = int(wt)
            else:
                wght = weight_of(fname)
        desc_cache[xref] = (fam, wght)
        return desc_cache[xref]

    for x in todo:
        fam = wght = None
        if args.font_map == "source":
            sp = spans_in(sampled.get(x["page"], []), x["bbox"])
            if sp:
                tally = {}
                for s in sp:
                    tally[s["font"]] = tally.get(s["font"], 0) + len(s["text"].strip())
                name = max(tally.items(), key=lambda kv: kv[1])[0]
                fam, wght = family_of(name), weight_of(name)
                if fam is None and name == "Unnamed-T3":
                    # PyMuPDF 1.25.x：Type3 span 名统一为 Unnamed-T3，用字宽指纹判字族
                    if x["page"] not in t3_hints:
                        t3_hints[x["page"]] = _type3_width_hints(doc, doc[x["page"] - 1])
                    hh = t3_hints[x["page"]]
                    for s in sorted(sp, key=lambda s: -len(s["text"].strip())):
                        hfam = _width_hint_for(hh, s["bbox"])
                        if hfam:
                            fam = hfam
                            desc_hits += 1
                            break
                if not fam or not wght:
                    dfam, dwght = descriptor_face(name)
                    if dfam or dwght:
                        desc_hits += 1
                    fam = fam or dfam
                    wght = wght or dwght
        role = STYLE.get(x["kind"], STYLE["body"])[0]
        if not fam:
            fam = "serif" if role.startswith("serif") else "sans"
            fallback_fam += 1
        if not wght:
            wght = 700 if role.endswith("bold") else 400
            fallback_w += 1
        if args.weight_floor and int(wght) < args.weight_floor < 700:
            wght = args.weight_floor
        x["_fam"], x["_wght"] = fam, int(wght)

    # 只实例化真正用得到的字重（每族再加一个 700 供 <b> 用）
    need = {("sans", 400)}
    for x in todo:
        need.add((x["_fam"], x["_wght"]))
        need.add((x["_fam"], 700))
    src_of = {"sans": sans_src, "serif": serif_src}
    files, FONTS = {}, {}
    for fam, wght in sorted(need):
        base = instance_face(src_of[fam], os.path.join(fdir, "%s%d.ttf" % (fam, wght)), wght)
        sub = subset_face(base, os.path.join(fdir, "%s%d_sub.ttf" % (fam, wght)), chars)
        key = face_key(fam, wght)
        files[key] = sub
        FONTS[key] = fitz.Font(fontfile=sub)
    if args.font_map == "source":
        extra = ("，其中从 FontDescriptor 补认 %d 条" % desc_hits) if desc_hits else ""
        print("字体映射：跟原文走（字族回落 %d 条、字重回落 %d 条%s）；实例化 %d 个字号档"
              % (fallback_fam, fallback_w, extra, len(files)))

    # 没给中文页脚就不动页脚
    if not args.footer_zh:
        for x in spec:
            if x.get("kind") != "skip":
                x.pop("footer", None)

    by_page = {}
    for x in todo:
        if x["kind"] == "skip" or zh.get(x["id"]) is None and not x.get("footer"):
            continue
        by_page.setdefault(x["page"], []).append(x)

    # ① 擦除
    for pno, items in by_page.items():
        page = doc[pno - 1]
        for x in items:
            r = x["bbox"]
            page.add_redact_annot(fitz.Rect(r[0] - 0.6, r[1] - 1.2, r[2] + 0.6, r[3] + 1.2))
        page.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_NONE,
            graphics=(fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if pno in clean
                      else fitz.PDF_REDACT_LINE_ART_NONE),
            text=fitz.PDF_REDACT_TEXT_REMOVE)

    # ② 回填
    for pno, items in by_page.items():
        page = doc[pno - 1]
        for key, path in files.items():
            page.insert_font(fontname=key, fontfile=path)

        for x in items:
            x0, y0, x1, y1 = x["bbox"]
            base = tuple(int(x["color"][i:i + 2], 16) / 255 for i in (1, 3, 5))
            colors = {(b, c): (tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)) if c else base)
                      for b in (0, 1) for c in (None, "#ffe600", "#215e9e", "#e60028")}
            fam = x.get("_fam", "sans")
            reg = face_key(fam, x.get("_wght", 400))
            if reg not in FONTS:
                reg = "s400"
            boldface = face_key(fam, 700)
            if boldface not in FONTS:
                boldface = "s700"
            Fk, fnames = {}, {}
            for b in (0, 1):
                f = boldface if b else reg
                for c in (None, "#ffe600", "#215e9e", "#e60028"):
                    Fk[(b, c)] = FONTS[f]
                    fnames[(b, c)] = f

            # 页脚
            if x.get("footer"):
                num = x["footer"]
                f = FONTS["s400"]
                nw = f.text_length(num, 7.0)
                page.insert_text((x1 - nw, y0 + 7.0), num, fontname="s400",
                                 fontsize=7.0, color=base)
                mw = f.text_length(args.footer_zh, 7.0)
                page.insert_text((x1 - nw - 12 - mw, y0 + 7.0), args.footer_zh,
                                 fontname="s400", fontsize=7.0, color=base)
                continue

            _face, delta = STYLE.get(x["kind"], STYLE["body"])
            size = x["size"] + delta
            if x["kind"] == "cell":
                size = min(size, 8.8)
            o = x.get("origin")
            ox = o[0] if o else x0 + x.get("pad_x", 0.0)
            if x["kind"] in ("title", "display"):
                h = y1 - y0
                if x["kind"] == "display":
                    # 汉字墨迹占满字身，同字号英文只有约 0.72 大写字高：
                    # 把展示字挤进「上一块底边 ~ 下一块顶边」这段真实空档里
                    thr = y0 + 0.4 * h
                    ups = [q["bbox"][3] for q in items if q is not x and q["bbox"][3] <= thr]
                    dns = [q["bbox"][1] for q in items if q is not x and q["bbox"][1] >= thr]
                    above = max(ups) if ups else y0
                    below = min(dns) if dns else y1
                    cap = below - above - 8.0
                    size = min(0.78 * size, max(40.0, cap))
                    oy = below - 4.0 - 0.12 * size
                elif h > 1.5 * size:
                    oy = y0 + 0.86 * size
                else:
                    oy = y1 - 0.18 * h
                    size *= 0.80
            elif o and (o[1] - y0) <= 1.5 * size:
                oy = o[1]
            else:
                oy = y0 + 0.86 * size
            tx = ox
            width = max(10.0, x1 - tx - 0.5)
            stroke = (x["kind"] == "display")
            bw = max(0.5, 0.022 * size) if stroke else 0.0

            runs = parse(zh[x["id"]])
            if x["kind"] == "rot":
                s = size
                total = sum(Fk[(b, c)].text_length(t, s * SUP_SCALE if p else s)
                            for ln in wrap(runs, Fk, s, max(10.0, (y1 - y0) - 1.0))
                            for t, b, c, p in ln)
                ystart = min(y1 - 1.0, (y0 + y1) / 2 + total / 2)
                for ln in wrap(runs, Fk, s, max(10.0, (y1 - y0) - 1.0)):
                    draw(page, ox, ystart, ln, Fk, s, colors, fnames, rotate=90)
                    ystart -= sum(Fk[(b, c)].text_length(t, s * SUP_SCALE if p else s)
                                  for t, b, c, p in ln)
                continue

            s = size
            while s >= 3.6:
                lines = wrap(runs, Fk, s, width)
                avail = (y1 - oy) + 0.30 * s
                need = (len(lines) - 1) * s * 1.34
                if need <= avail + 0.6:
                    break
                s -= 0.2
            y = oy
            for ln in lines:
                draw(page, tx, y, ln, Fk, s, colors, fnames, stroke=stroke, bw=bw)
                y += s * 1.34

    out = args.out or (os.path.splitext(os.path.basename(args.pdf))[0] + "_中文版.pdf")
    tmp = out.replace(".pdf", ".new.pdf")
    doc.save(tmp, garbage=4, deflate=True, clean=True)
    doc.close()
    try:
        os.replace(tmp, out)
    except PermissionError:
        out = tmp
        print("! 目标文件被占用，已另存为 .new.pdf")
    print(f"saved: {out}")
    print(f"回填 {len(todo)} 条；缺译文 {len(missing)} 条；"
          f"{os.path.getsize(out) / 1048576:.2f} MB")
    if missing:
        print("  缺译:", missing[:12])
    return 0


if __name__ == "__main__":
    sys.exit(main())
