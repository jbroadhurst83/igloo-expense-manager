"""Receipt preview: images and PDFs, with zoom, rotate and page navigation."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QImageReader, QPixmap, QTransform
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

try:
    from PySide6.QtPdf import QPdfDocument
except ImportError:  # pragma: no cover
    QPdfDocument = None


class ReceiptPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.path = ""
        self.zoom = 1.0
        self.rotation = 0
        self.page = 0
        self.pages = 1
        self._pdf = QPdfDocument(self) if QPdfDocument else None

        bar = QHBoxLayout()
        self.btn_out = QPushButton("−")
        self.btn_in = QPushButton("+")
        self.btn_fit = QPushButton("Fit")
        self.btn_rot = QPushButton("Rotate")
        self.btn_prev = QPushButton("‹")
        self.page_label = QLabel("")
        self.btn_next = QPushButton("›")
        self.btn_open = QPushButton("Open")
        self.btn_open.setToolTip("Open the original file")
        for b in (self.btn_out, self.btn_in, self.btn_fit, self.btn_rot):
            bar.addWidget(b)
        bar.addStretch(1)
        for b in (self.btn_prev, self.page_label, self.btn_next):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.btn_open)

        self.image = QLabel("Select a receipt to preview it", alignment=Qt.AlignmentFlag.AlignCenter)
        self.image.setObjectName("PreviewCanvas")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.image)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addLayout(bar)
        lay.addWidget(self.scroll, 1)

        self.btn_in.clicked.connect(lambda: self._zoom(1.25))
        self.btn_out.clicked.connect(lambda: self._zoom(0.8))
        self.btn_fit.clicked.connect(self._fit)
        self.btn_rot.clicked.connect(self._rotate)
        self.btn_prev.clicked.connect(lambda: self._page(-1))
        self.btn_next.clicked.connect(lambda: self._page(1))
        self.btn_open.clicked.connect(lambda: self.path and QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)))
        self.show_file("")

    # -- public ---------------------------------------------------------------
    def show_file(self, path: str, rotation: int = 0) -> None:
        self.path, self.rotation, self.page, self.zoom = path, rotation, 0, 1.0
        self.pages = 1
        is_pdf = path.lower().endswith(".pdf")
        if is_pdf and self._pdf is not None:
            self._pdf.load(path)
            self.pages = max(1, self._pdf.pageCount())
        for b in (self.btn_prev, self.btn_next):
            b.setVisible(is_pdf and self.pages > 1)
        self.page_label.setVisible(is_pdf and self.pages > 1)
        for b in (self.btn_in, self.btn_out, self.btn_fit, self.btn_rot, self.btn_open):
            b.setEnabled(bool(path))
        self._render()

    # -- internals ------------------------------------------------------------
    def _base_image(self) -> QImage | None:
        if not self.path or not os.path.exists(self.path):
            return None
        if self.path.lower().endswith(".pdf"):
            if self._pdf is None:
                return None
            size = self._pdf.pagePointSize(self.page)
            scale = 2.0
            return self._pdf.render(self.page, QSize(int(size.width() * scale), int(size.height() * scale)))
        reader = QImageReader(self.path)
        reader.setAutoTransform(True)   # honour the camera's orientation tag (phone photos)
        img = reader.read()
        return None if img.isNull() else img

    def _render(self) -> None:
        img = self._base_image()
        if img is None:
            self.image.setPixmap(QPixmap())
            self.image.setText("Preview not available for this file. Use ‘Open’ to view it."
                               if self.path else "Select a receipt to preview it")
            return
        # Receipts are portrait: stand a landscape picture up, then apply the user's own Rotate clicks.
        turn = ((90 if img.width() > img.height() else 0) + self.rotation) % 360
        if turn:
            img = img.transformed(QTransform().rotate(turn))
        avail = self.scroll.viewport().size()
        fit = min(avail.width() / max(1, img.width()), avail.height() / max(1, img.height()))
        w = max(50, int(img.width() * fit * self.zoom))
        pm = QPixmap.fromImage(img).scaledToWidth(w, Qt.TransformationMode.SmoothTransformation)
        self.image.setPixmap(pm)
        self.page_label.setText(f"{self.page + 1} / {self.pages}")

    def _zoom(self, f: float) -> None:
        self.zoom = min(6.0, max(0.2, self.zoom * f))
        self._render()

    def _fit(self) -> None:
        self.zoom = 1.0
        self._render()

    def _rotate(self) -> None:
        self.rotation = (self.rotation + 90) % 360
        self._render()

    def _page(self, d: int) -> None:
        self.page = min(self.pages - 1, max(0, self.page + d))
        self._render()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        if self.path:
            self._render()
