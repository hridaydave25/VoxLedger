"""Render confirmed demonstration snapshots. No provider calls or recalculation."""
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import UUID
from xml.sax.saxutils import escape

import reportlab
from fastapi import APIRouter, HTTPException, Request, Response
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether

from app.schemas.models import DraftState, InvoiceDraft

router = APIRouter(prefix="/api/v1/invoices", tags=["Invoice PDFs"])
FONT = "VoxLedgerVera"
pdfmetrics.registerFont(TTFont(FONT, str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")))
BODY = ParagraphStyle("body", fontName=FONT, fontSize=8, leading=12, spaceAfter=5)
TITLE = ParagraphStyle("title", parent=BODY, fontSize=22, leading=28, textColor=colors.HexColor("#123b54"))
RIGHT = ParagraphStyle("right", parent=BODY, alignment=TA_RIGHT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7, leading=10)


def words(number: int) -> str:
    ones = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen "
            "Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen").split()
    tens = "Zero Ten Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()
    if number < 20:
        return ones[number]
    if number < 100:
        return tens[number // 10] + (" " + words(number % 10) if number % 10 else "")
    for scale, label in ((10000000, "Crore"), (100000, "Lakh"), (1000, "Thousand"), (100, "Hundred")):
        if number >= scale:
            return words(number // scale) + " " + label + (" " + words(number % scale) if number % scale else "")
    raise ValueError("Invalid amount")


def amount_words(amount: Decimal) -> str:
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    return "Rupees " + words(rupees) + (" and " + words(paise) + " Paise" if paise else "") + " Only"


def paragraph(value, style=BODY):
    text = str(value) if value is not None else "Not provided"
    # Do not silently print missing-glyph boxes or corrupt native-script names.
    supported = pdfmetrics.getFont(FONT).face.charToGlyph
    if any(ord(ch) not in supported and ch not in "\n\r\t" for ch in text):
        raise ValueError("PDF currently supports Latin/romanized catalogue text. Native-script PDF fonts are not configured.")
    if len(text) > 1200:
        raise ValueError("A PDF text field exceeds 1200 characters; shorten the catalogue field before creating a new draft.")
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def render_invoice(invoice: InvoiceDraft) -> bytes:
    if (invoice.state != DraftState.CONFIRMED or not invoice.invoice_id or not invoice.invoice_number
            or not invoice.invoice_date or not invoice.business_snapshot or not invoice.customer_snapshot
            or not invoice.totals or not invoice.items):
        raise ValueError("A complete confirmed invoice snapshot is required")
    stream = BytesIO()
    document = SimpleDocTemplate(stream, pagesize=A4, rightMargin=36, leftMargin=36,
                                 topMargin=40, bottomMargin=42, invariant=1,
                                 title=invoice.invoice_number, author=invoice.business_snapshot.name)
    seller, customer, totals = invoice.business_snapshot, invoice.customer_snapshot, invoice.totals
    story = [paragraph("DEMONSTRATION INVOICE", TITLE),
             paragraph("For testing only - not a statutory tax invoice"), Spacer(1, 10),
             paragraph(invoice.invoice_number),
             paragraph(f"Invoice date: {invoice.invoice_date.isoformat()} (India)"),
             paragraph(f"Supply: {invoice.supply_type.value.replace('_', ' ')} | Currency: INR"), Spacer(1, 8)]
    parties = Table([[paragraph("FROM"), paragraph("BILL TO")],
                     [paragraph(seller.name), paragraph(customer.name)],
                     [paragraph(seller.address), paragraph(customer.address)],
                     [paragraph("GSTIN: " + (seller.gstin or "Not provided")),
                      paragraph("GSTIN: " + (customer.gstin or "Not provided"))]], colWidths=[261, 262])
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf2f6"))]))
    story.extend([parties, Spacer(1, 18)])
    headings = ["#", "Product / HSN", "Qty / Unit", "Rate INR", "GST %", "Taxable INR"]
    rows = [[paragraph(h, SMALL) for h in headings]]
    for index, line in enumerate(invoice.items, 1):
        rows.append([paragraph(index, SMALL),
                     [paragraph(line.product_name), paragraph("HSN: " + (line.hsn or "Not provided"), SMALL)],
                     [paragraph(format(line.quantity, "f"), RIGHT), paragraph(line.unit, RIGHT)],
                     paragraph(f"{line.unit_price:.2f}", RIGHT), paragraph(format(line.gst_rate, "f"), RIGHT),
                     paragraph(f"{line.taxable:.2f}", RIGHT)])
    table = Table(rows, colWidths=[30, 158, 80, 85, 45, 125], repeatRows=1, splitInRow=1)
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf2f6")),
                               ("LINEBELOW", (0, 0), (-1, 0), .6, colors.HexColor("#123b54")),
                               ("LINEBELOW", (0, 1), (-1, -1), .25, colors.HexColor("#dce4e8")),
                               ("TOPPADDING", (0, 0), (-1, -1), 7),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story.extend([table, Spacer(1, 16)])
    summary = Table([[paragraph(label), paragraph(f"INR {value:.2f}", RIGHT)] for label, value in (
        ("Subtotal", totals.subtotal), ("CGST", totals.cgst), ("SGST", totals.sgst),
        ("IGST", totals.igst), ("Total GST", totals.total_tax), ("GRAND TOTAL", totals.grand_total))],
        colWidths=[343, 180])
    summary.setStyle(TableStyle([("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#eaf2f6")),
                                 ("TOPPADDING", (0, 0), (-1, -1), 5)]))
    story.append(KeepTogether([summary, Spacer(1, 12), paragraph(amount_words(totals.grand_total)),
                              Spacer(1, 28), paragraph("Authorized signatory: ____________________", RIGHT)]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 7)
        canvas.setFillColor(colors.HexColor("#52616b"))
        canvas.drawString(36, 24, invoice.invoice_number + " | Demonstration")
        canvas.drawRightString(A4[0] - 36, 24, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


@router.get("/{invoice_id}/pdf", response_class=Response, summary="Download a confirmed invoice PDF",
            responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
                       404: {"description": "Confirmed invoice not found"},
                       422: {"description": "Invoice cannot be rendered"}})
def download_pdf(invoice_id: UUID, request: Request):
    """Confirm a draft first, then paste its invoice_id here. Swagger offers Download file.

    Records are in memory and disappear on restart. PDF text currently supports Latin/romanized names.
    """
    invoice = request.app.state.drafts.get_invoice(invoice_id)
    if invoice is None:
        raise HTTPException(404, "Confirmed invoice not found. Use invoice_id from the confirmation response.")
    try:
        content = render_invoice(invoice)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{invoice.invoice_number}.pdf"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
