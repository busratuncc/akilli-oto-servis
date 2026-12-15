from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph

INK = colors.HexColor("#142231")
MUTED = colors.HexColor("#526477")
BORDER = colors.HexColor("#dce3e9")
PALE = colors.HexColor("#f3f6f8")
ACCENT = colors.HexColor("#ca4d19")
MARGIN = 42
WIDTH = A4[0] - 2 * MARGIN - 12
REGULAR = "ServiceSans"
BOLD = "ServiceSansBold"
PDF_BUILD_LOCK = Lock()


@lru_cache(maxsize=1)
def _register_fonts() -> None:
    for directory, regular, bold in (
        ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        ("C:/Windows/Fonts", "arial.ttf", "arialbd.ttf"),
        ("/System/Library/Fonts/Supplemental", "Arial.ttf", "Arial Bold.ttf"),
    ):
        font_dir = Path(directory)
        if (font_dir / regular).is_file() and (font_dir / bold).is_file():
            pdfmetrics.registerFont(TTFont(REGULAR, str(font_dir / regular)))
            pdfmetrics.registerFont(TTFont(BOLD, str(font_dir / bold)))
            return
    raise RuntimeError("A Unicode PDF font is required (DejaVu Sans or Arial)")


def prepare_fonts() -> None:
    with PDF_BUILD_LOCK:
        _register_fonts()


def number(value: Decimal, language: str, *, money: bool = True) -> str:
    formatted = f"{value or Decimal(0):,.2f}"
    if not money:
        formatted = formatted.rstrip("0").rstrip(".")
    if language == "tr":
        return formatted.translate(str.maketrans(".,", ",."))
    return formatted


def display_date(value: date, language: str) -> str:
    return value.strftime("%d.%m.%Y" if language == "tr" else "%d/%m/%Y")


def paragraph(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


def build_document(doc, story, *, reference: str, language: str) -> None:
    page_label = "Sayfa" if language == "tr" else "Page"

    def page_footer(canvas, document):
        width, height = document.pagesize
        canvas.saveState()
        canvas.setStrokeColor(ACCENT)
        canvas.setLineWidth(2)
        canvas.line(MARGIN, height - 31, width - MARGIN, height - 31)
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, 34, width - MARGIN, 34)
        canvas.setFillColor(MUTED)
        canvas.setFont(REGULAR, 8)
        canvas.drawString(MARGIN, 20, reference)
        canvas.drawRightString(width - MARGIN, 20, f"{page_label} {document.page}")
        canvas.restoreState()

    # ReportLab's registered TrueType fonts share state across documents.
    with PDF_BUILD_LOCK:
        doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
