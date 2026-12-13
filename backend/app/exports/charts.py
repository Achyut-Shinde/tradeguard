"""Infographics for the PDF report, drawn with reportlab.graphics (vector, no extra packages).

    risk_gauge        semicircle 0–100 with CLEAR / REVIEW / BLOCKED bands and a needle
    share_bar         blocked share (sure part + uncertain part) against the 50% line
    ownership_diagram supplier at the bottom, owners stacked above by level, arrows with %
    owner_bars        direct owners of the supplier and their share
"""
from __future__ import annotations

import math
from collections import defaultdict

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String, Wedge
from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.exports.fonts import BOLD, REGULAR

GREEN, AMBER, RED = colors.HexColor("#2e7d32"), colors.HexColor("#ef8f00"), colors.HexColor("#c62828")
NAVY, GREY, LIGHT = colors.HexColor("#1f3a5f"), colors.HexColor("#78909c"), colors.HexColor("#eceff1")
VERDICT_COLOURS = {"BLOCKED": RED, "REVIEW": AMBER, "CLEAR": GREEN}
STATUS_COLOURS = {"LISTED": RED, "BLOCKED": colors.HexColor("#e65100"), "REVIEW": AMBER,
                  "LINKED": colors.HexColor("#8d6e63"), "OTHER": GREY, "SUPPLIER": NAVY}


def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _fit(text: str, font: str, size: float, width: float) -> str:
    """Shorten text with … so it fits `width` points."""
    text = " ".join((text or "").split())
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text + "…"


def risk_gauge(score: int, verdict: str, width: float = 200, height: float = 140) -> Drawing:
    d = Drawing(width, height)
    cx, cy, r_out, r_in = width / 2, 14, 84, 56
    for lo, hi, colour in ((0, 39, GREEN), (40, 89, AMBER), (90, 100, RED)):
        d.add(Wedge(cx, cy, r_out, 180 - 1.8 * (hi + 0.5), 180 - 1.8 * (lo - 0.5), radius1=r_in,
                    fillColor=colour, strokeColor=colors.white, strokeWidth=1.5))
    angle = math.radians(180 - 1.8 * max(0, min(100, score)))
    d.add(Line(cx, cy, cx + (r_out - 6) * math.cos(angle), cy + (r_out - 6) * math.sin(angle),
               strokeColor=NAVY, strokeWidth=3))
    d.add(Circle(cx, cy, 6, fillColor=NAVY, strokeColor=NAVY))
    d.add(String(cx, cy + 22, str(score), fontName=BOLD, fontSize=22, fillColor=NAVY, textAnchor="middle"))
    d.add(String(cx, height - 10, f"Risk score — {verdict}", fontName=BOLD, fontSize=10,
                 fillColor=VERDICT_COLOURS.get(verdict, NAVY), textAnchor="middle"))
    for value, label in ((0, "0"), (40, "40"), (90, "90"), (100, "100")):
        a = math.radians(180 - 1.8 * value)
        d.add(String(cx + (r_out + 8) * math.cos(a), cy + (r_out + 8) * math.sin(a) - 3, label, fontName=REGULAR,
                     fontSize=7, fillColor=GREY, textAnchor="middle"))
    return d


def share_bar(low: float, high: float, width: float = 470, height: float = 62) -> Drawing:
    """Grey track 0–100%, red = blocked share we are sure of, amber = could also be blocked (unknown)."""
    d = Drawing(width, height)
    x0, y0, w, h = 10, 22, width - 20, 16
    scale = w / 100
    d.add(Rect(x0, y0, w, h, fillColor=LIGHT, strokeColor=None))
    if high > low:
        d.add(Rect(x0 + low * scale, y0, (min(high, 100) - low) * scale, h, fillColor=AMBER, strokeColor=None))
    if low > 0:
        d.add(Rect(x0, y0, min(low, 100) * scale, h, fillColor=RED, strokeColor=None))
    d.add(Line(x0 + 50 * scale, y0 - 6, x0 + 50 * scale, y0 + h + 6, strokeColor=NAVY, strokeWidth=1.5,
               strokeDashArray=[3, 2]))
    d.add(String(x0 + 50 * scale, y0 + h + 9, "50% threshold", fontName=BOLD, fontSize=7.5, fillColor=NAVY,
                 textAnchor="middle"))
    for v in (0, 25, 75, 100):
        d.add(String(x0 + v * scale, y0 - 10, f"{v}%", fontName=REGULAR, fontSize=7, fillColor=GREY,
                     textAnchor="middle"))
    d.add(Rect(x0, 2, 8, 6, fillColor=RED, strokeColor=None))
    d.add(String(x0 + 11, 2, f"blocked share (sure): {low:g}%", fontName=REGULAR, fontSize=7.5))
    d.add(Rect(x0 + 170, 2, 8, 6, fillColor=AMBER, strokeColor=None))
    d.add(String(x0 + 181, 2, f"could be blocked if unknown shares are high: up to {high:g}%", fontName=REGULAR,
                 fontSize=7.5))
    return d


def _levels(tree: list[dict], supplier: str) -> dict[str, int]:
    """Level of every node above the supplier (1 = direct owner)."""
    owners_of = defaultdict(list)
    for t in tree:
        owners_of[t["asset"]].append(t["owner"])
    level, frontier = {supplier: 0}, [supplier]
    while frontier:
        nxt = []
        for node in frontier:
            for owner in owners_of[node]:
                if owner not in level and level[node] < 3:
                    level[owner] = level[node] + 1
                    nxt.append(owner)
        frontier = nxt
    return level


def ownership_diagram(tree: list[dict], supplier_id: str, supplier_name: str, width: float = 480,
                      per_row: int = 4) -> Drawing | None:
    if not tree:
        return None
    level = _levels(tree, supplier_id)
    status = {t["owner"]: t["status"] for t in tree}
    names = {t["owner"]: t["owner_name"] for t in tree} | {supplier_id: supplier_name}
    rows: dict[int, list[str]] = defaultdict(list)
    for node, lv in sorted(level.items(), key=lambda kv: (kv[1], status.get(kv[0], "") != "LISTED", kv[0])):
        rows[lv].append(node)
    depth = max(rows)
    row_h, box_w, box_h = 74, (width - 20) / per_row - 10, 34
    height = (depth + 1) * row_h + 26
    d = Drawing(width, height)
    pos: dict[str, tuple[float, float]] = {}
    for lv in range(depth + 1):
        shown = rows[lv][:per_row]
        hidden = len(rows[lv]) - len(shown)
        y = 14 + lv * row_h
        slot = (width - 20) / max(1, len(shown) + (1 if hidden else 0))
        for i, node in enumerate(shown):
            x = 10 + i * slot + (slot - box_w) / 2
            pos[node] = (x, y)
            kind = "SUPPLIER" if node == supplier_id else status.get(node, "OTHER")
            fill = STATUS_COLOURS.get(kind, GREY)
            d.add(Rect(x, y, box_w, box_h, rx=5, ry=5, fillColor=fill, strokeColor=colors.white, strokeWidth=1))
            name = names.get(node, node)
            d.add(String(x + box_w / 2, y + box_h - 13, _fit(name, BOLD, 7, box_w - 8), fontName=BOLD, fontSize=7,
                         fillColor=colors.white, textAnchor="middle"))
            d.add(String(x + box_w / 2, y + 7, "SUPPLIER" if node == supplier_id else kind, fontName=REGULAR,
                         fontSize=6.5, fillColor=colors.white, textAnchor="middle"))
        if hidden:
            x = 10 + len(shown) * slot + (slot - box_w) / 2
            d.add(Rect(x, y, box_w, box_h, rx=5, ry=5, fillColor=LIGHT, strokeColor=GREY, strokeDashArray=[2, 2]))
            d.add(String(x + box_w / 2, y + box_h / 2 - 3, f"+{hidden} more owners", fontName=REGULAR, fontSize=7.5,
                         fillColor=GREY, textAnchor="middle"))
        d.add(String(width - 4, y + box_h + 4, "supplier" if lv == 0 else f"level {lv}", fontName=REGULAR,
                     fontSize=6.5, fillColor=GREY, textAnchor="end"))
    for t in tree:
        if t["owner"] in pos and t["asset"] in pos:
            (ox, oy), (ax, ay) = pos[t["owner"]], pos[t["asset"]]
            x1, y1, x2, y2 = ox + box_w / 2, oy, ax + box_w / 2, ay + box_h
            counted = t["status"] in ("LISTED", "BLOCKED", "REVIEW")
            colour = RED if counted else GREY
            d.add(Line(x1, y1, x2, y2 + 3, strokeColor=colour, strokeWidth=1.6 if counted else 0.8))
            ang = math.atan2(y2 - y1, x2 - x1)
            tip = (x2, y2 + 1)
            d.add(Polygon([tip[0], tip[1], tip[0] - 7 * math.cos(ang - 0.4), tip[1] - 7 * math.sin(ang - 0.4),
                           tip[0] - 7 * math.cos(ang + 0.4), tip[1] - 7 * math.sin(ang + 0.4)],
                          fillColor=colour, strokeColor=colour))
            pct = "unknown" if t["pct_low"] is None else (
                f"{t['pct_low']:g}%" if t["pct_low"] == t["pct_high"] else f"{t['pct_low']:g}–{t['pct_high']:g}%")
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            d.add(Rect(mx - 17, my - 5, 34, 11, fillColor=colors.white, strokeColor=None))
            d.add(String(mx, my - 2, pct, fontName=BOLD, fontSize=7, fillColor=colour, textAnchor="middle"))
    return d


def owner_bars(tree: list[dict], supplier_id: str, width: float = 470, cap: int = 10) -> Drawing | None:
    direct = [t for t in tree if t["asset"] == supplier_id]
    if not direct:
        return None
    direct = sorted(direct, key=lambda t: -(t["pct_low"] if t["pct_low"] is not None else -1))[:cap]
    bar_h, gap, label_w = 13, 6, 190
    height = len(direct) * (bar_h + gap) + 16
    d = Drawing(width, height)
    scale = (width - label_w - 50) / 100
    for i, t in enumerate(direct):
        y = height - 16 - (i + 1) * (bar_h + gap) + gap
        d.add(String(label_w - 6, y + 3, _fit(t["owner_name"], REGULAR, 7.5, label_w - 10), fontName=REGULAR,
                     fontSize=7.5,
                     textAnchor="end"))
        d.add(Rect(label_w, y, 100 * scale, bar_h, fillColor=LIGHT, strokeColor=None))
        colour = STATUS_COLOURS.get(t["status"], GREY)
        if t["pct_low"] is None:
            d.add(Rect(label_w, y, 100 * scale, bar_h, fillColor=None, strokeColor=colour, strokeDashArray=[2, 2]))
            label = "unknown"
        else:
            d.add(Rect(label_w, y, t["pct_low"] * scale, bar_h, fillColor=colour, strokeColor=None))
            if t["pct_high"] and t["pct_high"] > t["pct_low"]:
                d.add(Rect(label_w + t["pct_low"] * scale, y, (t["pct_high"] - t["pct_low"]) * scale, bar_h,
                           fillColor=None, strokeColor=colour, strokeDashArray=[2, 2]))
            label = f"{t['pct_low']:g}%" + (f"–{t['pct_high']:g}%" if t["pct_high"] and t["pct_high"] > t["pct_low"]
                                            else "")
        d.add(String(label_w + 100 * scale + 4, y + 3, label, fontName=BOLD, fontSize=7.5, fillColor=colour))
    d.add(Line(label_w + 50 * scale, 0, label_w + 50 * scale, height - 12, strokeColor=NAVY, strokeWidth=0.8,
               strokeDashArray=[3, 2]))
    d.add(String(label_w + 50 * scale, height - 9, "50%", fontName=BOLD, fontSize=7, fillColor=NAVY,
                 textAnchor="middle"))
    return d


def legend(width: float = 470) -> Drawing:
    d = Drawing(width, 14)
    x = 0
    for key, label in (("SUPPLIER", "supplier"), ("LISTED", "on a sanctions list"), ("BLOCKED", "blocked by 50% rule"),
                       ("REVIEW", "needs review"), ("OTHER", "not sanctioned")):
        d.add(Rect(x, 3, 9, 9, fillColor=STATUS_COLOURS[key], strokeColor=None))
        d.add(String(x + 12, 4, label, fontName=REGULAR, fontSize=7.5))
        x += 14 + len(label) * 4.2 + 12
    return d


def stat_tiles(stats: list[tuple[str, str, object]], width: float = 510) -> Drawing:
    """A row of key-figure tiles: (big value, label, colour)."""
    d = Drawing(width, 46)
    gap = 6
    w = (width - gap * (len(stats) - 1)) / len(stats)
    for i, (value, label, colour) in enumerate(stats):
        x = i * (w + gap)
        d.add(Rect(x, 0, w, 44, rx=5, ry=5, fillColor=LIGHT, strokeColor=None))
        d.add(Rect(x, 0, 4, 44, fillColor=colour, strokeColor=None))
        d.add(String(x + w / 2 + 2, 20, str(value), fontName=BOLD, fontSize=15, fillColor=colour, textAnchor="middle"))
        d.add(String(x + w / 2 + 2, 7, _fit(label, REGULAR, 7, w - 10), fontName=REGULAR, fontSize=7, fillColor=GREY,
                     textAnchor="middle"))
    return d


def hbars(rows: list[tuple[str, float, object]], width: float = 230, unit: str = "", bar_h: float = 11,
          label_w: float = 92) -> Drawing | None:
    """Simple horizontal bar chart: (label, value, colour); bars scaled to the largest value."""
    if not rows:
        return None
    gap = 5
    height = len(rows) * (bar_h + gap) + 2
    d = Drawing(width, height)
    top = max(v for _, v, _ in rows) or 1
    scale = (width - label_w - 30) / top
    for i, (label, value, colour) in enumerate(rows):
        y = height - (i + 1) * (bar_h + gap)
        d.add(String(label_w - 5, y + 2.5, _fit(label, REGULAR, 7.2, label_w - 8), fontName=REGULAR, fontSize=7.2,
                     textAnchor="end"))
        d.add(Rect(label_w, y, max(1.5, value * scale), bar_h, fillColor=colour, strokeColor=None))
        d.add(String(label_w + value * scale + 4, y + 2.5, f"{value:g}{unit}", fontName=BOLD, fontSize=7.2,
                     fillColor=NAVY))
    return d


def level_profile(per_level: dict, sanctioned: dict, width: float = 230) -> Drawing | None:
    """Owners found at each ownership level, with the sanctioned part in red."""
    if not per_level:
        return None
    bar_h, gap, label_w = 14, 6, 52
    lv = sorted(per_level)
    height = len(lv) * (bar_h + gap) + 16
    d = Drawing(width, height)
    top = max(per_level.values()) or 1
    scale = (width - label_w - 70) / top
    for i, level in enumerate(lv):
        y = height - (i + 1) * (bar_h + gap)
        total, bad = per_level[level], sanctioned.get(level, 0)
        d.add(String(label_w - 5, y + 4, f"Level {level}", fontName=REGULAR, fontSize=7.5, textAnchor="end"))
        d.add(Rect(label_w, y, total * scale, bar_h, fillColor=LIGHT, strokeColor=GREY, strokeWidth=0.3))
        if bad:
            d.add(Rect(label_w, y, bad * scale, bar_h, fillColor=RED, strokeColor=None))
        d.add(String(label_w + total * scale + 4, y + 4, f"{total} ({bad} sanctioned)" if bad else str(total),
                     fontName=BOLD, fontSize=7.2, fillColor=NAVY))
    d.add(Rect(label_w, 1, 8, 6, fillColor=RED, strokeColor=None))
    d.add(String(label_w + 11, 1, "sanctioned", fontName=REGULAR, fontSize=7, fillColor=GREY))
    d.add(Rect(label_w + 62, 1, 8, 6, fillColor=LIGHT, strokeColor=GREY, strokeWidth=0.3))
    d.add(String(label_w + 73, 1, "other owners", fontName=REGULAR, fontSize=7, fillColor=GREY))
    return d
