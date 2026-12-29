"""Shows a structured Result: status header, tables, key/value groups, gauges and technical details."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QPlainTextEdit, QProgressBar, QScrollArea, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from lcc.core.export import FORMATS, render
from lcc.core.model import Gauge, KeyValue, Result, Status, Table
from lcc.ui.theme import STATUS_COLOURS, STATUS_SYMBOLS, fixed_font, rgba, tint


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def render_table(t: Table) -> QWidget:
    box = QGroupBox(t.title)
    tw = QTableWidget(len(t.rows), len(t.columns))
    tw.setHorizontalHeaderLabels(list(t.columns))
    tw.setEditTriggers(QAbstractItemView.NoEditTriggers)
    tw.setSelectionBehavior(QAbstractItemView.SelectRows)
    tw.setAlternatingRowColors(not t.row_status)
    tw.verticalHeader().setVisible(False)
    tw.setAccessibleName(t.title)
    for r, row in enumerate(t.rows):
        status = t.row_status[r] if t.row_status else None
        for c, value in enumerate(row):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            if status is not None and status is not Status.OK:
                item.setBackground(QBrush(tint(STATUS_COLOURS[status], 45)))
            tw.setItem(r, c, item)
    header = tw.horizontalHeader()
    # Keep the order the operation chose (e.g. drives followed by their partitions)
    # until the user clicks a column heading.
    header.setSortIndicator(-1, Qt.AscendingOrder)
    tw.setSortingEnabled(True)
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    header.setStretchLastSection(True)
    # Show up to ~14 rows without an inner scrollbar; longer tables scroll inside.
    visible = min(len(t.rows), 14)
    tw.setMinimumHeight(header.sizeHint().height() + max(visible, 1) * tw.verticalHeader().defaultSectionSize() + 6)
    lay = QVBoxLayout(box)
    lay.addWidget(tw)
    return box


def render_kv(kv: KeyValue) -> QWidget:
    box = QGroupBox(kv.title)
    form = QFormLayout(box)
    for key, value in kv.pairs:
        v = QLabel(value)
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(QLabel(f"{key}:"), v)
    return box


def render_gauge(g: Gauge) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    name = QLabel(f"<b>{g.title}</b>")
    name.setMinimumWidth(160)
    bar = QProgressBar()
    bar.setRange(0, 1000)
    bar.setValue(int(max(0.0, min(1.0, g.fraction)) * 1000))
    bar.setFormat(f"{g.fraction * 100:.0f}%")
    bar.setAccessibleName(f"{g.title}: {g.label}")
    colour = STATUS_COLOURS[g.status]
    bar.setStyleSheet(f"QProgressBar::chunk {{ background: {rgba(colour, 200)}; }}")
    label = QLabel(g.label)
    lay.addWidget(name)
    lay.addWidget(bar, 1)
    lay.addWidget(label)
    return w


class ResultView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.status_label = QLabel()
        f = self.status_label.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        f.setWeight(QFont.DemiBold)
        self.status_label.setFont(f)
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.meta_label = QLabel()
        self.meta_label.setStyleSheet("color: palette(placeholder-text);")

        self.sections = QVBoxLayout()
        self.details_button = QToolButton()
        self.details_button.setText("Technical details")
        self.details_button.setCheckable(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.details_button.setArrowType(Qt.RightArrow)
        self.details_button.setAccessibleName("Show technical details")
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setVisible(False)
        self.details.setFont(fixed_font())
        self.details.setMinimumHeight(160)
        self.details_button.toggled.connect(self._toggle_details)

        # Phase 2: copy or save the result shown.
        self.current: tuple[str, Result, str] | None = None
        self.copy_button = QToolButton()
        self.copy_button.setText("Copy")
        self.copy_button.setAccessibleName("Copy result as text")
        self.copy_button.setToolTip("Copy this result to the clipboard (Markdown)")
        self.copy_button.clicked.connect(self.copy_result)
        self.export_button = QToolButton()
        self.export_button.setText("Export…")
        self.export_button.setAccessibleName("Export result to a file")
        self.export_button.setToolTip("Save this result as Markdown, JSON or CSV")
        self.export_button.clicked.connect(self.export_dialog)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.export_button)

        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        inner_lay.addLayout(actions)
        inner_lay.addWidget(self.status_label)
        inner_lay.addWidget(self.meta_label)
        inner_lay.addLayout(self.sections)
        inner_lay.addWidget(self.details_button)
        inner_lay.addWidget(self.details)
        inner_lay.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.show_placeholder()

    def _toggle_details(self, on: bool) -> None:
        self.details.setVisible(on)
        self.details_button.setArrowType(Qt.DownArrow if on else Qt.RightArrow)

    def show_placeholder(self) -> None:
        _clear(self.sections)
        self.status_label.setText("Choose an operation and press Run.")
        self.status_label.setStyleSheet("")
        self.meta_label.setText("Read-only operations only look at your computer; they never change it.")
        self.details_button.setVisible(False)
        self.details.setVisible(False)
        self._set_current(None)

    def show_running(self, title: str, note: str = "") -> None:
        _clear(self.sections)
        self.status_label.setText(f"Running “{title}”…")
        self.status_label.setStyleSheet("")
        self.meta_label.setText(note)
        self.details_button.setVisible(False)
        self.details.setVisible(False)
        self._set_current(None)

    def show_result(self, title: str, result: Result, seconds: float | None = None) -> None:
        _clear(self.sections)
        colour = STATUS_COLOURS[result.status]
        self.status_label.setText(f"{STATUS_SYMBOLS[result.status]}  {result.summary}")
        self.status_label.setStyleSheet(
            f"QLabel {{ border-left: 6px solid {rgba(colour, 220)}; background: {rgba(colour, 30)}; padding: 8px; }}")
        self.status_label.setAccessibleName(f"{result.status.label}: {result.summary}")
        when = time.strftime("%H:%M:%S")
        took = f" · took {seconds:.1f} s" if seconds is not None else ""
        self.meta_label.setText(f"{title} · {result.status.label} · {when}{took}")
        for section in result.sections:
            if isinstance(section, Table):
                self.sections.addWidget(render_table(section))
            elif isinstance(section, KeyValue):
                self.sections.addWidget(render_kv(section))
            elif isinstance(section, Gauge):
                self.sections.addWidget(render_gauge(section))
        detail = result.technical or "(no technical details)"
        if result.raw_output:
            detail += "\n\n--- Output ---\n" + result.raw_output
        self.details.setPlainText(detail)
        self.details_button.setVisible(True)
        self.details_button.setChecked(False)
        self.details.setVisible(False)
        self._set_current((title, result, f"{time.strftime('%Y-%m-%d')} {when}"))

    # -- Phase 2: copy and export -------------------------------------------------

    def _set_current(self, current) -> None:
        self.current = current
        self.copy_button.setEnabled(current is not None)
        self.export_button.setEnabled(current is not None)

    def text(self, fmt: str = "markdown") -> str:
        if self.current is None:
            return ""
        title, result, when = self.current
        return render(fmt, title, result, when)

    def copy_result(self) -> None:
        if self.current is not None:
            QApplication.clipboard().setText(self.text("markdown"))

    def export_to(self, path: str, fmt: str | None = None) -> None:
        """Write the current result to `path`; the format comes from `fmt` or the file extension."""
        if fmt is None:
            ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
            fmt = {"md": "markdown", "json": "json", "csv": "csv"}.get(ext, "markdown")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(self.text(fmt))

    def export_dialog(self) -> None:
        if self.current is None:
            return
        filters = {"Markdown (*.md)": "markdown", "JSON (*.json)": "json", "CSV for spreadsheets (*.csv)": "csv"}
        safe = "".join(c if c.isalnum() else "-" for c in self.current[0]).strip("-").lower() or "result"
        path, chosen = QFileDialog.getSaveFileName(self, "Export result", safe + ".md", ";;".join(filters))
        if not path:
            return
        fmt = filters.get(chosen, "markdown")
        if "." not in path.rsplit("/", 1)[-1]:
            path += FORMATS[fmt]
        try:
            self.export_to(path, fmt)
        except OSError as exc:
            self.meta_label.setText(f"Could not save the file: {exc.strerror or exc}")
