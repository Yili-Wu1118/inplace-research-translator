# -*- coding: utf-8 -*-
"""换栏 / 跨页「续句」识别与接缝体检（seam），供 build_spec.py 与 check_seams.py 共用。

要点：原位保真模式下，一句话被版式切成两块（左栏底 → 右栏顶、或上页底 → 下页顶）时，
两块各自成条、各自翻译，极易出现「日期写两遍」「右栏以半句开头」这类读不通的问题。
本模块负责把这种「续句链」找出来，并给出可机械判定的接缝检查。

判定续句（三条同时满足）：
  1. A 是同栏最靠下的一段，且原文末尾不是句末标点（先去掉句末上标脚注号再判断）；
  2. B 是下一栏/下一页最靠上的一段，且是正文类条目（标题、表格、脚注不参与）；
  3. B 以小写字母开头、或以连接词开头，或 A 的末词是虚词（and / of / to / the …）。
"""
from __future__ import annotations

import re

BODY_KINDS = {"body", "runin", "lede", "deck", "quote"}
END_PUNCT = "。．.!?！？；;：…"
TRAIL_CLOSE = "”’\"'）)]】》"
X_TOL = 30.0          # 同栏判定：条目 x0 相差不超过此值（容纳段首缩进）

CONNECTIVES = {
    "and", "or", "but", "so", "yet", "nor", "for", "to", "of", "in", "on", "at", "by",
    "as", "with", "from", "than", "that", "which", "while", "where", "when", "how",
    "what", "who", "whose", "if", "into", "over", "under", "between", "through",
    "can", "could", "may", "might", "will", "would", "shall", "should", "must",
    "is", "are", "was", "were", "has", "have", "had", "do", "does", "did",
    "not", "no", "also", "both", "each", "such", "its", "their", "this", "these",
    "those", "his", "her", "our", "your", "there", "then", "thus", "hence",
}

FUNC_TAIL = {
    "and", "or", "but", "of", "to", "the", "a", "an", "for", "with", "in", "on",
    "at", "by", "as", "that", "which", "from", "than", "between", "into", "over",
    "under", "per", "via", "its", "their", "this", "these", "those", "such", "both",
    "is", "are", "was", "were", "has", "have", "had", "not", "no", "any", "each",
}

_SUP_TAIL = re.compile(r"[。．.,;:：！？!?…][”’\"'）)\]】]?\s*\d{1,3}\s*$")


# ------------------------------------------------------------------ 文本判定
def strip_sup(text: str) -> str:
    """去掉句末的上标脚注号（正文脚注编号在抽取文本里是平铺数字）。"""
    s = (text or "").rstrip()
    if _SUP_TAIL.search(s):
        s = re.sub(r"\s*\d{1,3}\s*$", "", s).rstrip()
    return s


def is_ended(text: str) -> bool:
    """原文这段是否已收句（末尾是句末标点，或本来就没有文字）。"""
    s = strip_sup((text or "").strip()).rstrip(TRAIL_CLOSE)
    return (not s) or s.endswith(tuple(END_PUNCT))


def starts_continuation(text: str, prev_text: str) -> bool:
    """下一块是否像是「同一句的后半截」。"""
    t = (text or "").lstrip()
    if not t:
        return False
    if t[0].islower():
        return True
    head = re.split(r"[\s,，、。；]", t)[0].lower().strip("(“‘")
    if head in CONNECTIVES:
        return True
    tail = re.split(r"[\s]", strip_sup(prev_text).strip())[-1].lower()
    return tail.strip(".,;:”’\"'()") in FUNC_TAIL


# ------------------------------------------------------------------ 续句链
def columns(items, x_tol: float = X_TOL):
    """把一页的条目按 x0 聚成栏，返回 [[自上而下的条目], …]，按从左到右排列。"""
    xs = sorted({round(float(it["bbox"][0]), 1) for it in items})
    if not xs:
        return []
    groups = [[xs[0]]]
    for x in xs[1:]:
        if x - groups[-1][-1] <= x_tol:
            groups[-1].append(x)
        else:
            groups.append([x])
    cols = [[] for _ in groups]
    for it in items:
        x0 = float(it["bbox"][0])
        best, dist = None, 1e9
        for i, g in enumerate(groups):
            d = 0.0 if g[0] - 0.6 <= x0 <= g[-1] + 0.6 else min(abs(x0 - g[0]), abs(x0 - g[-1]))
            if d < dist:
                best, dist = i, d
        cols[best].append(it)
    for c in cols:
        c.sort(key=lambda it: (float(it["bbox"][1]), float(it["bbox"][0])))
    return [c for c in cols if c]


def _body_items(items):
    out = []
    for it in items:
        if it.get("kind") not in BODY_KINDS or it.get("footer"):
            continue
        if len((it.get("en") or "").strip()) < 8:
            continue
        bbox = it.get("bbox") or [0, 0, 0, 0]
        if float(bbox[1]) > 800:            # 页面底部的眉题/页码
            continue
        out.append(it)
    return out


def _link(a, b) -> bool:
    if not (a and b):
        return False
    if b.get("kind") not in BODY_KINDS or b.get("footer"):
        return False
    return (not is_ended(a.get("en", ""))) and starts_continuation(b.get("en", ""), a.get("en", ""))


def _flush_right(item, col) -> bool:
    """A 是否顶到本栏右边界——句子被版式切断时，断行处一定接近右边界；
    短行（列表项、段落最后一行）不算，避免把「页末短行 + 下页新段」误判成续句。"""
    right = max(float(it["bbox"][2]) for it in col)
    return float(item["bbox"][2]) >= right - 25.0


def detect_chains(items):
    """返回 [(A, B), …]：A 的句子在 B 处继续（同一句被版式切开）。"""
    pages = {}
    for it in _body_items(items):
        pages.setdefault(int(it["page"]), []).append(it)
    pnos = sorted(pages)
    chains = []
    for pi, pno in enumerate(pnos):
        cols = columns(pages[pno])
        for ci in range(len(cols) - 1):
            a, b = cols[ci][-1], cols[ci + 1][0]
            if _flush_right(a, cols[ci]) and _link(a, b):
                chains.append((a, b))
        if pi + 1 < len(pnos):
            nxt = columns(pages[pnos[pi + 1]])
            if nxt and cols:
                a, b = cols[-1][-1], nxt[0][0]
                if _flush_right(a, cols[-1]) and _link(a, b):
                    chains.append((a, b))
    return chains


# ------------------------------------------------------------------ 接缝体检
def _norm(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"[\s\u3000，。、；：（）()「」『』“”‘’\-—–·.,;:!?%]", "", s)


def _lcs(a: str, b: str):
    """最长公共子串：返回 (长度, 子串)。"""
    if not a or not b:
        return 0, ""
    prev = [0] * (len(b) + 1)
    best, end = 0, 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, end = cur[j], i
        prev = cur
    return best, a[end - best:end]


BAD_START = "的，。、；：）」』》〉】”’"


def _dup_threshold(frag: str, min_dup: int) -> int:
    """重复片段的判定门槛：含汉字或数字时按 min_dup；纯拉丁字符（品牌名等）放宽一倍，
    避免把英文里正常的同词重复误报成中文重复。"""
    has_cjk = any("\u4e00" <= c <= "\u9fff" for c in frag)
    has_digit = any(c.isdigit() for c in frag)
    return min_dup if (has_cjk or has_digit) else max(12, min_dup * 2)


def check_pair(en_a: str, zh_a: str, en_b: str, zh_b: str, min_dup: int = 6):
    """检查一条续句链的译文接缝，返回 [(级别, 说明), …]；级别 ∈ {'FAIL','WARN'}。"""
    out = []
    if not (zh_a or "").strip() or not (zh_b or "").strip():
        out.append(("FAIL", "续句链有一段缺译文"))
        return out

    n_a, n_b = _norm(zh_a), _norm(zh_b)
    size, frag = _lcs(n_a, n_b)
    if size >= _dup_threshold(frag, min_dup):
        out.append(("FAIL", f"跨缝重复「{frag}」（{size} 字，前段已说过，后段不要再说一遍）"))

    head = zh_b.lstrip()[:1]
    if head and head in BAD_START:
        out.append(("FAIL", f"后段以「{head}」开头，读起来像断头句"))

    if zh_a.rstrip().endswith(("。", "！", "？")) and not is_ended(en_a):
        out.append(("WARN", "前段中文擅自收句（原文此处未完），跨栏后会被读成两句话"))

    if re.search(r"[，、；：]$", zh_a.rstrip()) and zh_b.lstrip()[:1] in "，、；：":
        out.append(("FAIL", "前后段都以标点开头/收尾，标点重复"))

    return out
