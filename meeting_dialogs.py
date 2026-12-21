"""Non-modal meeting tools. All Qt work runs on the application thread."""
import csv
import threading
from datetime import datetime

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QHeaderView, QHBoxLayout, QInputDialog,
    QLineEdit, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout,
)

from meeting_data import export_terms, import_terms, validated_terms
from summarizer import MeetingSummarizer
from ui_widgets import button, label


class GlossaryDialog(QDialog):
    def __init__(self, glossary, parent=None):
        super().__init__(parent)
        self.setWindowTitle("용어 사전")
        self.resize(610, 460)
        self.glossary = glossary
        self.projects = glossary.projects.copy()
        self.active = glossary.active
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        top = QHBoxLayout()
        top.addWidget(label("프로젝트"))
        self.project = QComboBox()
        self.project.addItems(list(self.projects))
        self.project.setCurrentText(self.active)
        self.project.currentTextChanged.connect(self.switch)
        top.addWidget(self.project, 1)
        top.addWidget(button("새 프로젝트", self.new_project))
        top.addWidget(button("CSV 가져오기", self.load_csv))
        top.addWidget(button("내보내기", self.save_csv))
        layout.addLayout(top)
        self.search = QLineEdit()
        self.search.setPlaceholderText("영어 원문 또는 지정 번역 검색")
        self.search.textChanged.connect(self.filter)
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 2)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setHorizontalHeaderLabels(["영어 원문", "지정 번역"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.table)
        self.status = label(glossary.error or "적용하면 선택한 프로젝트를 다음 인식과 번역부터 참고합니다.", True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        row.addWidget(button("＋ 용어 추가", self.add_row))
        row.addWidget(button("선택 삭제", self.delete_rows))
        row.addStretch()
        row.addWidget(button("취소", self.reject))
        row.addWidget(button("적용", self.save, primary=True))
        layout.addLayout(row)
        self.populate()

    def populate(self):
        self.search.clear()
        self.table.setRowCount(0)
        for source, target in self.projects[self.active].items():
            self.add_row(False, source, target)

    def add_row(self, checked=False, source="", target=""):
        self.search.clear()
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, value in enumerate((source, target)):
            self.table.setItem(row, col, QTableWidgetItem(value))
        if not source:
            self.table.setCurrentCell(row, 0)
            self.table.editItem(self.table.item(row, 0))
            self.table.scrollToItem(self.table.item(row, 0))

    def delete_rows(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            if not self.table.isRowHidden(row):
                self.table.removeRow(row)

    def filter(self, query):
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, not any(query.casefold() in self.table.item(row, c).text().casefold()
                                                 for c in range(2)))

    def collect(self):
        rows = [[self.table.item(i, j).text() for j in range(2)] for i in range(self.table.rowCount())]
        try:
            self.projects[self.active] = validated_terms(row for row in rows if any(row))
            self.status.setText("적용하면 선택한 프로젝트를 사용합니다.")
            return True
        except ValueError as exc:
            self.status.setText(str(exc))
            return False

    def switch(self, name):
        if not self.collect():
            self.project.blockSignals(True)
            self.project.setCurrentText(self.active)
            self.project.blockSignals(False)
            return
        self.active = name
        self.populate()

    def new_project(self):
        name, ok = QInputDialog.getText(self, "새 프로젝트", "프로젝트 이름")
        if ok and name.strip() and self.collect():
            name = name.strip()
            if name not in self.projects:
                self.projects[name] = {}
                self.project.addItem(name)
            self.project.setCurrentText(name)

    def load_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "용어 가져오기", "", "CSV (*.csv)")
        if path and self.collect():
            try:
                entries = import_terms(path)
                terms = {s.casefold(): (s, t) for s, t in self.projects[self.active].items()}
                terms.update({s.casefold(): (s, t) for s, t in entries.items()})
                self.projects[self.active] = dict(terms.values())
                self.populate()
                self.status.setText(f"{len(entries)}개 용어를 가져왔습니다. 적용 전까지 취소할 수 있습니다.")
            except (OSError, ValueError, csv.Error) as exc:
                self.status.setText(f"가져오기 실패 · {exc}")

    def save_csv(self):
        if self.collect():
            path, _ = QFileDialog.getSaveFileName(self, "용어 내보내기", "glossary.csv", "CSV (*.csv)")
            if path:
                try:
                    export_terms(path, self.projects[self.active])
                    self.status.setText("CSV를 저장했습니다.")
                except (OSError, csv.Error) as exc:
                    self.status.setText(f"내보내기 실패 · {exc}")

    def save(self):
        if self.collect():
            try:
                self.glossary.save(self.projects, self.active)
                self.accept()
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))


class InterimDialog(QDialog):
    completed = Signal(str, str)
    progress = Signal(str)

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setWindowTitle("회의 중간 요약")
        self.resize(610, 450)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        self.status = label()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        layout.addWidget(self.status)
        layout.addWidget(self.browser)
        row = QHBoxLayout()
        self.refresh = button("새로고침", self.start)
        self.copy = button("복사", lambda: QApplication.clipboard().setText(self.browser.toPlainText()))
        self.copy.setEnabled(False)
        row.addWidget(self.refresh)
        row.addWidget(self.copy)
        row.addStretch()
        row.addWidget(button("닫기", self.hide, primary=True))
        layout.addLayout(row)
        self.progress.connect(self.status.setText)
        self.completed.connect(self.finish)
        self.cancel = threading.Event()
        self.worker = None

    def start(self):
        if not self.refresh.isEnabled() or self.cancel.is_set():
            return
        limit = self.session.logger.saved_bytes
        if not limit:
            self.status.setText("저장된 발화가 없습니다. 대화가 시작된 후 새로고침하세요.")
            return
        marks = self.session.bookmarks.highlights()
        stamp = datetime.now().strftime("%H:%M:%S")
        self.refresh.setEnabled(False)
        self.status.setText("저장된 회의록을 읽는 중…")

        def wait_idle():
            if self.session.broadcast.pending_translations:
                self.progress.emit("실시간 번역이 끝나기를 기다리는 중…")
            while self.session.broadcast.pending_translations and not self.cancel.wait(.15):
                pass
            if self.cancel.is_set():
                raise InterruptedError()
            self.progress.emit(f"{stamp}까지의 대화를 요약하는 중…")

        def run():
            try:
                with open(self.session.log_filename, "rb") as f:
                    snapshot = f.read(limit).decode("utf-8")
                wait_idle()
                summarizer = MeetingSummarizer(self.session.model, timeout=30)
                text = summarizer.summarize_snapshot(snapshot, marks, wait_idle, self.cancel,
                                                       lambda: self.session.broadcast.pending_translations)
                self.completed.emit(text, f"{stamp} 기준 · 중간 요약")
            except InterruptedError:
                return
            except Exception as exc:
                self.completed.emit("", f"중간 요약 실패 · {exc}")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def finish(self, text, status):
        if not self.cancel.is_set():
            self.status.setText(status)
            if text:
                self.browser.setMarkdown(text)
                self.copy.setEnabled(True)
            self.refresh.setEnabled(True)

    def stop(self):
        self.cancel.set()
        self.hide()
