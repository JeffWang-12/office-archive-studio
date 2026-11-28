"""Assemble an office archive from a cover and ordered Word documents."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import shutil
import uuid
import zipfile

from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt
from docxcompose.composer import Composer
from docxcompose.image import ImageWrapper

from .generator.font_embedder import embed_fonts
from .generator.generator_core import _parse_date, _safe_filename
from .generator.layout import BLACK_FONT, TITLE_FONT, add_para
from .generator.signature import add_signature


class MergeError(ValueError):
    pass


@dataclass(frozen=True)
class SourceInfo:
    path: Path
    bytes: int
    section_count: int


class ArchiveComposer(Composer):
    def fix_section_types(self, doc):
        # The original section properties are restored after each append.
        pass

    def fix_header_and_footers(self, doc):
        pass


def inspect_source(path):
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() != '.docx' or path.name.startswith('~$'):
        raise MergeError(f'请选择有效的 .docx 文件：{path.name}')
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None or 'word/document.xml' not in archive.namelist():
                raise MergeError(f'文档压缩结构损坏：{path.name}')
            if any(name.lower().startswith('_xmlsignatures/') for name in archive.namelist()):
                raise MergeError(f'文档含数字签名，合并会使签名失效：{path.name}')
        count = len(Document(path).sections)
    except MergeError:
        raise
    except Exception as exc:
        raise MergeError(f'Word 文档损坏或无法读取：{path.name}（{exc}）') from exc
    if count != 1:
        raise MergeError(f'文档包含多个分节，暂不能安全合并：{path.name}')
    return SourceInfo(path, path.stat().st_size, count)


def directory_label(path):
    path = Path(path)
    for paragraph in Document(path).paragraphs:
        text = paragraph.text.strip()
        if text and text != '目录' and len(text) <= 40 and '{{' not in text:
            return text
    return path.stem


def is_cover_document(path):
    path = Path(path)
    if any(word in path.stem for word in ('封面', '封皮')):
        return True
    lines = [re.sub(r'\s+', '', p.text) for p in Document(path).paragraphs if p.text.strip()]
    return (len(lines) <= 5 and any('学生会' in line for line in lines) and any('年' in line for line in lines)
            and any(line in ('工作总结', '工作计划') for line in lines))


class SectionParts:
    def __init__(self, document):
        self.document = document
        self.package = document.part.package
        self.copied = {}

    def copy(self, source, is_header):
        if source in self.copied:
            return self.copied[source]
        kind = 'header' if is_header else 'footer'
        xml = parse_xml(source.blob)
        part = type(source)(self.package.next_partname(f'/word/{kind}Merged%d.xml'), source.content_type,
                            xml, self.package)
        relationship_ids = {}
        for old_id, rel in source.rels.items():
            if rel.is_external:
                new_id = part.relate_to(rel.target_ref, rel.reltype, is_external=True)
            elif rel.reltype == RT.IMAGE:
                image = self.package.image_parts._get_by_sha1(rel.target_part.sha1)
                if image is None:
                    image = self.package.image_parts._add_image_part(ImageWrapper(rel.target_part))
                new_id = part.relate_to(image, RT.IMAGE)
            else:
                raise MergeError(f'页眉页脚包含暂不支持的对象：{rel.reltype.rsplit("/", 1)[-1]}')
            relationship_ids[old_id] = new_id
        relationship_namespace = qn('r:id').split('}')[0] + '}'
        for node in xml.iter():
            for attr, value in node.attrib.items():
                if attr.startswith(relationship_namespace) and value in relationship_ids:
                    node.set(attr, relationship_ids[value])
        self.copied[source] = part
        return part

    def restore(self, source, page_start):
        section = self.document.sections[-1]
        original = deepcopy(source.sections[0]._sectPr)
        section._sectPr.getparent().replace(section._sectPr, original)
        section = self.document.sections[-1]
        section.start_type = WD_SECTION_START.NEW_PAGE
        for tag, is_header, rel_type in (('w:headerReference', True, RT.HEADER), ('w:footerReference', False, RT.FOOTER)):
            for ref in original.findall(qn(tag)):
                part = self.copy(source.part.related_parts[ref.get(qn('r:id'))], is_header)
                ref.set(qn('r:id'), self.document.part.relate_to(part, rel_type))
        for name in ('header', 'first_page_header', 'even_page_header', 'footer', 'first_page_footer', 'even_page_footer'):
            getattr(section, name).is_linked_to_previous = False
        _set_page_start(section, page_start)
        return section


def _set_page_start(section, start):
    props = section._sectPr
    numbering = props.find(qn('w:pgNumType'))
    if numbering is None and start is not None:
        numbering = OxmlElement('w:pgNumType')
        props.insert_element_before(numbering, 'w:cols', 'w:titlePg', 'w:docGrid')
    if numbering is not None:
        if start is None:
            numbering.attrib.pop(qn('w:start'), None)
        else:
            numbering.set(qn('w:start'), str(start))


def _field(paragraph, instruction):
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), instruction)
    field.set(qn('w:dirty'), 'true')
    run = paragraph.add_run('')
    run.font.name = 'Times New Roman'
    field.append(run._r)
    paragraph._p.append(field)


def _page_footer(section):
    for footer in (section.footer, section.first_page_footer, section.even_page_footer):
        if not any('PAGE' in instruction.upper().split() for instruction in footer._element.xpath('.//@w:instr | .//w:instrText/text()')):
            paragraph = footer.add_paragraph() if any(p.text for p in footer.paragraphs) else footer.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _field(paragraph, 'PAGE')


def _append_directory(document, section, labels):
    add_para(document, '目录', font=TITLE_FONT, size=22, align=WD_ALIGN_PARAGRAPH.CENTER,
             first_indent=False, before=18, line=33, keep=True)
    width = section.page_width - section.left_margin - section.right_margin
    for index, label in enumerate(labels, 1):
        paragraph = add_para(document, label + '\t', font=BLACK_FONT, align=WD_ALIGN_PARAGRAPH.LEFT, first_indent=False)
        paragraph.paragraph_format.tab_stops.add_tab_stop(width - Pt(8), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        _field(paragraph, f'PAGEREF ArchiveDept{index} \\h')


def _add_bookmarks(document, starts):
    ids = [int(node.get(qn('w:id'))) for node in document._element.xpath('.//w:bookmarkStart')
           if node.get(qn('w:id'), '').isdigit()]
    base = max(ids, default=0)
    for index, paragraph in enumerate(starts, 1):
        start, end = OxmlElement('w:bookmarkStart'), OxmlElement('w:bookmarkEnd')
        start.set(qn('w:name'), f'ArchiveDept{index}')
        for node in (start, end):
            node.set(qn('w:id'), str(base + index))
        paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, start)
        paragraph._p.append(end)
    settings = document.settings.element
    update = settings.find(qn('w:updateFields'))
    if update is None:
        update = OxmlElement('w:updateFields')
        settings.append(update)
    update.set(qn('w:val'), 'true')


def merge_docx(paths, output_folder, output_name, fonts_dir, restart_pages=False, conclusion='', signature_date='',
               include_directory=True, directory_labels=None):
    sources = [inspect_source(path) for path in paths]
    if len(sources) < 2:
        raise MergeError('请至少添加两份 Word 文档。')
    if len({info.path for info in sources}) != len(sources):
        raise MergeError('重复添加了同一文档。')
    if include_directory and not is_cover_document(sources[0].path):
        raise MergeError('目录模式要求第一份为封皮。请将封皮移到列表第一位。')
    if include_directory and any(is_cover_document(info.path) for info in sources[1:]):
        raise MergeError('列表中有多份封皮，每次合并只能保留第一位的一份封皮。')
    labels = directory_labels if directory_labels is not None else [directory_label(info.path) for info in sources[1:]]
    if include_directory and (len(labels) != len(sources) - 1 or any(not label.strip() or len(label) > 80 for label in labels)):
        raise MergeError('请为每份正文填写 1—80 个字符的目录名称。')
    conclusion_lines = [re.sub(r'\s+', ' ', line).strip() for line in conclusion.splitlines() if line.strip()]
    if not conclusion_lines or sum(map(len, conclusion_lines)) > 2000:
        raise MergeError('请填写工作结语，长度须为 1—2000 个字符。')
    if conclusion_lines[-1][-1] not in '。！？.!?':
        conclusion_lines[-1] += '。'
    try:
        _, date_cn = _parse_date(signature_date, '落款日期')
    except ValueError as exc:
        raise MergeError(str(exc)) from exc
    output_folder = Path(output_folder).resolve()
    output_folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output_folder).free < max(20 * 1024 * 1024, 3 * sum(info.bytes for info in sources)):
        raise MergeError('磁盘剩余空间不足，无法合并档案。')
    stem = datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + _safe_filename(output_name or '合并档案')
    destination = output_folder / (stem + '.docx')
    if destination.exists():
        destination = output_folder / f'{stem}_{uuid.uuid4().hex[:8]}.docx'
    temporary = destination.with_name(f'.{destination.stem}.{uuid.uuid4().hex}.part.docx')
    try:
        document = Document(sources[0].path)
        unit = next((p.text.strip() for p in document.paragraphs if p.text.strip().endswith('学院')), '学院')
        if include_directory:
            for footer in (document.sections[0].footer, document.sections[0].first_page_footer, document.sections[0].even_page_footer):
                for node in footer._element.xpath('.//w:fldSimple[contains(@w:instr, "PAGE")] | .//w:p[.//w:instrText[contains(., "PAGE")]]'):
                    if node.getparent() is not None:
                        node.getparent().remove(node)
        composer = ArchiveComposer(document, preserve_styles=True)
        copier = SectionParts(document)
        if include_directory:
            document.add_section(WD_SECTION_START.NEW_PAGE)
            directory = Document(sources[1].path)
            section = copier.restore(directory, 1)
            section.different_first_page_header_footer = False
            _page_footer(section)
            _append_directory(document, section, labels)
        starts = []
        for info in sources[1:]:
            source = Document(info.path)
            document.add_section(WD_SECTION_START.NEW_PAGE)
            before = len(document.paragraphs)
            composer.append(source)
            added = document.paragraphs[before:]
            if not added:
                raise MergeError(f'未找到“{info.path.name}”的正文段落。')
            starts.append(next((p for p in added if p.text.strip()), added[0]))
            section = copier.restore(source, 1 if restart_pages else None)
            if include_directory:
                _page_footer(section)
        if include_directory:
            _add_bookmarks(document, starts)
        for index, line in enumerate(conclusion_lines):
            paragraph = add_para(document, line, before=22 if index == 0 else 0)
            if index == 0:
                borders = OxmlElement('w:pBdr')
                top = OxmlElement('w:top')
                for key, value in (('val', 'single'), ('sz', '8'), ('space', '8'), ('color', '000000')):
                    top.set(qn(f'w:{key}'), value)
                borders.append(top)
                props = paragraph._p.get_or_add_pPr()
                props.insert_element_before(borders, 'w:spacing', 'w:ind', 'w:jc')
        add_signature(document, unit + '学生会', date_cn)
        document.save(temporary)
        report = embed_fonts(temporary, Path(fonts_dir))
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise MergeError('合并文档压缩结构校验失败。')
        if len(Document(temporary).sections) != len(sources) + int(include_directory):
            raise MergeError('合并后的分节数量不正确。')
        temporary.replace(destination)
    except MergeError:
        raise
    except Exception as exc:
        raise MergeError(f'合并失败，未保存不完整文件：{exc}') from exc
    finally:
        temporary.unlink(missing_ok=True)
    return destination, len(sources), report
