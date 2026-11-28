"""Apply the same closing layout to plans and summaries."""
import unicodedata

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from .layout import add_para


def estimated_width(text):
    return sum(16 if unicodedata.east_asian_width(char) in 'FW' else 10 if char.isdigit() else 8 for char in text)


def add_signature(document, unit, date_cn):
    for _ in range(3):
        blank = add_para(document, first_indent=False)
        blank.paragraph_format.keep_with_next = True
    signature = add_para(document, unit, align=WD_ALIGN_PARAGRAPH.RIGHT, first_indent=False)
    centered_indent = (estimated_width(date_cn) - estimated_width(unit)) / 2
    right_margin = document.sections[-1].right_margin.pt
    signature.paragraph_format.right_indent = Pt(max(-right_margin + 8, centered_indent))
    signature.paragraph_format.keep_with_next = True
    date_line = add_para(document, date_cn, align=WD_ALIGN_PARAGRAPH.RIGHT, first_indent=False)
    date_line.paragraph_format.right_indent = Pt(0)
