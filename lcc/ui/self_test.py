"""Phase 7: the Self-Test window. One press of “Self-Test” opens it and the test starts by
itself; at the end the report is shown with a big Copy button and is saved to a file.
The test is read-only (lcc.selftest.runner); it runs on a worker thread so the window stays live."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QVBoxLayout)

from lcc.selftest import runner
from lcc.selftest.report import PROBLEMS, redact

INTRO = ("Checks that everything in this app works on this computer, and times each check. "
         "It changes nothing. It usually takes a minute or two; checking for updates can take longer.")


class _Signals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(str, str, int, bool)  # report text, where it was saved (or why not), problems, stopped


class _SelfTestJob(QRunnable):
    def __init__(self, registry, service, gamepad_probe) -> None:
        super().__init__()
        self.registry, self.service, self.gamepad_probe = registry, service, gamepad_probe
        self.signals = _Signals()
        self.stop = False

    def run(self) -> None:
        try:
            report, text = runner.run_all(self.registry, self.service, self.service.context, self.gamepad_probe,
                                          self.signals.progress.emit, lambda: self.stop)
            problems, stopped = report.count(*PROBLEMS), report.stopped_early
        except Exception as exc:  # noqa: BLE001 - never crash the UI
            platform = getattr(self.service.context, "platform", None)
            text = redact(f"The self-test could not run: {type(exc).__name__}: {exc}",
                          runner.personal_values(platform))
            problems, stopped = 1, True
        if stopped:
            saved = "Not saved, because the self-test was stopped before the end."
        else:
            try:
                saved = f"Saved to {runner.save(text)}"
            except OSError as exc:
                saved = f"Could not save the report: {exc}"
        self.signals.finished.emit(text, saved, problems, stopped)


class SelfTestDialog(QDialog):
    def __init__(self, registry, service, gamepad_probe=None, parent=None, pool: QThreadPool | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Self-Test")
        self.setAccessibleName("Self-Test")
        self.setModal(True)
        self.resize(820, 640)
        self.report_text = ""
        self.is_finished = False

        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.status = QLabel("Starting…")
        self.status.setAccessibleName("Self-test progress")
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Self-test progress")
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("Self-test report")
        self.report.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.report.setPlaceholderText("The report appears here when the test has finished.")
        self.saved = QLabel()
        self.saved.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.saved.setWordWrap(True)

        self.copy_button = QPushButton("Copy report")
        self.copy_button.setAccessibleName("Copy the report")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_report)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.request_stop)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.saved, 1)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.copy_button)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.report, 1)
        layout.addLayout(buttons)

        self.job = _SelfTestJob(registry, service, gamepad_probe)
        self.job.signals.progress.connect(self._progress)
        self.job.signals.finished.connect(self._finished)
        (pool or QThreadPool.globalInstance()).start(self.job)

    def _progress(self, index: int, total: int, name: str) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(index)
        if name:
            self.status.setText(f"Checking {index + 1} of {total}: {name}")

    def _finished(self, text: str, saved: str, problems: int, stopped: bool) -> None:
        self.is_finished = True
        self.report_text = text
        self.report.setPlainText(text)
        self.saved.setText(saved)
        self.progress.setValue(self.progress.maximum())
        if stopped:
            self.status.setText("Stopped. The report covers the checks that ran.")
        elif problems:
            self.status.setText(f"Finished: {problems} problem(s) found. Copy the report to share it.")
        else:
            self.status.setText("Finished: everything that could be checked works. Copy the report to share it.")
        self.stop_button.setEnabled(False)
        self.copy_button.setEnabled(True)
        self.copy_button.setDefault(True)
        self.copy_button.setFocus()

    def copy_report(self) -> None:
        QGuiApplication.clipboard().setText(self.report_text)
        self.copy_button.setText("Copied ✓")

    def buttons(self) -> list:
        """For the gamepad: the buttons it may move between, left to right."""
        return [self.stop_button, self.close_button, self.copy_button]

    def request_stop(self) -> None:
        self.job.stop = True
        self.stop_button.setEnabled(False)
        self.status.setText("Stopping after the current check…")

    def reject(self) -> None:
        if not self.is_finished:
            self.request_stop()  # the worker stops after its current check
        super().reject()
