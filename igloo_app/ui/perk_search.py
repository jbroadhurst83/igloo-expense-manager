"""Search Perk's Project Name list (Perk's own search), pick one, use it on the receipt."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from . import worker
from .spinner import Spinner


class PerkSearchDialog(QDialog):
    """search(query) runs off the UI thread and returns [(option id, name)]; raises with a message on failure."""

    def __init__(self, label: str, search, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Search Perk: {label}")
        self.resize(520, 460)
        self.search_fn = search
        self.chosen: tuple[str, str] | None = None
        self.busy = False

        self.query = QLineEdit(placeholderText="Type part of the project, e.g. Shell or 1216")
        self.query.returnPressed.connect(self.run_search)
        self.b_search = QPushButton("Search", objectName="Primary")
        self.b_search.clicked.connect(self.run_search)
        top = QHBoxLayout()
        top.addWidget(self.query, 1)
        top.addWidget(self.b_search)

        self.spinner = Spinner(18)
        self.spinner.hide()
        self.info = QLabel(f"Searches Perk's full {label} list, the same as typing in Perk's own dropdown. "
                           "Nothing is changed in Perk.", objectName="Help")
        self.info.setWordWrap(True)
        status = QHBoxLayout()
        status.addWidget(self.spinner)
        status.addWidget(self.info, 1)

        self.results = QListWidget()
        self.results.setSpacing(4)
        self.results.itemDoubleClicked.connect(lambda _i: self.use())
        self.results.currentRowChanged.connect(lambda r: self.b_use.setEnabled(r >= 0 and not self.busy))
        self.b_use = QPushButton("Use this project", objectName="Primary")
        self.b_use.setEnabled(False)
        self.b_use.clicked.connect(self.use)
        self.b_cancel = cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.b_use)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(status)
        lay.addWidget(self.results, 1)
        lay.addLayout(bottom)

    def _set_busy(self, busy: bool, text: str) -> None:
        self.busy = busy
        for w in (self.query, self.b_search, self.results, self.b_cancel):
            w.setEnabled(not busy)
        self.b_use.setEnabled(not busy and self.results.currentRow() >= 0)
        (self.spinner.start if busy else self.spinner.stop)()
        self.info.setText(text)

    def run_search(self) -> None:
        q = self.query.text().strip()
        if not q or self.busy:
            return
        self.results.clear()
        self._set_busy(True, f"Searching Perk for “{q}”… (the first search can take a few seconds)")

        def done(rows):
            self._set_busy(False, f"{len(rows)} match(es) in Perk for “{q}”." if rows else
                           f"Nothing in Perk matches “{q}”. Try a shorter word or the project number.")
            for oid, name in rows:
                it = QListWidgetItem(name)
                it.setData(Qt.ItemDataRole.UserRole, oid)
                self.results.addItem(it)
            if rows:
                self.results.setCurrentRow(0)

        def failed(e):
            self._set_busy(False, f"Couldn't search Perk: {e}")

        worker.run(self.search_fn, q, on_done=done, on_failed=failed)

    def reject(self) -> None:
        # The search's browser holds Perk's browser profile until it finishes: let it finish (it can't
        # be stopped half way), so a later search or Save to Perk never finds the profile busy.
        if self.busy:
            self.info.setText("Still searching Perk… this window closes once the search has finished.")
            return
        super().reject()

    def use(self) -> None:
        it = self.results.currentItem()
        if it is None or self.busy:
            return
        self.chosen = (it.data(Qt.ItemDataRole.UserRole), it.text())
        self.accept()
