from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..audit.money import format_inr as inr
from ..schemas import AuditResult

FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
INK, ACCENT, RULE = colors.HexColor("#1b1b18"), colors.HexColor("#1f5a3d"), colors.HexColor("#cfcabd")
SEV = {"high": colors.HexColor("#a1291a"), "medium": colors.HexColor("#a56a00"), "low": colors.HexColor("#5b5b52")}


def _fonts() -> None:
    if "BG" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("BG", str(FONTS / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("BG-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFont(TTFont("BG-Mono", str(FONTS / "DejaVuSansMono.ttf")))


def report_pdf(result: AuditResult, *, vendor: str | None, invoice_no: str | None, invoice_date: str | None) -> bytes:
    _fonts()
    base = ParagraphStyle("b", fontName="BG", fontSize=9, leading=13, textColor=INK)
    small = ParagraphStyle("s", parent=base, fontSize=8, leading=11, textColor=colors.HexColor("#5b5b52"))
    h1 = ParagraphStyle("h1", parent=base, fontName="BG-Bold", fontSize=18, leading=22)
    hero = ParagraphStyle("hero", parent=base, fontName="BG-Mono", fontSize=30, leading=36, textColor=ACCENT)
    p = lambda t, st=base: Paragraph(escape(t), st)  # noqa: E731

    n = len(result.findings)
    story = [p("BillGuard audit", small), p(f"Found {n} problem{'s' if n != 1 else ''}", h1), Spacer(1, 4),
             p("You were overbilled", base), p(inr(result.total_overcharge), hero), Spacer(1, 4)]
    meta = " · ".join(x for x in [vendor, f"Invoice {invoice_no}" if invoice_no else None, invoice_date,
                                  f"Audited {date.today().strftime('%d/%m/%Y')}"] if x)
    story += [p(meta, small), Spacer(1, 10)]

    if result.findings:
        rows = [["Line", "Problem", "Severity", "Should be", "Billed", "Over"]]
        for f in result.findings:
            rows.append([str(f.line_id or "–"), f.type.value.replace("_", " "), f.severity.value,
                         inr(f.expected), inr(f.billed), inr(f.overcharge)])
        t = Table(rows, colWidths=[12 * mm, 46 * mm, 20 * mm, 32 * mm, 32 * mm, 32 * mm], repeatRows=1)
        style = [("FONT", (0, 0), (-1, 0), "BG-Bold", 8), ("FONT", (0, 1), (-1, -1), "BG", 8),
                 ("FONT", (3, 1), (-1, -1), "BG-Mono", 8), ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                 ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK), ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE),
                 ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4)]
        for i, f in enumerate(result.findings, 1):
            style.append(("TEXTCOLOR", (2, i), (2, i), SEV[f.severity.value]))
        t.setStyle(TableStyle(style))
        story += [t, Spacer(1, 12)]
        for i, f in enumerate(result.findings, 1):
            story.append(p(f"{i}. {f.explanation}", base))
            story.append(Spacer(1, 3))
            if f.contract_source or f.invoice_source:
                bits = []
                if f.contract_source:
                    bits.append(f"Contract: “{f.contract_source.text}”")
                if f.invoice_source:
                    bits.append(f"Invoice: “{f.invoice_source.text.strip()}”")
                story.append(p("   ".join(bits), small))
            story.append(Spacer(1, 6))
    else:
        story.append(p("No discrepancies were found between this invoice and the contract terms entered.", base))

    story += [Spacer(1, 6), p(f"Findings {inr(result.findings_total)}  +  GST on overbilled amounts "
                              f"{inr(result.gst_on_overcharges)}  =  {inr(result.total_overcharge)}", base)]
    if result.notes:
        story += [Spacer(1, 10), p("Notes (not counted as overcharges)", ParagraphStyle("nh", parent=base, fontName="BG-Bold"))]
        story += [p(f"• {x}", small) for x in result.notes]
    story += [Spacer(1, 14), p("Every figure is calculated from the contract terms and invoice lines shown in the app. "
                               "Check the extracted terms against the originals before you send a dispute.", small)]

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title="BillGuard audit", author="BillGuard").build(story)
    return buf.getvalue()
