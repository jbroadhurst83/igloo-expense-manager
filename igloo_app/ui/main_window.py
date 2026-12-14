"""Main window: receipt queue | preview | expense details, with a summary toolbar."""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QPointF, QRect, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPen, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
    QMessageBox, QPushButton, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from igloo_perk.config import logs_dir

from ..company import CompanyConfig
from ..models import ExpenseItem, FormOptions, Option, Participant, Stage, sha256_file
from ..service import RECEIPT_TYPES, PerkService
from .. import phone_inbox, projects, uber_mail
from ..store import UNCONFIRMED, Store
from ..validation import validate
from ..workflow import DuplicateReceipt, Workflow
from . import theme, worker
from .dialogs import FieldPicker, apply_values
from .form import ExpenseForm
from .preview import ReceiptPreview
from .projects_dialog import MOVE_KEY, ProjectsDialog
from .perk_search import PerkSearchDialog, project_number
from .spinner import FRAME_MS, BusyBar, paint_spinner
from .uber_dialog import UberDialog
from .uber_inbox import UberInbox

NO_PHONE_REMINDER_KEY = "no_phone_app_reminder"   # user said they don't use the Android app

log = logging.getLogger(__name__)

STAGE_TEXT = {
    Stage.IMPORTED: "Not sent",
    Stage.UPLOAD_REQUESTED: "Uploading…",
    Stage.RECEIPT_UPLOADED: "Perk is reading",
    Stage.READ_BY_PERK: "Draft",            # Perk has read it; details are showing
    Stage.FIELDS_SAVED: "Draft",            # fields saved, participants still to confirm
    Stage.PARTICIPANTS_SAVED: "Saved",      # drawn as a green tick

    Stage.SUBMITTED: "Submitted",
    Stage.AMBIGUOUS: "Check in Perk",
    Stage.ERROR: "Error",
}
COLS = ["", "Receipt", "Amount", "Project", "Status"]
RECENT_FOR_OPTIONS = 10   # recent Perk expenses whose dropdown lists are joined on refresh
SUBTITLE = Qt.ItemDataRole.UserRole + 1
SAVED = Qt.ItemDataRole.UserRole + 2   # status cell: Perk confirmed the latest details -> green tick
BUSY = Qt.ItemDataRole.UserRole + 3    # status cell: "active" (Perk working on it now) or "queued"

# Perk actions: what the bottom bar says while they run, and what the receipt being worked on shows.
BUSY_TEXT = {
    "Read Receipts": ("Perk is reading your receipts", "Reading…"),
    "Save to Perk": ("Saving to Perk", "Saving…"),
    "Submit": ("Submitting to Perk", "Submitting…"),
}


def is_saved(it: ExpenseItem) -> bool:
    """Perk has confirmed every field and participant, and nothing was changed since."""
    return it.stage == Stage.PARTICIPANTS_SAVED and not it.dirty and not it.last_error


def hidden_from_list(it: ExpenseItem) -> bool:
    """Submitted receipts leave the main list (their file is in the Submitted folder). One whose
    file couldn't be moved stays, with the error, so it isn't lost track of."""
    return it.stage == Stage.SUBMITTED and not it.last_error


def draw_tick_box(painter, center, state: str, hover: bool = False, n: int = 18) -> None:
    """Our tick box: state is "on", "off" or "some" (a dash: only some receipts ticked)."""
    box = QRectF(center.x() - n / 2 + 1, center.y() - n / 2 + 1, n - 1, n - 1)
    filled = state in ("on", "some")
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(theme.BLUE if filled or hover else "#aab2bb"), 1.5))
    painter.setBrush(QColor(theme.BLUE if filled else "white"))
    painter.drawRoundedRect(box, 4, 4)
    pen = QPen(QColor("white"), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    x, y = box.left(), box.top()
    if state == "on":
        painter.drawPolyline([QPointF(x + n * 0.26, y + n * 0.52), QPointF(x + n * 0.43, y + n * 0.68),
                              QPointF(x + n * 0.74, y + n * 0.34)])
    elif state == "some":
        painter.drawLine(QPointF(x + n * 0.27, y + n * 0.5), QPointF(x + n * 0.71, y + n * 0.5))
    painter.restore()


class TickHeader(QHeaderView):
    """Column header whose first section is a 'tick all / untick all' box."""

    def __init__(self, on_toggle, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.state = "off"
        self._on_toggle = on_toggle
        self.setSectionsClickable(True)
        self.sectionClicked.connect(lambda i: i == 0 and self._on_toggle())
        self.setToolTip("")

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.viewport().update()

    def paintSection(self, painter, rect, logical):  # noqa: N802
        super().paintSection(painter, rect, logical)
        if logical == 0:
            draw_tick_box(painter, rect.center(), self.state)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            on_box = self.logicalIndexAt(e.pos()) == 0
            self.setToolTip(("Untick all" if self.state == "on" else "Tick all") if on_box else "")
        return super().event(e)


class TickCell(QStyledItemDelegate):
    """Our own tick box, centred in its column, so the platform style can never clip it."""
    SIZE = 18

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        opt.text = ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        on = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked.value or \
            index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        draw_tick_box(painter, option.rect.center(), "on" if on else "off", hover, self.SIZE)

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton \
                and option.rect.contains(event.position().toPoint()):
            cur = model.data(index, Qt.ItemDataRole.CheckStateRole)
            on = cur in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
            model.setData(index, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
            return True
        return super().editorEvent(event, model, option, index)


class ReceiptCell(QStyledItemDelegate):
    """Two lines in one cell: merchant on top, file name underneath in grey. Both elide to fit."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        title, sub = opt.text, index.data(SUBTITLE) or ""
        if not title:
            title, sub = sub, ""
        opt.text = ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        r = option.rect.adjusted(10, 0, -8, 0)
        painter.save()
        f = QFont(opt.font)
        fm = QFontMetrics(f)
        if sub:
            small = QFont(f)
            small.setPointSizeF(f.pointSizeF() * 0.85)
            sfm = QFontMetrics(small)
            top = r.top() + (r.height() - fm.height() - sfm.height()) // 2
            painter.setPen(QColor(theme.INK))
            painter.setFont(f)
            painter.drawText(QRect(r.left(), top, r.width(), fm.height()), Qt.AlignmentFlag.AlignLeft,
                             fm.elidedText(title, Qt.TextElideMode.ElideRight, r.width()))
            painter.setPen(QColor(theme.MUTED))
            painter.setFont(small)
            painter.drawText(QRect(r.left(), top + fm.height(), r.width(), sfm.height()), Qt.AlignmentFlag.AlignLeft,
                             sfm.elidedText(sub, Qt.TextElideMode.ElideMiddle, r.width()))
        else:
            painter.setPen(QColor(theme.INK))
            painter.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             fm.elidedText(title, Qt.TextElideMode.ElideMiddle, r.width()))
        painter.restore()


class StatusCell(QStyledItemDelegate):
    """Status text, or a green tick once Perk has saved the receipt's details."""

    def paint(self, painter, option, index):
        if index.data(BUSY) == "active":   # spinning ring + "Reading…"
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            text = opt.text
            opt.text = ""
            opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
            r = option.rect
            n = 16
            paint_spinner(painter, QRectF(r.left() + 8, r.center().y() - n / 2 + 1, n, n), width=2.2)
            painter.save()
            painter.setPen(QColor(theme.BLUE))
            painter.drawText(r.adjusted(8 + n + 6, 0, -4, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            painter.restore()
            return
        if not index.data(SAVED):
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        n = 20
        r = option.rect
        box = QRectF(r.left() + 10, r.center().y() - n / 2 + 1, n, n)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.OK))
        painter.drawEllipse(box)
        pen = QPen(QColor("white"), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        x, y = box.left(), box.top()
        painter.drawPolyline([QPointF(x + n * 0.28, y + n * 0.52), QPointF(x + n * 0.44, y + n * 0.67),
                              QPointF(x + n * 0.73, y + n * 0.36)])
        painter.restore()

    def sizeHint(self, option, index):
        sh = super().sizeHint(option, index)
        if index.data(BUSY) == "active":
            sh.setWidth(sh.width() + 30)
        if index.data(SAVED):
            sh.setWidth(max(sh.width(), 44))
        return sh


def short_date(iso: str) -> str:
    import datetime as dt
    try:
        return dt.date.fromisoformat(iso).strftime("%d %b").lstrip("0")
    except ValueError:
        return ""


class MainWindow(QMainWindow):
    def __init__(self, service: PerkService, store: Store, cfg: CompanyConfig, me: Participant,
                 user_label: str, on_sign_out, participants_writer=None, tag_searcher=None):
        super().__init__()
        self.svc, self.store, self.cfg, self.me = service, store, cfg, me
        self.on_sign_out = on_sign_out
        self.wf = Workflow(service, store, cfg, me=me, participants_writer=participants_writer)
        loaded = store.load_items()
        self.items: list[ExpenseItem] = [it for it in loaded if not hidden_from_list(it)]
        self.submitted: list[ExpenseItem] = [it for it in loaded if hidden_from_list(it)]   # kept, not shown
        self.tag_searcher = tag_searcher   # Perk's dropdown search on the web form (read-only)
        self.fo: FormOptions | None = self._with_web_tags(store.cached_form_options())
        self.projects = store.load_projects()
        self.busy = False
        self._progress: dict[str, str] = {}   # item id -> "active" / "queued" while a Perk action runs
        self._busy_label = ""
        self.setWindowTitle("Igloo Expense Manager")
        self.resize(1440, 880)
        self.setAcceptDrops(True)
        self.user_label = user_label
        self.setWindowIcon(theme.app_icon())
        self._build_menu(user_label)
        self._build_body()
        self._refresh_table()
        self.form.set_options(self.fo)
        self.form.set_projects(self.projects)
        self.refresh_options()
        self._init_phone_inbox()
        self._init_uber()

    # ------------------------------------------------------------------ layout
    def _build_menu(self, user_label: str) -> None:
        mb = self.menuBar()
        f = mb.addMenu("&File")
        for text, fn in (("Import a Receipt…", self.import_files), ("Add Folder…", self.import_folder),
                         ("Upload history", self.show_history)):
            a = QAction(text, self)
            a.triggered.connect(fn)
            f.addAction(a)
        # Where receipts are filed: <folder>/<project>/ and <folder>/<project>/Submitted/.
        self.folders_menu = f.addMenu("Open receipts folder")
        self.folders_menu.aboutToShow.connect(self._fill_folders_menu)
        f.addSeparator()
        a = QAction("Quit", self)
        a.triggered.connect(self.close)
        f.addAction(a)
        e = mb.addMenu("&Edit")
        for text, fn, keys in (("Select all receipts", self.select_all, "Ctrl+A"),
                               ("Deselect all receipts", self.deselect_all, "Ctrl+Shift+A")):
            a = QAction(text, self)
            a.setShortcut(keys)
            a.triggered.connect(fn)
            e.addAction(a)
        t = mb.addMenu("&Tools")
        for text, fn in (("Projects (travel dates)…", self.edit_projects),
                         ("Uber receipts…", self.uber_settings),
                         ("Refresh Perk dropdowns", lambda: self.refresh_options(manual=True)),
                         ("Search Perk projects…", self.search_perk_projects),
                         ("Connection diagnostics", self.diagnostics)):
            a = QAction(text, self)
            a.triggered.connect(fn)
            t.addAction(a)
        h = mb.addMenu("&Help")
        a = QAction("Get the phone app…", self)
        a.triggered.connect(self.show_phone_app)
        h.addAction(a)
        acct = mb.addMenu(user_label)
        a = QAction("Sign out / switch account", self)
        a.triggered.connect(self.sign_out)
        acct.addAction(a)

    def _panel(self, inner: QWidget, title: str) -> QFrame:
        fr = QFrame(objectName="Panel")
        lay = QVBoxLayout(fr)
        lay.setContentsMargins(0, 8, 0, 0)
        hdr = QLabel(title, objectName="Section")
        hdr.setContentsMargins(14, 4, 14, 4)
        lay.addWidget(hdr)
        lay.addWidget(inner, 1)
        return fr

    def _build_body(self) -> None:
        # Left: queue
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 0, 8, 8)
        btns = QHBoxLayout()
        self.b_imp = QPushButton("Import a Receipt", objectName="Primary")
        self.b_imp.clicked.connect(self.import_files)
        self.b_dir = QPushButton("Add Folder")
        self.b_dir.clicked.connect(self.import_folder)
        self.b_rm = QPushButton("Remove")
        self.b_rm.clicked.connect(self.remove_selected)
        for b in (self.b_imp, self.b_dir, self.b_rm):
            btns.addWidget(b)
        ll.addLayout(btns)
        self.model = QStandardItemModel(0, len(COLS))
        self.model.setHorizontalHeaderLabels(COLS)
        self.table = QTableView()
        self.table.setHorizontalHeader(TickHeader(self.toggle_all, self.table))
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)   # long file names: "20250123…046.jpg"
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)          # no dotted focus box on a cell
        self.table.verticalHeader().setDefaultSectionSize(50)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        hh = self.table.horizontalHeader()
        hh.setMinimumSectionSize(30)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # Tick box fixed; Receipt and Merchant share the spare width; the short columns fit their text.
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.resizeSection(0, 44)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setItemDelegateForColumn(0, TickCell(self.table))
        self.table.setItemDelegateForColumn(1, ReceiptCell(self.table))
        self.table.setItemDelegateForColumn(2, ReceiptCell(self.table))   # amount, date underneath
        self.table.setItemDelegateForColumn(4, StatusCell(self.table))    # Draft / green tick
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _: self._select(cur.row()))
        self.model.itemChanged.connect(self._check_changed)
        ll.addWidget(self.table, 1)
        hint = QLabel("Drag receipts, Uber emails (.eml, .msg) or a folder here. PDF, JPG, PNG, HEIC, WEBP up to 10 MB.", objectName="Help")
        hint.setWordWrap(True)
        ll.addWidget(hint)

        self.preview = ReceiptPreview()
        self.form = ExpenseForm(self.cfg, lambda: self.store)
        self.form.changed.connect(self._item_edited)
        self.form.project_picked.connect(self._project_picked)
        self.form.search_projects.connect(lambda: self.search_perk_projects(only_current=True))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._panel(left, "Receipts"))
        split.addWidget(self._panel(self.preview, "Preview"))
        split.addWidget(self._panel(self.form, "Expense details"))
        # The receipt list keeps enough room to read; the preview gives way first on small screens.
        left.setMinimumWidth(470)
        self.form.setMinimumWidth(320)
        self.preview.setMinimumWidth(220)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 2)
        split.setSizes([560, 420, 440])

        # Bottom toolbar
        bar = QFrame(objectName="Toolbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        self.summary = QLabel("")
        self.summary.setMinimumWidth(0)   # long totals mustn't force the window wider than the screen
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bl.addWidget(self.summary, 1)
        self.busybar = BusyBar()   # replaces the totals while Perk is working
        bl.addWidget(self.busybar, 1)
        self._row_anim = QTimer(self)   # turns the spinner in the receipt being worked on
        self._row_anim.setInterval(FRAME_MS)
        self._row_anim.timeout.connect(self.table.viewport().update)
        self.b_bulk = QPushButton("Bulk edit…")
        self.b_bulk.clicked.connect(self.bulk_edit)
        self.b_projects = QPushButton("Projects…")
        self.b_projects.setToolTip("Your trips: name and travel dates. Receipts in those dates are assigned automatically.")
        self.b_projects.clicked.connect(self.edit_projects)
        self.b_read = QPushButton("Read Receipts", objectName="Primary")
        self.b_read.setToolTip("Upload receipts. Perk creates a draft for each and reads the details.")
        self.b_read.clicked.connect(self.send_to_perk)
        self.b_save = QPushButton("Save to Perk", objectName="Primary")
        self.b_save.setToolTip("Save your reviewed fields and participants to the Perk drafts.")
        self.b_save.clicked.connect(self.save_to_perk)
        self.b_submit = QPushButton("Submit for approval…", objectName="Submit")   # green: the final step
        self.b_submit.clicked.connect(self.submit)
        for b in (self.b_projects, self.b_bulk, self.b_read, self.b_save, self.b_submit):
            bl.addWidget(b)

        # Brand bar: Igloo mark + product name, signed-in user on the right.
        brand = QFrame(objectName="Brand")
        brl = QHBoxLayout(brand)
        brl.setContentsMargins(14, 4, 18, 4)
        mark = QLabel()
        mark.setPixmap(theme.logo_pixmap(46))
        brl.addWidget(mark)
        brl.addSpacing(8)
        brl.addWidget(QLabel("Expense Manager", objectName="BrandTitle"))
        brl.addStretch(1)
        brl.addWidget(QLabel(self.user_label, objectName="BrandUser"))

        page = QWidget(objectName="Page")
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(brand)
        body = QWidget()
        pl = QVBoxLayout(body)
        pl.setContentsMargins(10, 10, 10, 0)
        root.addWidget(body, 1)
        pl.addWidget(split, 1)
        pl.addWidget(bar)
        self.setCentralWidget(page)
        self.status = self.statusBar()

    # ------------------------------------------------------------------ table
    def _refresh_table(self, keep_row: int | None = None) -> None:
        self._filling = True
        checked = {it.id for it in self.checked_items()} if self.model.rowCount() else set()
        self.model.setRowCount(0)
        for it in self.items:
            chk = QStandardItem()
            chk.setCheckable(True)
            chk.setCheckState(Qt.CheckState.Checked if it.id in checked else Qt.CheckState.Unchecked)
            errs = validate(it, self.fo, self.cfg) if it.stage.in_perk else []
            st = self._status_cell(it, errs)
            row = [chk, self._receipt_cell(it), self._amount_cell(it),
                   QStandardItem(self._project_name(it.project_id)), st]
            for c in row[1:]:
                c.setEditable(False)
            row[0].setData(it.id, Qt.ItemDataRole.UserRole)
            self.model.appendRow(row)
        self._filling = False
        # Project column only once a receipt has a project, so it doesn't eat space for nothing.
        self.table.setColumnHidden(3, not any(it.project_id for it in self.items))
        hh = self.table.horizontalHeader()   # long trip names elide rather than squeeze the receipt column
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(3, min(max(self.table.sizeHintForColumn(3), 80), 140))
        if keep_row is not None and 0 <= keep_row < len(self.items):
            self.table.selectRow(keep_row)
        self._update_summary()

    def _status_cell(self, it: ExpenseItem, errs: list[str] | None = None) -> QStandardItem:
        """Draft / green tick / other stage text, coloured, with the details in the tooltip."""
        busy = self._progress.get(it.id)
        if busy:   # Perk is working on it (or it's next in line)
            st = QStandardItem(BUSY_TEXT.get(self._busy_label, ("", "Working…"))[1] if busy == "active" else "Waiting…")
            st.setData(busy, BUSY)
            st.setForeground(QColor(theme.BLUE if busy == "active" else theme.MUTED))
            st.setToolTip("Perk is working on this receipt" if busy == "active" else "Waiting its turn")
            return st
        if errs is None:
            errs = validate(it, self.fo, self.cfg) if it.stage.in_perk else []
        saved = is_saved(it)
        status = STAGE_TEXT.get(it.stage, it.stage.value)
        if it.stage == Stage.PARTICIPANTS_SAVED and not saved:
            status = "Draft"   # changed since the last save (or not fully confirmed): save again
        st = QStandardItem("" if saved else status)
        st.setData(saved, SAVED)
        tip = {"Draft": "Draft in Perk. Check the details, then Save to Perk.",
               "Saved": "Saved to Perk. Ready to submit."}.get(status, status)
        if it.dirty and it.stage in (Stage.FIELDS_SAVED, Stage.PARTICIPANTS_SAVED):
            tip = "Changed since it was saved. Save to Perk again."
        st.setToolTip(it.last_error or "; ".join(it.perk_warnings) or tip)
        colour = theme.OK if saved or it.stage == Stage.SUBMITTED else (
            theme.ERROR if it.stage in (Stage.ERROR, Stage.AMBIGUOUS) or it.last_error else (
                theme.WARN if errs or it.perk_warnings else (theme.INK if status == "Draft" else theme.MUTED)))
        st.setForeground(QColor(colour))
        return st

    @staticmethod
    def _receipt_cell(it: ExpenseItem) -> QStandardItem:
        cell = QStandardItem(it.merchant or it.file_name)
        cell.setData(it.file_name if it.merchant else "", SUBTITLE)
        cell.setToolTip(f"{it.merchant}\n{it.path}" if it.merchant else it.path)
        return cell

    @staticmethod
    def _amount_cell(it: ExpenseItem) -> QStandardItem:
        cell = QStandardItem(f"{it.total_amount:,.2f} {it.currency}" if it.total_amount else "")
        cell.setData(short_date(it.expense_date), SUBTITLE)
        return cell

    def _project_name(self, pid: str) -> str:
        return next((p.name for p in self.projects if p.id == pid), "") if pid else ""

    def _check_changed(self, _item) -> None:
        if not getattr(self, "_filling", False):
            self._update_summary()

    def set_all_checked(self, on: bool) -> None:
        """Tick (or untick) every receipt in the list."""
        if self.busy:
            return
        self._filling = True   # one summary update at the end, not one per row
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for r in range(self.model.rowCount()):
            self.model.item(r, 0).setCheckState(state)
        self._filling = False
        self._update_summary()

    def select_all(self) -> None:
        self.set_all_checked(True)

    def deselect_all(self) -> None:
        self.set_all_checked(False)

    def toggle_all(self) -> None:
        """Header tick box: tick all, or untick all once every receipt is ticked."""
        self.set_all_checked(self.table.horizontalHeader().state != "on")

    def checked_items(self) -> list[ExpenseItem]:
        ids = {self.model.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.model.rowCount())
               if self.model.item(r, 0).checkState() == Qt.CheckState.Checked}
        return [it for it in self.items if it.id in ids]

    def target_items(self) -> list[ExpenseItem]:
        """Ticked receipts, or the one currently shown."""
        chosen = self.checked_items()
        if chosen:
            return chosen
        r = self.table.currentIndex().row()
        return [self.items[r]] if 0 <= r < len(self.items) else []

    def _select(self, row: int) -> None:
        it = self.items[row] if 0 <= row < len(self.items) else None
        self.preview.show_file(it.path if it else "", it.rotation if it else 0)
        self.form.load(it)

    def _item_edited(self, it: ExpenseItem) -> None:
        self.store.save_item(it)
        self._update_cells(it)
        self._update_status(it)   # an edit after saving turns the green tick back into Draft
        self._update_summary()

    def _update_cells(self, it: ExpenseItem) -> None:
        """Redraw one receipt's merchant / file name and amount / date cells in place."""
        if it not in self.items:
            return
        r = self.items.index(it)
        cell = self._receipt_cell(it)
        self.model.item(r, 1).setText(cell.text())
        self.model.item(r, 1).setData(cell.data(SUBTITLE), SUBTITLE)
        cell = self._amount_cell(it)
        self.model.item(r, 2).setText(cell.text())
        self.model.item(r, 2).setData(cell.data(SUBTITLE), SUBTITLE)

    def _update_status(self, it: ExpenseItem) -> None:
        """Redraw one receipt's status cell in place."""
        if it not in self.items:
            return
        r = self.items.index(it)
        cur = self.model.item(r, 4)
        if cur is None:
            return
        st = self._status_cell(it)
        cur.setText(st.text())
        cur.setData(st.data(SAVED), SAVED)
        cur.setData(st.data(BUSY), BUSY)
        cur.setToolTip(st.toolTip())
        cur.setForeground(st.foreground())
        self.table.resizeColumnToContents(4)

    def _update_summary(self) -> None:
        totals = defaultdict(float)
        ok = attention = 0
        for it in self.items:
            if it.total_amount:
                totals[it.currency or "?"] += it.total_amount
            if it.stage.in_perk and not validate(it, self.fo, self.cfg) and not it.last_error:
                ok += 1
            elif it.stage.in_perk or it.stage == Stage.ERROR:
                attention += 1
        money = "   ".join(f"{c} {v:,.2f}" for c, v in sorted(totals.items())) or "—"
        n_checked = len(self.checked_items())
        hdr = self.table.horizontalHeader()
        if isinstance(hdr, TickHeader):
            hdr.set_state("off" if not n_checked else ("on" if n_checked == len(self.items) else "some"))
        self.summary.setText(
            f"<b>{len(self.items)}</b> receipts · {n_checked} ticked · totals: {money} · "
            f"<span style='color:{theme.OK}'>{ok} valid</span> · "
            f"<span style='color:{theme.WARN}'>{attention} need attention</span>")

    # ------------------------------------------------------------------ import
    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls()])

    def import_files(self) -> None:
        exts = " ".join("*" + x for x in [*RECEIPT_TYPES, *uber_mail.MAIL_TYPES])
        paths, _ = QFileDialog.getOpenFileNames(self, "Import a Receipt", str(Path.home()),
                                                f"Receipts and Uber emails ({exts})")
        self.add_paths(paths)

    def import_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Import a folder of receipts", str(Path.home()))
        if d:
            self.add_paths([d])

    # ------------------------------------------------------------------ receipts folders
    def receipt_folders(self) -> list[Path]:
        """Folders receipts are filed under (project and Submitted subfolders live inside):
        the phone folder first, then the rest by how many receipts each holds."""
        count: dict[Path, int] = {}
        for it in self.items + self.submitted:
            base = Path(it.base_dir or os.path.dirname(it.path))
            if base.is_dir():
                count[base] = count.get(base, 0) + 1
        out = sorted(count, key=lambda b: (-count[b], str(b).lower()))
        if self.phone_folder and self.phone_folder.is_dir():
            out = [self.phone_folder] + [b for b in out if b != self.phone_folder]
        return out

    def _fill_folders_menu(self) -> None:
        m = self.folders_menu
        m.clear()
        folders = self.receipt_folders()
        for d in folders:
            label = f"Phone receipts ({d})" if d == self.phone_folder else str(d)
            a = m.addAction(label)
            a.triggered.connect(lambda _c=False, d=d: self.open_folder(d))
        if not folders:
            a = m.addAction("No receipts yet")
            a.setEnabled(False)
        cur = self.form.item
        if cur and os.path.isdir(os.path.dirname(cur.path)):
            m.addSeparator()
            a = m.addAction("Folder of the selected receipt")
            a.triggered.connect(lambda _c=False, d=Path(os.path.dirname(cur.path)): self.open_folder(d))

    def open_folder(self, folder: Path) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.notify(f"Couldn't open {folder}.", "Open receipts folder")

    # ------------------------------------------------------------------ phone receipts (Dropbox)
    def _init_phone_inbox(self) -> None:
        self.phone_folder: Path | None = None
        self._unreadable: set[str] = set()   # files a phone-folder scan couldn't read yet
        self._phone_watch = QFileSystemWatcher(self)
        self._phone_watch.directoryChanged.connect(lambda _: QTimer.singleShot(
            (phone_inbox.SETTLE_SECONDS + 1) * 1000, self.check_phone_folder))
        self._phone_timer = QTimer(self)
        self._phone_timer.setInterval(30_000)   # also catches files that were still settling
        self._phone_timer.timeout.connect(self.check_phone_folder)
        self._phone_timer.start()
        self._find_phone_folder()
        QTimer.singleShot(0, self.check_phone_folder)
        QTimer.singleShot(1500, self._say_if_no_phone_folder)

    def _find_phone_folder(self) -> None:
        """Dropbox\\Apps\\Igloo Receipts, found through Dropbox's own settings. Re-run while missing:
        it appears after the phone's first upload syncs, and can be offline for a while."""
        found = phone_inbox.default_folder()
        if found != self.phone_folder:
            self.phone_folder = found
            self._watch_phone_folder()

    def _watch_phone_folder(self) -> None:
        if self._phone_watch.directories():
            self._phone_watch.removePaths(self._phone_watch.directories())
        if self.phone_folder:
            self._phone_watch.addPath(str(self.phone_folder))

    def _say_if_no_phone_folder(self) -> None:
        """Once per start: say plainly why phone receipts won't arrive (the app keeps looking)."""
        if self.phone_folder or self.store.get(NO_PHONE_REMINDER_KEY):
            return
        if not phone_inbox.dropbox_roots():
            text = ("Receipts from the Igloo Receipts phone app can't come in yet: Dropbox isn't set up on "
                    "this computer.\n\nInstall the Dropbox desktop app and sign in with the same Dropbox "
                    "account as the phone app. Receipts then appear here automatically.")
        else:
            text = (f"Receipts from the Igloo Receipts phone app can't come in yet: Dropbox › Apps › "
                    f"{phone_inbox.DEFAULT_APP_NAME} isn't on this computer.\n\nIt appears once the phone app "
                    "has uploaded its first receipt and Dropbox has synced. Check the phone app is signed in to "
                    "the same Dropbox account as this computer. The app keeps looking and picks receipts up "
                    "automatically.")
        if self._phone_notice(text):
            self.store.put(NO_PHONE_REMINDER_KEY, True)

    def _phone_notice(self, text: str) -> bool:
        """The pop-up above. True if the user said they don't use the Android app (iPhone users add a folder)."""
        self.status.clearMessage()
        box = QMessageBox(QMessageBox.Icon.Information, "Phone receipts",
                          text + "\n\nOn an iPhone? There's no iPhone app yet: use File › Add Folder for a folder "
                          "your photos sync to.", parent=self)
        box.addButton(QMessageBox.StandardButton.Ok)
        stop = box.addButton("I don't use the Android app", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is stop

    def check_phone_folder(self) -> None:
        if not self.phone_folder or not self.phone_folder.is_dir():
            self._find_phone_folder()
        if not self.phone_folder or self.busy:
            return
        if self.phone_folder.is_dir():   # folder offline (Dropbox not running): don't treat files as deleted
            self._drop_deleted_phone_receipts()
        seen = set(self.store.get(phone_inbox.PREF_SEEN, []) or [])
        new = phone_inbox.scan(self.phone_folder, seen, RECEIPT_TYPES)
        if not new:
            return
        self._unreadable.clear()
        added = self.add_paths([str(p) for p, _ in new], source="your phone")
        # A file that couldn't be read yet (still downloading, locked) is tried again next scan.
        seen.update(k for p, k in new if str(p) not in self._unreadable)
        self.store.put(phone_inbox.PREF_SEEN, sorted(seen))
        if added:
            log.info("Imported %d receipt(s) from the phone folder", added)

    # ------------------------------------------------------------------ Uber receipts (emails)
    def _init_uber(self) -> None:
        self.uber = UberInbox(
            self.store, self.cfg.uber, self.store.path.parent / "uber-receipts", self.add_paths,
            lambda msg: self.status.showMessage(msg, 10000),
            lambda: {it.source_key for it in self.items + self.submitted if it.source_key}, self,
            base_dir=self._uber_base)
        self.uber.start()
        self._rehome_uber_receipts()

    def _uber_base(self) -> Path | None:
        """Where Uber receipts get their project folders: next to the phone receipts (Dropbox › Apps ›
        Igloo Receipts › <project>), or else the Dropbox folder the Uber emails arrive in."""
        if self.phone_folder and self.phone_folder.is_dir():
            return self.phone_folder
        if self.uber.folder and self.uber.folder.is_dir():
            return self.uber.folder
        return None

    def _rehome_uber_receipts(self) -> None:
        """Uber receipts imported before they had a project base (their PDFs sat in the app's own data
        folder) move to the shared one, and into their project's folder if they already have a project."""
        base = self._uber_base()
        if not base:
            return
        for it in self.items:
            if not it.source_key or it.stage == Stage.SUBMITTED or not phone_inbox.is_inside(it.path, self.uber.out_dir):
                continue
            it.base_dir = str(base)
            p = next((x for x in self.projects if x.id == it.project_id), None)
            if p:
                self._file_into(it, p)
            self.store.save_item(it)

    def uber_settings(self) -> None:
        UberDialog(self.uber, self).exec()

    def add_paths(self, paths: list[str], source: str = "", prepare=None) -> int:
        files: list[str] = []
        base: dict[str, str] = {}   # file -> folder it was imported from (project subfolders go there)
        for p in paths:
            if os.path.isdir(p):
                for root, _, names in os.walk(p):
                    for n in sorted(names):
                        files.append(os.path.join(root, n))
                        base[files[-1]] = p
            else:
                files.append(p)
                base[p] = os.path.dirname(p)
        mails = [f for f in files if os.path.splitext(f)[1].lower() in uber_mail.MAIL_TYPES]
        if mails:   # Uber emails (also inside imported folders) become PDF receipts first, then come back here
            self.uber.import_files(mails)
        files = [f for f in files if os.path.splitext(f)[1].lower() in RECEIPT_TYPES]
        if mails and not files:
            return 0
        known = {it.sha256 for it in self.items}
        done_before = {it.sha256 for it in self.submitted}
        added, dup_local, dup_perk = 0, 0, []
        for f in files:
            try:
                h = sha256_file(f)
            except OSError:
                self._unreadable.add(f)
                continue
            if h in known:
                dup_local += 1
                continue
            if h in done_before:   # already submitted: never back into the list
                dup_perk.append(os.path.basename(f))
                continue
            it = ExpenseItem(path=f, sha256=h, base_dir=base.get(f, os.path.dirname(f)))
            existing = self.store.uploaded_expense_for(h)
            if existing:
                dup_perk.append(os.path.basename(f))
                it.perk_warnings.append(str(DuplicateReceipt(existing)))
                if existing == UNCONFIRMED:
                    it.stage = Stage.AMBIGUOUS   # back to "check in Perk": retry only after the user confirms
            if self.me:
                it.participants = [self.me]
            if prepare:
                prepare(it)   # e.g. Uber: payment "Uber Business Account", applied once Perk has read it
            self.items.append(it)
            self.store.save_item(it)
            known.add(h)
            added += 1
        if source:   # arrived in the background: don't move the selection away from what the user is editing
            cur = self.table.currentIndex().row()
            self._refresh_table(keep_row=cur if cur >= 0 else None)
        else:
            self._refresh_table(keep_row=len(self.items) - 1 if added else None)
        msg = f"Imported {added} receipt(s)" + (f" from {source}." if source else ".")
        if source and not added:
            return 0
        if dup_local:
            msg += f" Skipped {dup_local} already in the list."
        if dup_perk:
            msg += f" {len(dup_perk)} were sent to Perk before and won't be sent again."
        if source:   # background arrivals stay in the bar; your own imports get a message
            self.status.showMessage(msg, 8000)
        else:
            self.notify(msg)
        return added

    def _from_phone_unsent(self, it: ExpenseItem) -> bool:
        """A phone receipt (in the synced Dropbox folder) that hasn't gone to Perk yet."""
        return (not it.stage.in_perk and not it.perk_expense_id and not it.source_key
                and phone_inbox.is_inside(it.path, self.phone_folder))

    def remove_selected(self) -> None:
        targets = self.target_items()
        if not targets:
            return
        in_perk = [t for t in targets if t.stage.in_perk]
        phone = [t for t in targets if self._from_phone_unsent(t)]
        text = f"Remove {len(targets)} receipt(s) from this list?"
        if phone:
            text = (f"Delete {len(targets)} receipt(s)?\n\n{len(phone)} came from your phone and haven't been sent "
                    "to Perk: they are deleted from Dropbox and disappear from the phone app too. "
                    "This can't be undone.")
        if in_perk:
            text += f"\n\n{len(in_perk)} already exist as drafts in Perk. They stay in Perk; delete them there if needed."
        if QMessageBox.question(self, "Delete receipts" if phone else "Remove receipts", text) != QMessageBox.StandardButton.Yes:
            return
        failed = []
        for t in targets:
            if t.source_key and not t.stage.in_perk and not t.perk_expense_id:
                try:   # a PDF the app made from an Uber email (the email stays in Outlook)
                    os.remove(t.path)
                except OSError:
                    pass
            if t in phone:
                try:
                    os.remove(t.path)   # Dropbox syncs the deletion; the phone drops it on its next check
                except FileNotFoundError:
                    pass
                except OSError as e:
                    failed.append(f"{os.path.basename(t.path)}: {e.strerror or e}")
                    continue
            self.items.remove(t)
            self.store.delete_item(t.id)
        self._refresh_table()
        self._select(-1)
        if failed:
            QMessageBox.warning(self, "Delete receipts", "Couldn't delete:\n" + "\n".join(failed))

    def _drop_deleted_phone_receipts(self) -> None:
        """Receipts deleted on the phone (gone from the Dropbox folder) leave the list too, if unsent."""
        gone = [it for it in self.items if self._from_phone_unsent(it) and not os.path.exists(it.path)]
        for it in gone:
            self.items.remove(it)
            self.store.delete_item(it.id)
        if gone:
            self._refresh_table()
            self._select(-1)
            self.status.showMessage(f"{len(gone)} receipt(s) deleted on your phone were removed.", 8000)

    # ------------------------------------------------------------------ edits
    def bulk_edit(self) -> None:
        targets = [t for t in self.checked_items() if t.stage != Stage.SUBMITTED]   # submitted = read-only
        if not targets:
            QMessageBox.information(self, "Bulk edit", "Tick the receipts you want to change first "
                                    "(submitted expenses can't be changed here).")
            return
        dlg = FieldPicker(f"Bulk edit {len(targets)} receipts", self.cfg, self.fo, self.store)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            apply_values(targets, dlg.chosen())
            self.store.save_items(targets)
            self._refresh_table(self.table.currentIndex().row())
            self.form.load(self.form.item)

    # ------------------------------------------------------------------ projects
    def _moving(self) -> bool:
        return bool(self.store.get(MOVE_KEY, True))

    def _file_into(self, it: ExpenseItem, project) -> None:
        if self._moving() and it.stage != Stage.SUBMITTED:
            err = projects.file_into_project(it, project)
            if err and err not in it.perk_warnings:
                it.perk_warnings.append(err)

    def _auto_project(self, it: ExpenseItem) -> None:
        """After Perk has read a receipt: match its date to a project (runs in the worker)."""
        p = projects.auto_assign(it, self.projects, self.cfg)
        if p:
            self._file_into(it, p)

    def _project_picked(self, it: ExpenseItem, pid: str) -> None:
        p = next((x for x in self.projects if x.id == pid), None)
        if p:
            projects.assign(it, p, self.cfg)
            self._file_into(it, p)
        else:
            it.project_id = ""   # Perk values and file location stay as they are
        self.store.save_item(it)
        self._refresh_table(self.items.index(it))
        self._select(self.items.index(it))

    def edit_projects(self) -> None:
        before = {p.id: p.perk_project_id for p in self.projects}

        def find(parent, hint=""):
            got = self._pick_perk_project(parent, hint)
            return (*got, self.fo) if got else None

        ProjectsDialog(self.cfg, self.fo, self.store, self, find_perk_project=find).exec()
        self.reload_projects(before)

    def reload_projects(self, before: dict[str, str] | None = None) -> None:
        """Re-read projects and assign any unassigned, already-read receipts by date.
        A project whose Perk project changed passes it on to its receipts, unless one was set by hand."""
        self.projects = self.store.load_projects()
        self.form.set_projects(self.projects)
        n = 0
        tf = self.cfg.field("project")
        for p in self.projects:
            old = (before or {}).get(p.id)
            if tf is None or old is None or old == p.perk_project_id or not p.perk_project_id:
                continue
            for it in self.items:
                if it.project_id == p.id and it.stage != Stage.SUBMITTED and it.tags.get(tf.dimension, "") in ("", old):
                    it.tags[tf.dimension] = p.perk_project_id
                    it.dirty = True
                    self.store.save_item(it)
                    self._item_edited(it)
                    n += 1
        for it in self.items:
            if it.stage != Stage.SUBMITTED and projects.auto_assign(it, self.projects, self.cfg):
                self._file_into(it, next(p for p in self.projects if p.id == it.project_id))
                self.store.save_item(it)
                n += 1
        self._refresh_table(self.table.currentIndex().row())
        self._select(self.table.currentIndex().row())
        if n:
            self.notify(f"Updated {n} receipt(s) from your projects (by receipt date).")

    # ------------------------------------------------------------------ Perk
    def _expense_ids_for_options(self) -> list[str]:
        """The Perk drafts in the list: each can offer its own categories."""
        return list(dict.fromkeys(it.perk_expense_id for it in self.items
                                  if it.perk_expense_id and it.read_by_perk and it.stage != Stage.SUBMITTED))

    def _load_options(self, expense_ids: list[str]) -> FormOptions | None:
        """Runs in the worker: Perk's lists for each draft, joined together. One that fails is skipped."""
        fo = None
        for eid in expense_ids:
            try:
                got = self.svc.form_options(eid)
            except Exception:   # noqa: BLE001  (deleted draft, network): the others still count
                log.debug("form options for %s failed", eid, exc_info=True)
                continue
            fo = got if fo is None else fo.merged(got)
        return fo

    def _web_key(self, dim: str) -> str:
        return f"web_tag_options:{dim}"

    def _with_web_tags(self, fo: FormOptions | None) -> FormOptions | None:
        """Add the tag options read from the Perk web form (e.g. every Project Name) to Perk's lists."""
        extra = FormOptions()
        for tf in self.cfg.tag_fields:
            rows = self.store.get(self._web_key(tf.dimension)) or []
            if rows:
                extra.tags[tf.dimension] = [Option(r["id"], r["name"]) for r in rows]
        if not extra.tags:
            return fo
        return (fo or FormOptions()).merged(extra)

    def _use_options(self, fo: FormOptions | None, replace: bool = False) -> None:
        if not fo:
            return
        fo = self._with_web_tags(fo)
        self.fo = fo if (replace or not self.fo) else self.fo.merged(fo)
        self.store.cache_form_options(self.fo)
        self.form.set_options(self.fo)
        if not self.busy:
            self._refresh_table(self.table.currentIndex().row())

    def _options_summary(self) -> str:
        if not self.fo:
            return "none yet"
        parts = [f"{len(self.fo.categories)} categories"]
        for tf in self.cfg.tag_fields:
            parts.append(f"{len(self.fo.tags.get(tf.dimension, []))} {tf.label}")
        return ", ".join(parts)

    def _draft_url(self) -> str:
        """A Perk draft to search from: the receipt on screen if it is one, else any in the list."""
        cur = self.form.item
        drafts = [it for it in ([cur] if cur else []) + self.items
                  if it and it.expense_url and it.stage in (Stage.READ_BY_PERK, Stage.FIELDS_SAVED, Stage.PARTICIPANTS_SAVED)]
        return drafts[0].expense_url if drafts else ""

    def _search_projects(self, dim: str, label: str, url: str, expense_id: str, query: str) -> list[tuple[str, str]]:
        """Runs in the worker. Perk's MCP search if its tool offers one, else Perk's dropdown search on the web form."""
        rows: list[tuple[str, str]] = []
        if expense_id and hasattr(self.svc, "search_form_options"):
            try:
                fo = self.svc.search_form_options(expense_id, query)
                rows = [(o.id, o.name) for o in (fo.tags.get(dim, []) if fo else [])]
            except Exception:   # noqa: BLE001  fall back to the web form
                log.debug("MCP option search failed", exc_info=True)
        if rows:
            return rows
        if not self.tag_searcher:
            raise RuntimeError("searching needs the browser component (Playwright). Run run-app.bat again to install it.")
        res = self.tag_searcher(url, query, label)
        known = {o.name: o.id for o in (self.fo.tags.get(dim, []) if self.fo else [])}
        if any(n in known and known[n] != i for n, i in res.ids.items()):
            log.info("Web option ids differ from MCP ids; endpoints %s", res.endpoints)
            raise RuntimeError("Perk's web ids for these projects don't match the ones its expense tools use, "
                               "so they can't be saved from here.")
        if res.names and not res.ids:
            log.info("Search found %d names without ids; endpoints %s notes %s", len(res.names), res.endpoints, res.notes)
            raise RuntimeError(f"Perk showed {len(res.names)} match(es) but their ids weren't found, so they can't be "
                               "saved from here.")
        if not res.names and res.notes:
            raise RuntimeError(res.notes[0])
        return [(res.ids[n], n) for n in res.names if n in res.ids]

    def _pick_perk_project(self, parent=None, hint: str = "", use_label: str = "") -> tuple[str, str] | None:
        """Search Perk's Project Name list; the chosen project is kept in the dropdowns. (id, name) or None."""
        tf = self.cfg.field("project")
        if not tf or self.busy:
            return None
        url = self._draft_url()
        if not url:
            self.notify("Read a receipt with Perk first: the search runs on one of your Perk drafts.", "Search Perk")
            return None
        it = self.form.item
        eid = it.perk_expense_id if (it and it.expense_url == url) else ""
        if not eid:
            eid = next((x.perk_expense_id for x in self.items if x.expense_url == url), "")
        dlg = PerkSearchDialog(tf.label, lambda q: self._search_projects(tf.dimension, tf.label, url, eid, q),
                               parent or self, initial=project_number(hint), use_label=use_label)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return None
        oid, name = dlg.chosen
        self._remember_web_option(tf.dimension, oid, name)
        return oid, name

    def search_perk_projects(self, only_current: bool = False) -> None:
        """Search Perk's Project Name list and set the chosen one on the ticked receipts, or the one on screen.
        With neither, the project is only added to the dropdown. From the receipt's own link (only_current),
        only the receipt being edited changes, whatever is ticked."""
        tf = self.cfg.field("project")
        if not tf:
            return
        pool = ([self.form.item] if self.form.item else []) if only_current else self.target_items()
        targets = [it for it in pool if it.stage != Stage.SUBMITTED]
        label = ("Add to dropdown" if not targets else "Use this project" if len(targets) == 1
                 else f"Use on {len(targets)} receipts")
        got = self._pick_perk_project(use_label=label)
        if not got:
            return
        oid, name = got
        # Receipts can leave the list while the search window is open (e.g. deleted from the phone): skip those.
        targets = [it for it in targets if it in self.items]
        for it in targets:
            it.tags[tf.dimension] = oid
            it.dirty = True
            self._item_edited(it)
        if self.form.item in targets:
            self.form.load(self.form.item)
        if not targets:
            self.notify(f"“{name}” is now in the {tf.label} dropdown.", "Search Perk")
        else:
            which = "this receipt" if len(targets) == 1 else f"{len(targets)} receipts"
            self.notify(f"“{name}” is set as the {tf.label} on {which}. Save to Perk to keep it.", "Search Perk")

    def _remember_web_option(self, dim: str, oid: str, name: str) -> None:
        """Keep a project found by search in the dropdown from now on (also after refreshes and restarts)."""
        rows = [r for r in (self.store.get(self._web_key(dim)) or []) if r.get("id") != oid]
        rows.append({"id": oid, "name": name})
        self.store.put(self._web_key(dim), rows)
        self._use_options(self.fo or FormOptions())

    def refresh_options(self, manual: bool = False) -> None:
        """Rebuild the dropdowns from Perk: a recent draft plus every draft in the list.
        At start-up it reports in the bar; from the menu it reports in a message."""
        say = (lambda m: self.notify(m, "Perk dropdowns")) if manual else (lambda m: self.status.showMessage(m, 8000))
        ids = self._expense_ids_for_options()

        def load():
            eid = self.svc.recent_open_draft_id()
            # Perk gives each expense its own lists, so join several: the drafts here plus recent
            # expenses. That way every Project Name (and category) Perk offers shows in the dropdowns.
            try:
                recent = self.svc.recent_expense_ids(RECENT_FOR_OPTIONS)
            except Exception:   # noqa: BLE001
                recent = []
            return self._load_options(list(dict.fromkeys(([eid] if eid else []) + ids + recent)))

        def done(fo):
            if fo:
                self._use_options(fo, replace=True)
                say("Dropdowns updated from Perk.")
            elif not self.fo:
                say("Dropdowns will load after the first receipt is sent to Perk.")

        worker.run(load, on_done=done, on_failed=lambda e: say(f"Couldn't load dropdowns: {e}"))

    def notify(self, text: str, title: str = "Igloo Expense Manager") -> None:
        """A message the user needs to see: a box in the middle of the window, not the status bar."""
        self.status.clearMessage()
        QMessageBox.information(self, title, text)

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        # Nothing may change the receipts while Perk calls are running.
        for w in (self.b_read, self.b_save, self.b_submit, self.b_bulk, self.b_projects, self.b_imp, self.b_dir,
                  self.b_rm, self.form, self.menuBar()):
            w.setEnabled(not busy)
        self.setAcceptDrops(not busy)
        self.form.locked = busy
        self.form.load(self.form.item)   # re-applies the lock and read-only rules
        if busy:
            self.summary.hide()
            self.busybar.start(text or "Working with Perk…")
            self._row_anim.start()
            QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)   # arrow + spinner: still usable
        else:
            self.busybar.stop()
            self._row_anim.stop()
            self.summary.show()
            if QApplication.overrideCursor():
                QApplication.restoreOverrideCursor()
        if busy:
            self.status.clearMessage()   # the bar above says what's happening
        elif text:
            self.status.showMessage(text)

    def _run_batch(self, label: str, items: list[ExpenseItem], fn, after=None) -> None:
        """Run fn(item) sequentially off the UI thread; one failure never stops the rest."""
        results: list[tuple[ExpenseItem, str]] = []

        def job(progress):
            for i, it in enumerate(items, 1):
                progress(("start", i, it))
                try:
                    fn(it)
                    # Some steps finish but leave work outstanding (e.g. participants not verified).
                    results.append((it, it.last_error or ""))
                except DuplicateReceipt as e:
                    it.last_error = str(e)
                    self.store.save_item(it)
                    results.append((it, str(e)))
                except Exception as e:
                    log.debug("batch item failed", exc_info=True)
                    it.last_error = it.last_error or str(e)
                    self.store.save_item(it)
                    results.append((it, str(e)))
                progress(("end", i, it))
            return results

        title, _ = BUSY_TEXT.get(label, (label, ""))

        def step_progress(ev):
            kind, i, it = ev
            if kind == "start":
                self._progress[it.id] = "active"
                who = it.merchant or it.file_name
                self.busybar.set_text(f"{title}… {i} of {len(items)}" + (f" · {who}" if len(items) > 1 else ""))
            else:
                self._progress.pop(it.id, None)
                self._update_cells(it)   # what Perk read shows as soon as each receipt is done
            self._update_status(it)

        def finish():
            self._progress.clear()
            self._set_busy(False)

        def done(res):
            finish()
            ok = sum(1 for _, err in res if not err)
            self._refresh_table(self.table.currentIndex().row())
            self.form.set_options(self.fo)   # first upload may have just loaded the dropdowns
            self._select(self.table.currentIndex().row())   # files may have moved into project folders
            note = after() if after else None   # e.g. submitted receipts leave the list
            fails = [f"• {it.file_name}: {err}" for it, err in res if err]
            msg = note or f"{label}: {ok} of {len(res)} completed."
            if fails:
                QMessageBox.warning(self, label, msg + "\n\n" + "\n".join(fails[:15]))
            else:
                self.notify(msg, label)

        self._busy_label = label
        self._progress = {it.id: "queued" for it in items}
        for it in items:
            self._update_status(it)
        self._set_busy(True, f"{title}…")
        worker.run(job, on_done=done, on_progress=step_progress,
                   on_failed=lambda e: (finish(), self._refresh_table(self.table.currentIndex().row()),
                                        QMessageBox.critical(self, label, str(e))))

    def send_to_perk(self) -> None:
        pool = self.checked_items() or self.items
        unknown = [it for it in pool if it.stage == Stage.AMBIGUOUS]
        if unknown and self.checked_items():
            names = "\n".join("• " + it.file_name for it in unknown[:10])
            if QMessageBox.question(
                    self, "Check Perk first",
                    f"The connection dropped while creating these, so Perk may already have a draft:\n{names}\n\n"
                    "Have you checked Perk and confirmed there's no draft for them? Choose Yes only then; "
                    "they'll be sent again.") == QMessageBox.StandardButton.Yes:
                for it in unknown:
                    self.wf.allow_retry(it)
        for it in pool:
            if it.stage == Stage.ERROR:
                self.wf.allow_retry(it)   # Perk refused it outright, so nothing was created
        items = [it for it in pool
                 if it.stage in (Stage.IMPORTED, Stage.UPLOAD_REQUESTED, Stage.RECEIPT_UPLOADED)]
        if not items:
            self.notify("Nothing to send: tick receipts that haven't been sent yet.", "Read Receipts")
            return
        if QMessageBox.question(
                self, "Read Receipts",
                f"Create {len(items)} draft expense(s) in your Perk account from these receipts?\n\n"
                "Perk reads each receipt and fills in the details. Nothing is submitted for approval.") \
                != QMessageBox.StandardButton.Yes:
            return

        def step(it):
            self.wf.read_with_perk(it, self.fo)
            if it.perk_expense_id and it.read_by_perk:
                # This draft's own lists: Perk may have picked a category only it offers.
                mine = self._load_options([it.perk_expense_id])
                if mine:
                    self.fo = mine if not self.fo else self.fo.merged(mine)
                    self.store.cache_form_options(self.fo)
                    self.wf.apply_defaults(it, self.fo)
            self._auto_project(it)
            self.store.save_item(it)

        self._run_batch("Read Receipts", items, step)

    def save_to_perk(self, _checked: bool = False, targets: list[ExpenseItem] | None = None) -> None:
        options_checked = targets is not None   # second pass, after asking Perk for the drafts' lists
        pool = targets if options_checked else (self.checked_items() or self.target_items())
        items = [it for it in pool if it in self.items
                 and it.stage in (Stage.READ_BY_PERK, Stage.FIELDS_SAVED, Stage.PARTICIPANTS_SAVED)]
        if not items:
            self.notify("Press Read Receipts first, then save your changes.", "Save to Perk")
            return
        unknown = [it.perk_expense_id for it in items if self.fo and not self.fo.knows(it)]
        if unknown and not options_checked:
            # A value the dropdowns don't list (e.g. a category Perk picked that only that draft offers):
            # ask Perk for that draft's lists before calling it unavailable.
            def done(fo):
                self._set_busy(False)
                self._use_options(fo)
                self.save_to_perk(targets=items)   # the receipts chosen when Save was pressed

            def failed(e):
                self._set_busy(False)
                self.save_to_perk(targets=items)

            self._set_busy(True, "Checking Perk's lists…")
            worker.run(self._load_options, unknown, on_done=done, on_failed=failed)
            return
        bad = [(it, validate(it, self.fo, self.cfg)) for it in items]
        bad = [(it, e) for it, e in bad if e]
        if bad:
            QMessageBox.warning(self, "Fix these first", "\n".join(f"• {it.file_name}: {e[0]}" for it, e in bad[:15]))
            return
        self._run_batch("Save to Perk", items, lambda it: self.wf.save_to_perk(it, self.fo))

    def submit(self) -> None:
        items = [it for it in self.target_items() if it.stage == Stage.PARTICIPANTS_SAVED and not it.dirty]
        if not items:
            self.notify("Only fully saved expenses can be submitted. Save them to Perk first (they show a green tick).",
                        "Submit for approval")
            return
        if QMessageBox.question(self, "Submit for approval",
                                f"Submit {len(items)} expense(s) to your approver? This can't be undone here.") \
                != QMessageBox.StandardButton.Yes:
            return
        def step(it):
            self.wf.submit(it)   # raises unless Perk confirms it is submitted for review
            if self._moving():
                err = projects.file_as_submitted(it)
                if err:   # stays in the list, flagged, so the file isn't lost track of
                    it.last_error = f"Submitted in Perk. {err}"
            self.store.save_item(it)

        self._run_batch("Submit", items, step, after=self._drop_submitted)

    def _drop_submitted(self) -> str | None:
        """Receipts Perk confirmed as submitted leave the main list."""
        gone = [it for it in self.items if hidden_from_list(it)]
        if not gone:
            return None
        cur = self.items[self.table.currentIndex().row()] if 0 <= self.table.currentIndex().row() < len(self.items) else None
        for it in gone:
            self.items.remove(it)
            self.submitted.append(it)
        keep = self.items.index(cur) if cur in self.items else None
        self._refresh_table(keep)
        self._select(keep if keep is not None else -1)
        where = " and moved to the Submitted folder" if self._moving() else ""
        return f"{len(gone)} receipt(s) submitted for approval{where}."

    # ------------------------------------------------------------------ other screens
    def show_history(self) -> None:
        rows = self.store.history()
        dlg = QDialog(self)
        dlg.setWindowTitle("Upload history")
        dlg.resize(820, 480)
        t = QTableWidget(len(rows), 4)
        t.setHorizontalHeaderLabels(["When", "Stage", "Perk expense", "Detail"])
        import datetime as dt
        for r, row in enumerate(rows):
            vals = [dt.datetime.fromtimestamp(row["ts"]).strftime("%d %b %H:%M"), row["stage"],
                    row["expense_id"] or "", row["detail"] or ""]
            for c, v in enumerate(vals):
                t.setItem(r, c, QTableWidgetItem(v))
        t.horizontalHeader().setStretchLastSection(True)
        QVBoxLayout(dlg).addWidget(t)
        dlg.exec()

    def diagnostics(self) -> None:
        def done(u):
            QMessageBox.information(self, "Connection diagnostics",
                                    f"Connected to Perk as {self.me.name} <{self.me.email}>.\n"
                                    f"Roles: {', '.join(map(str, (u or {}).get('roles', [])))}\n"
                                    f"Dropdowns loaded from draft: {self.fo.loaded_from_expense if self.fo else 'none'}\n"
                                    f"Perk lists loaded: {self._options_summary()}\n"
                                    f"Logs (no passwords or tokens): {logs_dir()}")
        worker.run(self.svc.current_user, on_done=done, on_failed=lambda e: QMessageBox.warning(
            self, "Connection diagnostics", f"Perk connection failed: {e}\nLogs: {logs_dir()}"))

    def show_phone_app(self) -> None:
        from igloo_perk.config import app_data_dir
        from .phone_dialog import PhoneAppDialog
        PhoneAppDialog(app_data_dir(), self).exec()

    def sign_out(self) -> None:
        if QMessageBox.question(self, "Sign out", "Sign out of Perk on this computer?") == QMessageBox.StandardButton.Yes:
            self.store.save_items(self.items)
            self.on_sign_out()

    def closeEvent(self, e):  # noqa: N802
        self.uber.stop()
        self.store.save_items(self.items)
        super().closeEvent(e)
