"""Exercise all locally supplied templates without publishing the resources."""
import argparse
import json
import logging
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image, ImageDraw
from app.generation import GeneratorLibrary
from app.generator.generator_core import _parse_date, default_value
from app.engine import Package, text_of


def sample_activity(name):
    return dict(name=name, purpose='加强学生之间的交流。', time='11月4日', location='活动中心',
                publicity='在各班群发布活动通知。', preparation='确认场地和参会人员。', scope='全院',
                participants='30', process=['签到并介绍活动安排。', '分组交流并记录意见。'],
                impact='收集学生对后续活动的建议。', summary='活动如期结束，建立后续交流机制。')


def main():
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='.build/qa-generator-v210')
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    photos = []
    for i, color in enumerate(('#8eae98', '#c9b286', '#98aac3')):
        path = root / f'测试照片{i+1}.jpg'
        picture = Image.new('RGB', (900, 600), color)
        ImageDraw.Draw(picture).text((50, 50), f'ARCHIVE TEST {i+1}', fill='white')
        picture.save(path)
        photos.append(str(path))
    library = GeneratorLibrary(root / 'data')
    catalog = library.catalog()
    results = []
    for name, spec in catalog.items():
        if name.startswith(('外部模板', '自定义模板')):
            continue
        values = {}
        for field in spec.get('fields', []):
            key, kind = field['name'], field.get('type', 'text')
            value = default_value(field)
            if kind == 'photos':
                value = photos[:2]
            elif kind == 'points':
                value = ['围绕学生需求开展服务，完善工作流程。', '汇总活动反馈，落实后续改进。']
            elif kind == 'task_groups':
                value = [dict(description='完善档案工作', goals=['提升整理效率'], measures=['开展培训', '定期检查'])]
            elif kind == 'activity_groups':
                value = [sample_activity('主题交流')]
            elif kind == 'toc':
                value = '工作内容|2\n重点工作|3'
            elif kind == 'events':
                value = '主题交流|11月4日|活动中心|学生会|指导教师'
            elif kind == 'choice':
                value = field.get('default') or field['choices'][0]
            elif kind == 'number' and not value:
                value = str(max(30, field.get('min', 1)))
            elif not value and field.get('required'):
                value = '信息工程' if key == 'college_name' else ('学生会办公室' if key == 'department_name' else '组织学生参加交流活动，记录反馈并完善后续服务。')
            values[key] = value
        # Generate both a standard document and alternative photo layouts.
        variants = [('标准', {})]
        if name in ('月份工作计划', '月份工作总结'):
            variants.append(('无目录', dict(toc='')))
        if spec.get('summary'):
            activities = [sample_activity(name) for name in ('主题交流', '学生座谈', '经验分享')]
            activities[1]['process'][0] += '\n[[照片1]]'
            activities[2]['summary'] += '\n[[照片2]]'
            legacy = {f'activity1_{key}': value for key, value in values['activities'][0].items()}
            legacy.update(activity2_name='旧草稿的第二项活动', activity2_summary='保留旧版只填写的概况。')
            variants += [('三列照片', dict(photo_paths=photos, photo_layout='横向三列', photo_position='文末', photo_page='紧接正文')),
                         ('单列照片', dict(photo_layout='竖向单列', photo_position='活动过程后')),
                         ('三项活动', dict(activities=activities, photo_position='按光标插入（逐张）')),
                         ('旧草稿', legacy)]
        for suffix, overrides in variants:
            destination = root / (name + '-' + suffix + '.docx')
            payload = {**values, **overrides}
            if suffix == '旧草稿':
                payload.pop('activities')
            result = library.generate(name, payload, destination, embed=suffix == '三列照片')
            package = Package(destination.read_bytes(), destination.name)
            all_text = ''.join(text_of(p) for p in package.paragraphs)
            assert '{{' not in all_text and '{%' not in all_text, name
            if name in ('月份工作计划', '月份工作总结'):
                document = Document(destination)
                paragraphs = document.paragraphs
                title_index = next(i for i, p in enumerate(paragraphs) if p.text == values['department_name'])
                title = paragraphs[title_index]
                has_toc = bool(overrides.get('toc', values['toc']))
                assert (title_index > 0) == has_toc
                assert title.alignment == WD_ALIGN_PARAGRAPH.CENTER
                assert title.paragraph_format.page_break_before == has_toc
                assert paragraphs[title_index + 1].text in ('一、总体工作思路', '一、总结部分')
                date_cn = _parse_date(values['date'], '成文日期')[1]
                if overrides.get('photo_position') == '文末':
                    assert date_cn in [paragraph.text for paragraph in paragraphs]
                else:
                    assert paragraphs[-1].text == date_cn
                section = document.sections[0]
                for header in (section.first_page_header, section.header):
                    name_text = header.tables[0].cell(0, 1).text.replace(' ', '')
                    assert '中北大学' in name_text and 'NORTHUNIVERSITYOFCHINA' in name_text
                    assert len(header._element.xpath('.//wp:inline/wp:extent')) == 1
            if spec.get('summary'):
                media = [p for p in package.parts if p.startswith('word/media/')]
                assert len(media) >= len(overrides.get('photo_paths', values['photo_paths'])), name
                document = Document(destination)
                paragraphs = [p.text for p in document.paragraphs]
                assert paragraphs.count('1. 主题交流') == 1
                if suffix == '三项活动':
                    second, third = (paragraphs.index(heading) for heading in ('2. 学生座谈', '3. 经验分享'))
                    assert second < third
                    assert '活动参与人数：30' in paragraphs[second:third] and '活动参与人数：30' in paragraphs[third:]
                    pictures = [index for index, p in enumerate(document.paragraphs) if p._p.xpath('.//w:drawing')]
                    assert len(pictures) == 2 and second < pictures[0] < third < pictures[1]
                    assert '[[照片' not in all_text
                if suffix == '旧草稿':
                    assert '2. 旧草稿的第二项活动' in paragraphs
                    assert '活动总结：保留旧版只填写的概况。' in paragraphs
            results.append(dict(name=name, variant=suffix, path=str(destination), warnings=result.warnings,
                                embedded=result.font_report.get('embedded', [])))
    assert len({r['name'] for r in results}) == 7
    (root / 'result.json').write_text(json.dumps({'ok': True, 'generated': results}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Validated {len(results)} DOCX outputs across seven template types')


if __name__ == '__main__':
    main()
