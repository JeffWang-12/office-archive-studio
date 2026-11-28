"""Create plans with a variable number of points in each section."""
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from PIL import Image

from .layout import BODY_FONT, add_h1, add_h2, add_para, add_title, set_run
from .signature import add_signature


def _format_monthly_header(header):
    if header.is_linked_to_previous:
        return
    logos = header._element.xpath('./w:p/w:r/w:drawing/wp:inline[.//pic:cNvPr[@name="logo_cover.png"]]')
    if not logos:
        return

    logo = logos[0]
    blip = logo.xpath(".//a:blip")[0]
    image_part = header.part.related_parts[blip.get(qn("r:embed"))]
    seal = BytesIO()
    with Image.open(BytesIO(image_part.blob)) as source:
        # The stock cover image has the seal on the left and both wordmarks on the right.
        source.crop((21, 39, 164, 183)).save(seal, format="PNG")
    seal.seek(0)

    rule = Paragraph(logo.xpath("ancestor::w:p")[0], header)
    drawing = logo.getparent()
    drawing.getparent().remove(drawing)
    rule.paragraph_format.space_after = Pt(0)
    rule.paragraph_format.line_spacing = Pt(1)
    for border in rule._p.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:space"), "0")
        border.set(qn("w:sz"), "4")

    # Keep the template's full-width rule below the compact masthead.
    seal_column_width, name_column_width = Pt(62), Pt(162)
    table = header.add_table(rows=1, cols=2, width=seal_column_width + name_column_width)
    rule._p.addprevious(table._tbl)
    table.autofit = False
    seal_cell, name_cell = table.rows[0].cells
    for column, cell, width in zip(table.columns, (seal_cell, name_cell), (seal_column_width, name_column_width)):
        column.width = cell.width = width
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM

    seal_paragraph = seal_cell.paragraphs[0]
    seal_format = seal_paragraph.paragraph_format
    seal_format.space_before = seal_format.space_after = Pt(0)
    seal_format.left_indent = Pt(5)
    seal_format.line_spacing = 1
    seal_run = seal_paragraph.add_run()
    seal_run.font.size = Pt(1)
    seal_run.add_picture(seal, height=Pt(44))
    for paragraph, name, font, size, line_height in (
        (name_cell.paragraphs[0], "中北大学", "楷体", 13, 17),
        (name_cell.add_paragraph(), "NORTH UNIVERSITY OF CHINA", "Times New Roman", 9.5, 11),
    ):
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = Pt(line_height)
        run = set_run(paragraph.add_run(name), east_asia=font, size=size, bold=True)
        if name == "中北大学":
            spacing = OxmlElement("w:spacing")
            spacing.set(qn("w:val"), "105")
            run._r.rPr.insert_element_before(spacing, "w:sz")

def cn_number(n):
    numbers = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二")
    return numbers[n - 1] if 1 <= n <= 12 else str(n)


def build_plan(template_path: Path, output_path: Path, values: dict, monthly: bool) -> None:
    document = Document(template_path)
    body = document._body._body
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)

    if monthly:
        section = document.sections[0]
        _format_monthly_header(section.header)
        _format_monthly_header(section.first_page_header)
        toc = str(values.get("toc", "")).strip()
        if toc:
            add_para(document, "目录", first_indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, size=22, line=33)
            for line in toc.splitlines():
                name, _, page = line.partition("|")
                add_para(document, f"{name.strip()}　　　　　　　　　{page.strip()}", first_indent=False)
        title = add_title(document, values["department_name"])
        title.paragraph_format.page_break_before = bool(toc)
    else:
        add_title(document, f'{values["college_name"]}学院学生会', f'{values["year"]}年工作计划')

    for title, name in (
        ("一、总体工作思路", "overall_idea"),
        ("二、需要全面推进的工作", "comprehensive_work"),
        ("三、需要重点推进的工作和创新性工作", "priority_work"),
    ):
        add_h1(document, title)
        items = values.get(name, [])
        if isinstance(items, str):
            items = [line.strip() for line in items.splitlines() if line.strip()]
        if name == "overall_idea":
            for index, item in enumerate(items, 1):
                prefix = f"{index}. " if len(items) > 1 else ""
                add_para(document, prefix + str(item).replace("\n", " "), font=BODY_FONT, size=16)
            continue
        for index, task in enumerate(items):
            task_start = len(document.paragraphs)
            number = cn_number(index + 1)
            add_h2(document, f"（{number}）任务之{number}：{task['description']}")
            for goal_index, goal in enumerate(task["goals"], 1):
                add_para(document, f"{goal_index}.目标：{goal}", font=BODY_FONT, size=16, bold=True)
            if task["measures"]:
                add_para(document, "具体措施：", font=BODY_FONT, size=16)
                for measure_index, measure in enumerate(task["measures"], 1):
                    add_para(document, f"（{measure_index}）{measure}", font=BODY_FONT, size=16)
            if name == "priority_work" and index == len(items) - 1:
                task_chars = len(task["description"]) + sum(len(value) for value in task["goals"] + task["measures"])
                if task_chars < 350:
                    for paragraph in document.paragraphs[task_start:]:
                        paragraph.paragraph_format.keep_with_next = True

    add_signature(document, values["signature_unit"], values["date_cn"])
    document.save(output_path)
