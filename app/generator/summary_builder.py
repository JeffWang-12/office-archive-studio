"""Build variable-length summaries while retaining the approved page/header design."""
import re
import unicodedata
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.image.image import Image as DocxImage
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from fontTools.ttLib import TTFont

from .layout import BODY_FONT, add_h1, add_h2, add_para, add_title
from .signature import add_signature

PHOTO_MARKER = re.compile(r"^\[\[照片([1-3]?)\]\]$")


def build_summary(template_path: Path, output_path: Path, values: dict, monthly: bool) -> None:
    document = Document(template_path)
    body = document._body._body
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)

    photos = values.get("photo_paths", [])
    used_photos = set()
    layout = values.get("photo_layout", "横向两列")
    position = values.get("photo_position", "活动总结后")
    separate_page = values.get("photo_page", "紧接正文") == "照片单独成页"
    font_path = template_path.parent.parent / "fonts" / "仿宋_GB2312.ttf"
    section = document.sections[0]
    usable_width = section.page_width - section.left_margin - section.right_margin

    def fits_one_line(text: str) -> bool:
        available_pt = (usable_width - Pt(32)) / 12700
        if font_path.exists():
            font = TTFont(font_path, lazy=True)
            try:
                cmap = font.getBestCmap()
                metrics = font["hmtx"].metrics
                units = font["head"].unitsPerEm
                width_pt = sum(metrics.get(cmap.get(ord(char), ".notdef"), (units, 0))[0] * 16 / units for char in text)
            finally:
                font.close()
            return width_pt <= available_pt - 2
        cells = sum(2 if unicodedata.east_asian_width(char) in "FW" else 1 for char in text)
        max_fullwidth = int(available_pt / 16)
        return cells <= max_fullwidth * 2

    def picture_size(path, max_width, max_height):
        image = DocxImage.from_file(path)
        scale = min(max_width / image.width, max_height / image.height)
        return int(image.width * scale), int(image.height * scale)

    def add_photo(index: int):
        if index > len(photos) or index in used_photos:
            return
        path = photos[index - 1]
        width, height = picture_size(path, min(Cm(12), usable_width - Cm(0.8)), Cm(10))
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_together = True
        paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
        paragraph.paragraph_format.line_spacing = 1
        paragraph.add_run().add_picture(path, width=width, height=height)
        used_photos.add(index)

    def add_all_photos():
        pending = [i for i in range(1, len(photos) + 1) if i not in used_photos]
        if not pending:
            return
        photo_heading = add_h2(document, "活动照片")
        photo_heading.paragraph_format.page_break_before = separate_page
        columns = {"竖向单列": 1, "横向两列": 2, "横向三列": 3}.get(layout, 2)
        if columns == 1:
            for i in pending:
                add_photo(i)
        else:
            table = document.add_table(rows=1, cols=columns)
            table.autofit = False
            table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            cell_photo_width = (usable_width - Cm(0.8)) / columns - Cm(0.4)
            for cell, i in zip(table.rows[0].cells, pending):
                width, height = picture_size(photos[i - 1], cell_photo_width, Cm(9))
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                paragraph = cell.paragraphs[0]
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
                paragraph.paragraph_format.line_spacing = 1
                paragraph.add_run().add_picture(photos[i - 1], width=width, height=height)
                used_photos.add(i)
            for i in pending[columns:]:
                add_photo(i)
        if separate_page and position != "文末":
            document.add_page_break()

    def add_text(text: str):
        for line in re.split(r"\r?\n", str(text)):
            line = line.strip()
            if not line:
                continue
            match = PHOTO_MARKER.fullmatch(line)
            if match:
                if match.group(1):
                    add_photo(int(match.group(1)))
                else:
                    add_all_photos()
            else:
                add_para(document, line, font=BODY_FONT, size=16)

    def add_points(items, *, nested=False):
        if isinstance(items, str):
            items = [line for line in items.splitlines() if line.strip()]
        groups = [[line.strip() for line in str(item).splitlines() if line.strip()] for item in items]
        text_count = sum(any(not PHOTO_MARKER.fullmatch(line) for line in group) for group in groups)
        index = 0
        for group in groups:
            numbered = False
            for line in group:
                if PHOTO_MARKER.fullmatch(line):
                    add_text(line)
                    continue
                prefix = ""
                if not numbered:
                    index += 1
                    if text_count > 1:
                        prefix = f"（{index}）" if nested else f"{index}. "
                    numbered = True
                add_para(document, prefix + line, font=BODY_FONT, size=16)

    def add_detail(label: str, value: str):
        if isinstance(value, list):
            if value:
                add_para(document, label, font=BODY_FONT, size=16)
                add_points(value, nested=True)
            return
        value = str(value or "").strip()
        if not value:
            return
        if "\n" not in value and not PHOTO_MARKER.fullmatch(value) and fits_one_line(label + value):
            add_para(document, label + value, font=BODY_FONT, size=16)
            return
        add_para(document, label, font=BODY_FONT, size=16)
        lines = value.splitlines()
        for index in range(len(lines) - 1, -1, -1):
            if lines[index].strip() and not PHOTO_MARKER.fullmatch(lines[index].strip()):
                if lines[index].rstrip()[-1] not in "。！？.!?；;":
                    lines[index] = lines[index].rstrip() + "。"
                break
        add_text("\n".join(lines))

    if monthly:
        toc = str(values.get("toc", "")).strip()
        if toc:
            add_para(document, "目录", first_indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, size=22, line=33)
            for line in toc.splitlines():
                name, _, page = line.partition("|")
                add_para(document, f"{name.strip()}　　　　　　　　　{page.strip()}", first_indent=False)
        title = add_title(document, values["department_name"])
        title.paragraph_format.page_break_before = bool(toc)
    else:
        add_title(document, f'{values["college_name"]}学院学生会', f'{values["year"]}年工作总结')

    add_h1(document, "一、总结部分")
    add_points(values.get("summary_main", []))
    add_h1(document, "二、创新性或特色工作")
    for number, activity in enumerate(values["activities"], 1):
        add_h2(document, f"{number}. {activity['name']}")
        for key, label in (
            ("purpose", "活动目的："), ("time", "活动时间："),
            ("location", "活动地点："), ("publicity", "活动宣传方式："),
            ("preparation", "活动准备："), ("scope", "活动覆盖范围："),
            ("participants", "活动参与人数："), ("process", "活动过程："),
            ("impact", "活动影响力："), ("summary", "活动总结："),
        ):
            add_detail(label, activity.get(key, ""))
            if number == 1 and key == "process" and position == "活动过程后":
                add_all_photos()
    if position in {"活动总结后", "困难建议前"}:
        add_all_photos()
    suggestions = values.get("suggestions", [])
    add_h1(document, "三、存在的困难和问题及相应建议" if suggestions else "三、存在的困难和问题")
    if suggestions:
        add_h2(document, "1. 存在的困难")
    add_points(values.get("problems", []))
    if suggestions:
        add_h2(document, "2. 相应建议")
        add_points(suggestions)
    if position in {"自定义标记", "按光标插入（逐张）"} and len(used_photos) != len(photos):
        raise ValueError("请为每张照片选择正文中的插入位置。")
    add_signature(document, values["signature_unit"], values["date_cn"])
    if position == "文末":
        add_all_photos()
    document.save(output_path)
