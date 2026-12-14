"""Tools › Uber receipts: where Uber emails come from, and a "Check now" button."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout,
)

from .. import outlook_mail
from . import uber_inbox
from .uber_inbox import UberInbox

HELP = (
    "Business trips and Uber Eats orders on your Uber for Business profile are imported as "
    "PDF receipts, with <b>Uber Business Account</b> picked as the card used. Personal trips "
    "are skipped. If an email doesn't say which profile was used, it's imported with a warning "
    "so you can check it.<br><br>"
    "<b>Outlook on the web:</b> set up the Power Automate flow from the setup guide once. It saves "
    "each Uber email into the Dropbox folder below, and this app picks them up.<br>"
    "<b>Any Outlook:</b> you can also drag a saved Uber email (.eml or .msg) onto the window."
)


class UberDialog(QDialog):
    def __init__(self, inbox: UberInbox, parent=None):
        super().__init__(parent)
        self.inbox = inbox
        self.setWindowTitle("Uber receipts")
        self.resize(620, 340)

        self.on = QCheckBox("Import Uber business receipts automatically")
        self.on.setChecked(inbox.enabled)
        folder = inbox.store.get(uber_inbox.PREF_FOLDER) or str(uber_inbox.default_folder() or "")
        self.folder = QLineEdit(folder, placeholderText=r"e.g. C:\Users\you\Dropbox\Uber receipts")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)

        has_outlook = outlook_mail.available()
        self.outlook = QCheckBox("Also check classic Outlook on this PC")
        self.outlook.setChecked(inbox.use_outlook and has_outlook)
        self.outlook.setEnabled(has_outlook)
        if not has_outlook:
            self.outlook.setToolTip("Classic Outlook isn't installed here (Outlook on the web uses the Dropbox folder).")
        self.days = QSpinBox(minimum=1, maximum=365, suffix=" days")
        self.days.setValue(inbox.days)
        self.days.setEnabled(has_outlook)

        form = QFormLayout()
        form.addRow("Dropbox folder for Uber emails", row)
        form.addRow("", self.outlook)
        form.addRow("Look back in Outlook", self.days)

        help_ = QLabel(HELP, objectName="Help", wordWrap=True)
        self.summary = QLabel(inbox.last_summary or "No Uber receipts checked yet this session.", objectName="Help",
                              wordWrap=True)

        check = QPushButton("Check now")
        check.clicked.connect(self._check)
        save = QPushButton("Save", objectName="Primary")
        save.clicked.connect(self._save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(check)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        lay = QVBoxLayout(self)
        lay.addWidget(self.on)
        lay.addLayout(form)
        lay.addWidget(help_)
        lay.addWidget(self.summary)
        lay.addStretch(1)
        lay.addLayout(buttons)

    def _browse(self) -> None:
        start = self.folder.text() or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Dropbox folder Power Automate saves Uber emails to", start)
        if d:
            self.folder.setText(d)

    def _apply(self) -> None:
        self.inbox.configure(self.on.isChecked(), self.folder.text().strip(), self.outlook.isChecked(),
                             self.days.value())

    def _save(self) -> None:
        self._apply()
        self.accept()

    def _check(self) -> None:
        self._apply()
        self.inbox.check_folder()
        if self.outlook.isChecked():
            self.inbox.check_outlook(manual=True)
        self.summary.setText(self.inbox.last_summary or "Checked. Nothing new.")
