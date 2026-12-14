"""Help › Get the phone app: QR code for the Android app, and what iPhone users do instead."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from .. import phone_app

IPHONE_TEXT = ("<b>iPhone:</b> there's no iPhone app yet. Save receipt photos to a folder that syncs to this "
               "laptop (for example Dropbox, OneDrive or iCloud Drive), then use <b>File › Add Folder…</b> "
               "and pick that folder.")


class PhoneAppDialog(QDialog):
    def __init__(self, data_dir: Path | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Get the phone app")
        lay = QVBoxLayout(self)
        url = phone_app.android_url(data_dir)
        head = QLabel("<b>Android:</b> scan this with your phone's camera to download <b>Igloo Receipts</b>. "
                      "Open the downloaded file and allow installs from your browser if Android asks."
                      if url else
                      "<b>Android:</b> the download link for Igloo Receipts hasn't been set up yet. "
                      "Ask whoever shared this app with you for the link.")
        head.setWordWrap(True)
        lay.addWidget(head)
        self.qr = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        if url:
            pm = QPixmap()
            pm.loadFromData(phone_app.qr_png(url))
            self.qr.setPixmap(pm)
            link = QLabel(f'<a href="{url}">{url}</a>', alignment=Qt.AlignmentFlag.AlignCenter)
            link.setOpenExternalLinks(True)
            link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            lay.addWidget(self.qr)
            lay.addWidget(link)
        tail = QLabel("Photos you take go to <b>Dropbox › Apps › Igloo Receipts</b> and appear here by themselves "
                      "once Dropbox has synced them to this laptop.<br><br>" + IPHONE_TEXT)
        tail.setWordWrap(True)
        lay.addWidget(tail)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(440)
