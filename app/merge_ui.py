"""Native ordered Word merge workflow."""
from pathlib import Path
import sys

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDateEdit, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from .generator.font_embedder import scan_fonts
from .generator_fields import action
from .merge_core import directory_label, inspect_source, is_cover_document, merge_docx
from .platform import resource_root


class MergePage(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.sources = []
        self.output_folder = host.store.root / '合并结果'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(17)
        source_card = QFrame()
        source_card.setObjectName('card')
        source_layout = QVBoxLayout(source_card)
        source_layout.setContentsMargins(20, 12, 20, 12)
        heading = QLabel('文档顺序')
        heading.setObjectName('section')
        source_layout.addWidget(heading)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['位置', '目录显示名称', 'Word 文件'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(185)
        source_layout.addWidget(self.table, 1)
        controls = QHBoxLayout()
        for caption, callback in [('添加 Word', self.add_files), ('添加文件夹', self.add_folder),
                                  ('加入刚生成的文档', self.add_latest), ('上移', lambda: self.move(-1)),
                                  ('下移', lambda: self.move(1)), ('改目录名称', self.edit_label),
                                  ('移除', self.remove_selected)]:
            controls.addWidget(host.add_control(action(caption, callback)))
        controls.addStretch()
        source_layout.addLayout(controls)
        self.status = QLabel('封皮应排在第 1 位')
        self.status.setObjectName('muted')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        source_layout.addWidget(self.status)
        layout.addWidget(source_card, 1)

        settings_card = QFrame()
        settings_card.setObjectName('card')
        settings = QGridLayout(settings_card)
        settings.setContentsMargins(20, 12, 20, 12)
        self.filename = QLineEdit('合并档案')
        self.filename.setAccessibleName('合并文件名')
        self.date = QDateEdit(QDate.currentDate())
        self.date.setDisplayFormat('yyyy-MM-dd')
        self.date.setCalendarPopup(True)
        self.date.setAccessibleName('合并结语落款日期')
        self.conclusion = QTextEdit()
        self.conclusion.setAcceptRichText(False)
        self.conclusion.setPlaceholderText('填写全院工作结语')
        self.conclusion.setFixedHeight(82)
        self.path = QLineEdit(str(self.output_folder))
        self.path.setReadOnly(True)
        settings.addWidget(QLabel('文件名'), 0, 0)
        settings.addWidget(self.filename, 0, 1)
        settings.addWidget(QLabel('落款日期'), 0, 2)
        settings.addWidget(self.date, 0, 3)
        settings.addWidget(QLabel('结语'), 1, 0, Qt.AlignmentFlag.AlignTop)
        settings.addWidget(self.conclusion, 1, 1, 1, 3)
        settings.addWidget(QLabel('保存到'), 2, 0)
        settings.addWidget(self.path, 2, 1)
        settings.addWidget(action('选择目录', self.choose_output), 2, 2)
        settings.addWidget(action('打开结果目录', self.open_output), 2, 3)
        self.restart_pages = QCheckBox('各部门页码重新从 1 开始')
        self.restart_pages.setToolTip('默认页码从目录起连续。')
        settings.addWidget(self.restart_pages, 3, 1, 1, 2)
        settings.addWidget(host.add_control(action('一键合并 Word', self.merge, True)), 3, 3)
        settings.setColumnStretch(1, 1)
        layout.addWidget(settings_card)

    def refresh(self, selected=-1):
        self.table.setRowCount(len(self.sources))
        for index, (path, label, cover) in enumerate(self.sources):
            caption = ('封皮' if index == 0 else '⚠ 封皮位置错误') if cover else label
            for column, value in enumerate((str(index + 1), caption, path.name)):
                item = QTableWidgetItem(value)
                if column == 2:
                    item.setToolTip(str(path))
                self.table.setItem(index, column, item)
        if selected >= 0:
            self.table.selectRow(selected)
        self.status.setText(f'已加入 {len(self.sources)} 份文档。第 1 位应为封皮。')

    def add_paths(self, paths):
        known = {path for path, _, _ in self.sources}
        rejected = []
        for path in paths:
            try:
                resolved = Path(path).resolve()
                if resolved in known:
                    continue
                info = inspect_source(resolved)
                cover = is_cover_document(info.path)
                self.sources.append((info.path, '' if cover else directory_label(info.path), cover))
                known.add(info.path)
            except (ValueError, OSError) as exc:
                rejected.append(str(exc))
        self.refresh(len(self.sources) - 1)
        if rejected:
            QMessageBox.warning(self, '未加入的文件', '\n'.join(rejected[:8]))

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '选择要合并的 Word 文件', '', 'Word 文档 (*.docx)')
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '选择包含 Word 文件的文件夹')
        if folder:
            paths = sorted((path for path in Path(folder).glob('*.docx') if not path.name.startswith('~$')),
                           key=lambda path: path.name.casefold())
            self.add_paths(paths)

    def add_latest(self):
        path = self.host.generation.last_output
        if not path:
            self.host.error('请先在“档案生成”页面生成 Word 文档。')
            return
        self.add_paths([path])

    def move(self, step):
        row = self.table.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self.sources):
            return
        if row == 0 and self.sources[0][2]:
            return
        if target == 0 and self.sources[0][2]:
            self.host.error('封皮应保留在第 1 位。')
            return
        self.sources[row], self.sources[target] = self.sources[target], self.sources[row]
        self.refresh(target)

    def edit_label(self):
        row = self.table.currentRow()
        if row < 0 or self.sources[row][2]:
            self.host.error('请选中一份部门材料。')
            return
        path, label, cover = self.sources[row]
        label, ok = QInputDialog.getText(self, '修改目录名称', '目录中显示的名称', text=label)
        if ok:
            label = label.strip()
            if not label or len(label) > 80:
                self.host.error('目录名称须为 1—80 个字符。')
                return
            self.sources[row] = path, label, cover
            self.refresh(row)

    def remove_selected(self):
        row = self.table.currentRow()
        if row >= 0:
            self.sources.pop(row)
            self.refresh(min(row, len(self.sources) - 1))

    def choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, '选择合并结果保存目录', str(self.output_folder.parent))
        if folder:
            self.output_folder = Path(folder)
            self.path.setText(folder)

    def open_output(self):
        if self.output_folder.is_dir():
            self.host.open_path(self.output_folder)
        else:
            self.host.error('合并成功后会自动创建结果目录。')

    def merge(self):
        if self.host.busy:
            return
        if len(self.sources) < 2 or not self.sources[0][2]:
            self.host.error('请先在第 1 位加入封皮，再添加至少一份部门 Word 材料。')
            return
        paths = [path for path, _, _ in self.sources]
        labels = [label for _, label, _ in self.sources[1:]]
        folder, filename = self.output_folder, self.filename.text()
        date = self.date.date().toString('yyyy-MM-dd')
        conclusion, restart = self.conclusion.toPlainText(), self.restart_pages.isChecked()
        fonts = [self.host.generation.library.root / 'fonts', resource_root() / 'assets/fonts']
        if getattr(sys, 'frozen', False):
            fonts.insert(0, Path(sys.executable).parent / 'fonts')
        font_folder = next((path for path in fonts if scan_fonts(path)), fonts[-1])

        def work():
            return merge_docx(paths, folder, filename, font_folder, restart_pages=restart,
                              conclusion=conclusion, signature_date=date, directory_labels=labels)

        def complete(result):
            path, count, report = result
            self.status.setText(f'已合并 {count} 份文档：{path.name}')
            skipped = '\n'.join(f"{item['font']}：{item['reason']}" for item in report.get('skipped', []))
            note = f'合并文档已保存：\n{path}'
            if skipped:
                note += '\n\n字体提示：\n' + skipped
            QMessageBox.information(self, '档案合并完成', note)

        self.host.run_task('正在合并并校验 Word 档案', work, complete)
