"""Audit report for one screened deal: JSON (full record), Markdown, a descriptive PDF with
infographics, and a row in the SQLite decision log."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from app.core.config import get_settings
from app.exports import charts, kpis, writeup
from app.exports.fonts import BOLD, ITALIC, REGULAR

NAVY, GREY, LIGHT = charts.NAVY, charts.GREY, charts.LIGHT
MATERIALITY = {"High": charts.RED, "Medium": charts.AMBER, "Low": charts.GREEN}
VERDICT_MEANING = {
    "BLOCKED": "Do not pay. The supplier is sanctioned, or sanctioned owners hold 50% or more.",
    "REVIEW": "Hold the payment. A link to a sanctioned party exists but the facts are incomplete or uncertain.",
    "CLEAR": "No sanctioned owner found within three ownership levels in the data.",
}



def drafted_by(record: dict) -> str:
    """Neutral wording for readers: never names the model or vendor (the decisions log keeps the detail)."""
    source = str(record.get("generated_by", ""))
    return ("drafted by the assistant, checked against the records" if source.startswith("llm")
            else "standard wording from the rules")

def reports_dir() -> Path:
    path = get_settings().storage_dir / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_json(record: dict) -> Path:
    path = reports_dir() / f"{record['deal_id']}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def _names(record: dict) -> dict:
    s = record["screening"]
    names = {i: e["name"] for i, e in s.get("entities", {}).items()}
    for t in record.get("owner_tree", []):
        names.setdefault(t["owner"], t["owner_name"])
    return names


# ── Markdown ─────────────────────────────────────────────────────────────────

def to_markdown(record: dict) -> str:
    s, v, d = record["screening"], record["screening"]["verdict"], record["decision"]
    n = record.get("narrative") or {}
    names = _names(record)
    lines = [f"# TradeGuard screening report — {record['deal_id']}", "",
             f"**Supplier:** {s['deal']['supplier_name']} · **Matched:** "
             f"{(s['matched'] or {}).get('name', 'no record')} · **Data snapshot:** {v['data_snapshot']}", "",
             f"## Verdict: {v['verdict']} (risk score {v['risk_score']}) → final: {record['final_verdict']}", "",
             VERDICT_MEANING[v["verdict"]], ""]
    if n.get("executive_summary"):
        lines += ["## Executive summary", "", n["executive_summary"], ""]
    lines += ["## Rule results", ""] + [f"- {r['text']}" for r in v["reasons"]]
    if n.get("ownership_explanation"):
        lines += ["", "## Ownership explained", "", n["ownership_explanation"]]
    if v["chain"]:
        lines += ["", "## Counted ownership chain", "", "| Owner | Status | Owns | % |", "|---|---|---|---|"]
        lines += [f"| {names.get(c['owner_id'], c['owner_id'])} | {c['owner_status']} | "
                  f"{names.get(c['asset_id'], c['asset_id'])} | "
                  f"{c['pct_low'] if c['pct_low'] is not None else 'unknown'} |" for c in v["chain"]]
    for title, key in (("Risk drivers", "risk_drivers"), ("Mitigating points", "mitigating_points"),
                       ("Recommended actions", "recommended_actions"), ("Data limitations", "data_limitations")):
        if n.get(key):
            lines += ["", f"## {title}", ""] + [f"- {x}" for x in n[key]]
    lines += ["", f"## Findings ({drafted_by(record)})", ""]
    for f in record["findings"]:
        lines += [f"**{f['id']} · {f['title']}** — {f['type']}, {f['materiality']}", "", f["explanation"], "",
                  f"Evidence: {', '.join(f['evidence_ids'])}", ""]
    if record["withheld"]:
        lines += ["## Withheld (failed checks)", ""] + [
            f"- {w['finding'].get('title', '')}: {'; '.join(w['issues'])}" for w in record["withheld"]] + [""]
    if record["open_questions"]:
        lines += ["## Questions for the supplier", ""] + [f"- {q}" for q in record["open_questions"]] + [""]
    lines += ["## Officer decision", "",
              f"{d['action'].upper()} by {d['officer']} → final verdict **{record['final_verdict']}**"
              + (f" · reason: {d['reason']}" if d.get("reason") else ""), "",
              "_Rules decide the verdict; the text explains it. Not legal advice._"]
    return "\n".join(lines)


def write_markdown(record: dict) -> Path:
    path = reports_dir() / f"{record['deal_id']}.md"
    path.write_text(to_markdown(record), encoding="utf-8")
    return path


# ── PDF ──────────────────────────────────────────────────────────────────────

INK, LINE = colors.HexColor("#14181f"), colors.HexColor("#cfd8dc")
RATING = {"red": charts.RED, "amber": charts.AMBER, "green": charts.GREEN, "neutral": GREY}
RATING_WORD = {"red": "Concern", "amber": "Watch", "green": "OK", "neutral": "Info"}
DEAL_FIELDS = {"D-01": "buyer", "D-02": "supplier name", "D-03": "supplier country", "D-04": "supplier identifier",
               "D-05": "product", "D-06": "HS code", "D-07": "amount", "D-08": "payment type"}
ID_PATTERN = re.compile(r"\b(?:NK-[A-Za-z0-9]{6,}|Q\d{4,}|[a-z0-9]+(?:-[a-z0-9]+)*-[0-9a-f]{16,})\b")


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName=REGULAR, fontSize=9.4, leading=13.4, alignment=TA_JUSTIFY, textColor=INK)
    return {
        "body": ParagraphStyle("body", parent=base, spaceAfter=5),
        "lead": ParagraphStyle("lead", parent=base, fontSize=10.2, leading=14.6, spaceAfter=6),
        "small": ParagraphStyle("small", parent=base, fontSize=7.8, leading=10, textColor=GREY, alignment=TA_LEFT),
        "eyebrow": ParagraphStyle("eyebrow", parent=base, fontName=BOLD, fontSize=8, leading=10, textColor=GREY,
                                  alignment=TA_LEFT),
        "h0": ParagraphStyle("h0", parent=base, fontName=BOLD, fontSize=22, leading=26, textColor=NAVY,
                             alignment=TA_LEFT),
        "h1": ParagraphStyle("h1", parent=base, fontName=BOLD, fontSize=15, leading=19, textColor=colors.white,
                             alignment=TA_LEFT),
        "h2": ParagraphStyle("h2", parent=base, fontName=BOLD, fontSize=13, leading=17, textColor=NAVY,
                             spaceBefore=12, spaceAfter=6, alignment=TA_LEFT),
        "h3": ParagraphStyle("h3", parent=base, fontName=BOLD, fontSize=9.8, leading=12.5, textColor=NAVY,
                             spaceBefore=4, spaceAfter=3, alignment=TA_LEFT),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=12, bulletIndent=2, spaceAfter=3),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8, leading=10.2, alignment=TA_LEFT),
        "cellb": ParagraphStyle("cellb", parent=base, fontName=BOLD, fontSize=8, leading=10.2, alignment=TA_LEFT),
        "white": ParagraphStyle("white", parent=base, fontName=BOLD, fontSize=10.5, leading=13.5,
                                textColor=colors.white, alignment=TA_LEFT),
        "chip": ParagraphStyle("chip", parent=base, fontName=BOLD, fontSize=7.8, leading=10, textColor=colors.white,
                               alignment=1),
        "italic": ParagraphStyle("italic", parent=base, fontName=ITALIC, fontSize=8, leading=10.5, textColor=GREY),
    }


def _p(text, style) -> Paragraph:
    return Paragraph(escape(str(text if text is not None else "")), style)


def _paras(text: str, st) -> list:
    """Split a drafted field into paragraphs (blank line = new paragraph)."""
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text or "") if c.strip()]
    return [Paragraph(escape(" ".join(c.split())), st) for c in chunks]


def _bullets(items: list[str], st) -> list:
    return [Paragraph(escape(x), st["bullet"], bulletText="•") for x in items if x]


def _numbered(items: list[str], st) -> list:
    return [Paragraph(escape(x), st["bullet"], bulletText=f"{i}.") for i, x in enumerate(items, 1) if x]


def _table(rows: list[list], widths: list[float], header: bool = True, extra: list | None = None) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), LIGHT), ("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY)]
    table.setStyle(TableStyle(style + (extra or [])))
    return table


def _section(number: int, title: str, st) -> list:
    return [CondPageBreak(30 * mm), _p(f"{number}. {title}", st["h2"])]


class _NumberedCanvas(Canvas):
    """Canvas that knows the total page count, for "Page X of Y"."""

    def __init__(self, *args, record: dict | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._record = record or {}
        self._pages: list[dict] = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            _page(self, self._pageNumber, total, self._record)
            super().showPage()
        super().save()


def _page(canvas, number: int, total: int, record: dict) -> None:
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(NAVY)
    canvas.rect(0, h - 9 * mm, w, 9 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont(BOLD, 9)
    canvas.drawString(15 * mm, h - 6 * mm, "TradeGuard · Supplier ownership screening report")
    canvas.setFont(REGULAR, 8)
    canvas.drawRightString(w - 15 * mm, h - 6 * mm, f"Report {record['deal_id']} · Confidential")
    canvas.setStrokeColor(LINE)
    canvas.line(15 * mm, 12 * mm, w - 15 * mm, 12 * mm)
    canvas.setFillColor(GREY)
    canvas.setFont(REGULAR, 7.5)
    canvas.drawString(15 * mm, 8 * mm, f"Data snapshot {record['screening']['verdict']['data_snapshot']} · "
                                       "Sources: OpenSanctions (non-commercial licence) · Not legal advice")
    canvas.drawRightString(w - 15 * mm, 8 * mm, f"Page {number} of {total}")
    canvas.restoreState()


FIELD_WORDS = {"blocked_share_low": "the confirmed blocked share", "blocked_share_high": "the possible blocked share",
               "all_live_owners_up_to_3_levels": "the live-owner list", "ownership_chain": "the counted ownership "
               "links", "ownership_records": "the counted ownership records", "unknown_share_links": "links with "
               "unknown share", "risk_score": "risk score", "matched_record": "matched record"}


def _hide_ids(text: str, names: dict) -> str:
    """People read this report: swap record IDs for names and data field names for plain words."""
    for field, words in FIELD_WORDS.items():
        text = text.replace(field, words)
    for key, name in names.items():
        if key and key in text:
            # "record ID NK-…" / "(ID: NK-…)" read badly once the ID becomes a name: drop the phrase first.
            text = re.sub(rf",?\s*\(?\b(?:record\s+)?ID:?\s*{re.escape(key)}\)?", "", text)
            text = re.sub(rf"\brecord\s+{re.escape(key)}", f"record of {name}", text)
            text = text.replace(key, name)
    return ID_PATTERN.sub("the matched record", text)


def _evidence(ids: list[str], record: dict, names: dict) -> str:
    listings = {l["listing_id"]: l for l in record["screening"].get("listings", [])}
    out = []
    for i in ids:
        if i in names:
            label = names[i]
        elif i in listings:
            l = listings[i]
            label = f"{l['authority']} listing" + (f" ({l['program']})" if l.get("program") else "")
        elif i in DEAL_FIELDS:
            label = f"deal {DEAL_FIELDS[i]}"
        elif i.startswith("CASE-"):
            label = "approved past-case lesson"
        else:
            label = "ownership record"
        if label not in out:
            out.append(label)
    return "; ".join(out[:6])


def _narrative(record: dict, k: dict, names: dict) -> dict:
    """Drafted text where present, fixed wording otherwise; IDs replaced by names everywhere."""
    n = dict(record.get("narrative") or {})
    fill = {"supplier_profile": writeup.supplier_profile, "verdict_rationale": writeup.verdict_rationale,
            "ownership_explanation": writeup.ownership_fallback, "sanctions_exposure": writeup.sanctions_exposure,
            "risk_assessment": writeup.risk_assessment, "conclusion": writeup.conclusion}
    for key, make in fill.items():
        if not (n.get(key) or "").strip():
            n[key] = make(record, k)
    if not (n.get("executive_summary") or "").strip():
        n["executive_summary"] = record.get("summary") or writeup.verdict_rationale(record, k)
    for key, value in n.items():
        if isinstance(value, str):
            n[key] = _hide_ids(value, names)
        elif isinstance(value, list):
            n[key] = [_hide_ids(str(x), names) for x in value]
    return n


def _cover(record: dict, k: dict, n: dict, st) -> list:
    s, v, d = record["screening"], record["screening"]["verdict"], record["decision"]
    deal, matched = s["deal"], s.get("matched") or {}
    full = 180 * mm
    prepared = (record.get("decided_at") or datetime.now(UTC).isoformat())[:10]
    story = [_p("SUPPLIER SCREENING REPORT", st["eyebrow"]), Spacer(1, 1.5 * mm),
             _p(matched.get("name") or deal.get("supplier_name"), st["h0"]),
             _p(f"Prepared {prepared} · Report {record['deal_id']} · Data snapshot {v['data_snapshot']}", st["small"]),
             Spacer(1, 4 * mm)]
    colour = charts.VERDICT_COLOURS[v["verdict"]]
    final = record.get("final_verdict") or v["verdict"]
    decision = ("approved by the officer" if d.get("action") != "override"
                else f"changed by the officer to {final}")
    band = Table([[Paragraph(f"{escape(v['verdict'])}", st["h1"]),
                   Paragraph(f"{escape(VERDICT_MEANING[v['verdict']])}<br/><font size=8>Final decision: "
                             f"{escape(final)} ({escape(decision)})</font>", st["white"])]],
                 colWidths=[38 * mm, 142 * mm])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colour), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                              ("LEFTPADDING", (0, 0), (-1, -1), 10), ("LINEAFTER", (0, 0), (0, 0), 0.8,
                                                                       colors.white)]))
    story += [band, Spacer(1, 4 * mm)]
    facts = [["Supplier (as entered)", deal.get("supplier_name", "")],
             ["Matched record", matched.get("name", "no record")],
             ["Match confidence", f"{matched['confidence']:.0%} (on {matched.get('matched_on') or 'name'})"
              if matched else "—"],
             ["Countries", writeup.country_names(k["countries"]) if k["countries"]
              else (deal.get("supplier_country") or "—").upper()],
             ["Buyer", deal.get("buyer") or "not given"],
             ["Goods / HS code", f"{deal.get('product') or 'not given'} / {deal.get('hs_code') or '—'}"],
             ["Amount", f"{deal['amount']:,.0f} {deal.get('currency', '')}" if deal.get("amount") else "not given"],
             ["Screening time", f"{k['seconds']:g} seconds"]]
    facts_table = Table([[_p(a, st["cellb"]), _p(b, st["cell"])] for a, b in facts], colWidths=[34 * mm, 76 * mm])
    facts_table.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]))
    story += [Table([[facts_table, charts.risk_gauge(v["risk_score"], v["verdict"])]], colWidths=[112 * mm, 68 * mm],
                    style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")]), Spacer(1, 4 * mm)]
    red = charts.RED
    story += [_p("Key figures", st["h3"]), charts.stat_tiles([
        (k["risk_score"], "risk score (0–100)", colour),
        *([("listed", "supplier on a sanctions list", red), (k["listed_owners"], "listed owners", NAVY)]
          if k["supplier_listed"] else
          [(f"{k['blocked_low']:g}%", "blocked share, confirmed", red if k["blocked_low"] >= 50 else NAVY),
           (f"{k['blocked_high']:g}%", "blocked share, possible", charts.AMBER if k["blocked_high"] >= 50
            else NAVY)]),
        (k["owners"], "owners checked (3 levels)", NAVY),
    ], width=full), Spacer(1, 1.5 * mm), charts.stat_tiles([
        (k["listed_owners"] + k["blocked_owners"], "sanctioned owners", red if k["listed_owners"] + k["blocked_owners"]
         else charts.GREEN),
        (k["listings"], "sanctions listings", red if k["listings"] else charts.GREEN),
        (len(k["regimes"]), "sanctions regimes", NAVY),
        (k["unknown_links"], "links with unknown share", charts.AMBER if k["unknown_links"] else NAVY),
    ], width=full), Spacer(1, 2 * mm)]
    reason = v["reasons"][0]["text"] if v["reasons"] else "No rule was triggered."
    actions = (n.get("recommended_actions") or [writeup.VERDICT_ACTION[v["verdict"]]])[:3]
    glance = [[_p("Main reason", st["cellb"]), _p(_hide_ids(reason, _names(record)), st["cell"])],
              [_p("Required action", st["cellb"]), _p(writeup.VERDICT_ACTION[v["verdict"]], st["cell"])],
              [_p("Next steps", st["cellb"]), _numbered(actions, st)]]
    box = Table(glance, colWidths=[34 * mm, 146 * mm])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("LINEBEFORE", (0, 0), (0, -1), 3, colour),
                             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 7)]))
    story += [_p("At a glance", st["h3"]), box, Spacer(1, 1 * mm)]
    story += [_p("Executive summary", st["h2"])] + _paras(n["executive_summary"], st["lead"])
    return story


def _rule_checks(k: dict) -> list[tuple[str, bool, str]]:
    conf = k["match_confidence"]
    return [
        ("The supplier itself is on a sanctions list", k["supplier_listed"], "Blocked"),
        ("Blocked owners hold 50% or more (confirmed)", k["blocked_low"] >= 50, "Blocked"),
        ("Blocked share could reach 50% if unknown shares are high", k["blocked_low"] < 50 <= k["blocked_high"],
         "Review"),
        ("Ownership records conflict (owners add up to over 100%)", k["conflict"], "Review"),
        ("A sanctioned owner holds a minority stake", "minority_sanctioned_owner" in k["reason_codes"], "Review"),
        ("Name match is weak (below 85%)", conf is not None and conf < 0.85, "Review"),
        ("Goods are on the high-risk list", bool(k["trade_alerts"]), "Review"),
    ]


def write_pdf(record: dict) -> Path:
    path = reports_dir() / f"{record['deal_id']}.pdf"
    st = _styles()
    s, v, d = record["screening"], record["screening"]["verdict"], record["decision"]
    matched = s.get("matched") or {}
    sid = matched.get("id", "")
    names = _names(record)
    k = kpis.compute(record)
    n = _narrative(record, k, names)
    tree = record.get("owner_tree", [])
    full = 180 * mm

    # Page 1 — cover, verdict, key figures, executive summary
    story = _cover(record, k, n, st) + [PageBreak()]

    # 1. KPI scorecard
    rows = [[_p(h, st["cellb"]) for h in ("Indicator", "Value", "Benchmark", "Rating", "What it means")]]
    extra = []
    for i, (name, value, bench, rating, meaning) in enumerate(kpis.scorecard(k), start=1):
        rows.append([_p(name, st["cellb"]), _p(value, st["cellb"]), _p(bench, st["cell"]),
                     _p(RATING_WORD[rating], st["chip"]), _p(meaning, st["cell"])])
        extra.append(("BACKGROUND", (3, i), (3, i), RATING[rating]))
    story += _section(1, "Key risk indicators", st) + [
        _p("Each indicator is counted by the rules from the records, not written by the assistant. Ratings: "
           "Concern (red) needs action, Watch (amber) needs a closer look, OK (green) meets the benchmark.",
           st["body"]),
        _table(rows, [46 * mm, 22 * mm, 36 * mm, 16 * mm, 60 * mm], extra=extra + [("VALIGN", (3, 1), (3, -1),
                                                                                     "MIDDLE")])]

    # 2. Supplier identity
    story += _section(2, "Supplier identity", st) + _paras(n["supplier_profile"], st["body"])
    cands = s.get("candidates", [])[:5]
    if len(cands) > 1:
        rows = [[_p(h, st["cellb"]) for h in ("Candidate record", "Countries", "Confidence", "Sanctioned", "")]]
        for c in cands:
            rows.append([_p(c["name"], st["cell"]), _p(writeup.country_names(c.get("countries", [])[:3]), st["cell"]),
                         _p(f"{c.get('confidence', 0):.0%}", st["cell"]),
                         _p("yes" if c.get("is_sanctioned") else "no", st["cell"]),
                         _p("selected" if c["id"] == sid else "", st["cellb"])])
        story += [_p("Name-match candidates", st["h3"]), _table(rows, [72 * mm, 48 * mm, 22 * mm, 20 * mm, 18 * mm])]

    # 3. Verdict and the rules applied
    story += _section(3, "How the verdict was reached", st) + _paras(n["verdict_rationale"], st["body"])
    story += [_p("Rule results", st["h3"])] + _bullets([_hide_ids(r["text"], names) for r in v["reasons"]], st)
    rows = [[_p(h, st["cellb"]) for h in ("Rule checked", "Result", "Leads to")]]
    extra = []
    for i, (label, hit, leads) in enumerate(_rule_checks(k), start=1):
        skipped = k["supplier_listed"] and "50%" in label
        rows.append([_p(label, st["cell"]),
                     _p("Not needed" if skipped else "Triggered" if hit else "Not triggered", st["chip"]),
                     _p(leads, st["cell"])])
        extra.append(("BACKGROUND", (1, i), (1, i), charts.RED if hit and leads == "Blocked"
                      else charts.AMBER if hit else colors.HexColor("#90a4ae")))
    story += [Spacer(1, 2 * mm), _table(rows, [118 * mm, 30 * mm, 32 * mm], extra=extra)]
    if k["supplier_listed"]:
        story += [Spacer(1, 2 * mm), _p("The 50% ownership calculation is not needed here: a supplier that is itself "
                                        "listed is blocked whatever its owners hold. Its owners are still shown "
                                        "below for context.", st["small"])]
    else:
        story += [Spacer(1, 3 * mm), KeepTogether([
                  _p("Blocked ownership share against the US 50% threshold", st["h3"]),
                  charts.share_bar(v["blocked_share_low"], v["blocked_share_high"]),
                  _p("Shares of blocked owners are added, never multiplied. Unknown shares are never treated as "
                     "zero.", st["small"])])]

    # 4. Ownership
    story += _section(4, "Ownership structure", st) + _paras(n["ownership_explanation"], st["body"])
    profile = charts.level_profile(k["per_level"], k["sanctioned_per_level"])
    if profile:
        stats = [["Owners checked", str(k["owners"])], ["Direct owners", str(k["direct_owners"])],
                 ["Levels found (max 3)", str(k["depth"])], ["Listed owners", str(k["listed_owners"])],
                 ["Blocked via their owners", str(k["blocked_owners"])],
                 ["Direct shares disclosed", "—" if k["direct_disclosed"] is None else f"{k['direct_disclosed']:g}%"],
                 ["Links counted by the 50% rule", str(k["counted_links"])]]
        stats_t = Table([[_p(a, st["cell"]), _p(b, st["cellb"])] for a, b in stats], colWidths=[52 * mm, 22 * mm])
        stats_t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE)]))
        story += [KeepTogether([_p("Owners by level", st["h3"]),
                                Table([[profile, stats_t]], colWidths=[100 * mm, 80 * mm],
                                      style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")])])]
    diagram = charts.ownership_diagram(tree, sid, matched.get("name", s["deal"].get("supplier_name")))
    if diagram:
        story += [KeepTogether([_p("Ownership map (live links, up to 3 levels; arrows point to the company owned)",
                                   st["h3"]), charts.legend(), diagram])]
        bars = charts.owner_bars(tree, sid)
        if bars:
            story += [Spacer(1, 2 * mm), KeepTogether([_p("Direct owners of the supplier", st["h3"]), bars])]
    if v["chain"]:
        rows = [[_p(h, st["cellb"]) for h in ("Owner", "Status", "Owns", "Share")]] + [
            [_p(names.get(c["owner_id"], "listed owner"), st["cell"]), _p(c["owner_status"].title(), st["cell"]),
             _p(names.get(c["asset_id"], "owned company"), st["cell"]),
             _p("unknown" if c["pct_low"] is None else f"{c['pct_low']:g}%", st["cell"])] for c in v["chain"][:25]]
        story += [Spacer(1, 2 * mm), _p("Links counted by the 50% rule", st["h3"]),
                  _table(rows, [70 * mm, 22 * mm, 70 * mm, 18 * mm])]

    # 5. Sanctions exposure
    story += _section(5, "Sanctions exposure", st) + _paras(n["sanctions_exposure"], st["body"])
    listings = kpis.unique_listings(record)
    if listings:
        auth = charts.hbars([(writeup.REGIMES.get(r, r), c, charts.RED) for r, c in list(k["regimes"].items())[:8]],
                            width=95 * mm)
        party = charts.hbars([("Supplier", k["supplier_listings"], charts.RED),
                              ("Its owners", k["listings"] - k["supplier_listings"], charts.AMBER)], width=80 * mm,
                             label_w=60)
        story += [KeepTogether([Table([[_p("Listings by sanctions regime", st["h3"]), _p("Who is listed", st["h3"])],
                                       [auth, party]], colWidths=[100 * mm, 80 * mm],
                                      style=[("VALIGN", (0, 0), (-1, -1), "TOP")])])]
        rows = [[_p(h, st["cellb"]) for h in ("Listed party", "Authority", "Programme", "Listed", "Source")]] + [
            [_p(names.get(l["entity_id"], "listed party"), st["cell"]), _p(l["authority"], st["cell"]),
             _p(l.get("program") or l.get("kind"), st["cell"]), _p(l.get("listing_date") or "—", st["cell"]),
             Paragraph(f'<link href="{escape(l["source_url"])}" color="blue">open</link>' if l.get("source_url")
                       else "—", st["cell"])] for l in listings[:15]]
        story += [Spacer(1, 2 * mm), _table(rows, [52 * mm, 42 * mm, 48 * mm, 22 * mm, 16 * mm])]

    # 6. Findings
    story += _section(6, "Findings", st) + [
        _p(f"{k['findings']} finding(s) passed the automatic checks ({drafted_by(record)}): {k['risk_flags']} risk "
           f"flag(s) and {k['mitigating']} mitigating point(s).", st["body"])]
    mat = charts.hbars([(m, k["materiality"].get(m, 0), MATERIALITY[m]) for m in ("High", "Medium", "Low")],
                       width=90 * mm, label_w=45)
    if mat:
        story += [_p("Findings by materiality", st["h3"]), mat, Spacer(1, 2 * mm)]
    for f in record["findings"]:
        chip = Table([[_p(f["materiality"], st["chip"])]], colWidths=[18 * mm],
                     style=[("BACKGROUND", (0, 0), (-1, -1), MATERIALITY.get(f["materiality"], GREY)),
                            ("ALIGN", (0, 0), (-1, -1), "CENTER")])
        kind = "risk flag" if f["type"] == "risk_flag" else "mitigating point"
        body = [Paragraph(f"<b>{escape(f['id'])} · {escape(_hide_ids(f['title'], names))}</b> "
                          f"<font color='#78909c'>({kind})</font>", st["cell"]),
                _p(_hide_ids(f["explanation"], names), st["body"]),
                _p("Based on: " + _evidence(f["evidence_ids"], record, names), st["small"])]
        story += [KeepTogether(Table([[chip, body]], colWidths=[21 * mm, 159 * mm],
                                     style=[("VALIGN", (0, 0), (-1, -1), "TOP"),
                                            ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE),
                                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))]
    if record.get("withheld"):
        story += [_p("Withheld by the automatic checks (not used)", st["h3"])] + _bullets(
            [f"{_hide_ids(w['finding'].get('title', ''), names)} — failed the checks" for w in record["withheld"]],
            st)

    # 7. Risk assessment
    story += _section(7, "Risk assessment", st) + _paras(n["risk_assessment"], st["body"])
    if n.get("risk_drivers"):
        story += [_p("Risk drivers", st["h3"])] + _bullets(n["risk_drivers"], st)
    story += [_p("Mitigating points", st["h3"])] + (_bullets(n["mitigating_points"], st) if n.get("mitigating_points")
                                                    else [_p("None found in the records.", st["body"])])

    # 8. Actions + questions
    section = 8
    story += _section(section, "Recommended actions", st) + _numbered(n.get("recommended_actions") or [], st)
    if record.get("open_questions"):
        story += [_p("Questions to send to the supplier", st["h3"])] + _numbered(record["open_questions"], st)
    section += 1

    # Lessons and unconfirmed leads
    if record.get("patterns_used"):
        story += _section(section, "Lessons from past cases", st) + [
            _p("Officer-approved lessons from earlier cases with the same warning signs (past cases are synthetic "
               "examples).", st["body"])] + _bullets(
            [f"{p['title']}: {p['lesson']}" for p in record["patterns_used"]], st)
        section += 1
    if record.get("suggested_links"):
        story += _section(section, "Unconfirmed leads from text", st) + [
            _p("Possible links read from text by the assistant. They are not reviewed and are never used in the "
               "verdict.", st["body"])] + _bullets(
            [f"{names.get(x['source'], 'an entity')} — {x['relation']} → {names.get(x['target'], 'an entity')}: "
             f"“{x['quote']}”" for x in record["suggested_links"][:8]], st)
        section += 1

    # Limitations + conclusion
    story += _section(section, "Data limitations", st) + _bullets(n.get("data_limitations") or [], st)
    section += 1
    story += _section(section, "Conclusion", st) + _paras(n["conclusion"], st["lead"])
    section += 1

    # Method, glossary, decision and audit (always on its own page)
    story += [PageBreak(), _p(f"{section}. How this screening works", st["h2"])]
    for title, text in writeup.METHOD:
        story += [_p(title, st["h3"]), _p(text, st["body"])]
    section += 1
    story += [_p("Glossary", st["h3"]), _table([[_p(a, st["cellb"]), _p(b, st["cell"])] for a, b in writeup.GLOSSARY],
                                                [35 * mm, 145 * mm], header=False)]
    final = record.get("final_verdict") or v["verdict"]
    audit = [["Rule verdict", f"{v['verdict']} (risk score {v['risk_score']})"],
             ["Officer decision", f"{d['action'].title()} → final decision {final}"
              + (f" · reason: {d['reason']}" if d.get("reason") else "")],
             ["Decided at", record.get("decided_at", "")], ["Data snapshot", v["data_snapshot"]],
             ["Written text", drafted_by(record)],
             ["Quality review", f"{len(record.get('critic_notes', []))} point(s) raised by the reviewer step and "
                                f"addressed before approval; {k['withheld']} finding(s) withheld by the checks"],
             ["Ended links ignored", str(v["ended_links_ignored"])],
             ["Links with unknown share", str(v["unknown_share_links"])],
             ["Screening steps (s)", ", ".join(f"{a} {b}" for a, b in record.get("timings", {}).items()) or "—"]]
    sign = Table([[_p("Compliance officer", st["cell"]), _p("Signature", st["cell"]), _p("Date", st["cell"])],
                  ["", "", ""]], colWidths=[60 * mm, 70 * mm, 50 * mm], rowHeights=[None, 14 * mm])
    sign.setStyle(TableStyle([("LINEBELOW", (0, 1), (-1, 1), 0.6, INK), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [CondPageBreak(80 * mm), _p(f"{section}. Decision and audit trail", st["h2"]),
              _table([[_p(a, st["cellb"]), _p(b, st["cell"])] for a, b in audit], [45 * mm, 135 * mm], False),
              Spacer(1, 6 * mm), KeepTogether([
                  _p("Sign-off", st["h3"]), sign, Spacer(1, 4 * mm),
                  _p("Rules decide the verdict; the written text only explains it, and every name and percentage in "
                     "it is checked against the records. This report supports, and does not replace, the officer's "
                     "judgement. Not legal advice.", st["italic"])])]

    # Appendix — references for audit
    refs = [[_p(h, st["cellb"]) for h in ("Item", "Reference", "Source")]]
    if matched:
        refs.append([_p(f"Matched record: {matched['name']}", st["cell"]), _p(sid, st["small"]),
                     _p(s.get("entities", {}).get(sid, {}).get("source_url") or "—", st["small"])])
    for l in listings[:15]:
        refs.append([_p(f"{names.get(l['entity_id'], 'listed party')} — {l['authority']}", st["cell"]),
                     _p(l["listing_id"], st["small"]), _p(l.get("source_url") or "—", st["small"])])
    story += [CondPageBreak(50 * mm), _p("Appendix — source references", st["h2"]),
              _p("Record references for auditors who need to trace a fact back to its source.", st["small"]),
              Spacer(1, 1.5 * mm), _table(refs, [70 * mm, 50 * mm, 60 * mm])]

    doc = SimpleDocTemplate(str(path), pagesize=A4, title=f"TradeGuard screening report {record['deal_id']}",
                            author="TradeGuard", leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=17 * mm)
    doc.build(story, canvasmaker=lambda *a, **kw: _NumberedCanvas(*a, record=record, **kw))
    return path


# ── Log + save ───────────────────────────────────────────────────────────────

def log_decision(record: dict) -> None:
    path = get_settings().storage_dir / "decisions.db"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS decisions (
            deal_id TEXT PRIMARY KEY, supplier TEXT, matched_id TEXT, verdict TEXT, risk_score INTEGER,
            action TEXT, final_verdict TEXT, reason TEXT, officer TEXT, decided_at TEXT, data_snapshot TEXT,
            generated_by TEXT, report_json TEXT, report_pdf TEXT)""")
        s, v, d = record["screening"], record["screening"]["verdict"], record["decision"]
        db.execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            record["deal_id"], s["deal"]["supplier_name"], (s["matched"] or {}).get("id", ""), v["verdict"],
            v["risk_score"], d["action"], record["final_verdict"], d.get("reason", ""), d["officer"],
            record["decided_at"], v["data_snapshot"], record["generated_by"], record["paths"]["json"],
            record["paths"]["pdf"]))


def save_all(record: dict) -> dict:
    record["decided_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    record["paths"] = {"json": str(reports_dir() / f"{record['deal_id']}.json"),
                       "md": str(write_markdown(record)), "pdf": str(write_pdf(record))}
    write_json(record)
    log_decision(record)
    return record["paths"]


def rebuild(deal_id: str) -> dict:
    """Re-render Markdown + PDF from a saved JSON record (e.g. after a layout change)."""
    record = json.loads((reports_dir() / f"{deal_id}.json").read_text(encoding="utf-8"))
    return {"md": str(write_markdown(record)), "pdf": str(write_pdf(record))}
