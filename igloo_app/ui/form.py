"""Right-hand panel: expense details for one receipt."""
from __future__ import annotations

import re

from PySide6.QtCore import QCoreApplication, QDate, QEvent, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QSizePolicy,
    QAbstractSpinBox, QComboBox, QCompleter, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from ..company import CompanyConfig
from ..models import ExpenseItem, FormOptions, Option, Participant, Stage
from ..store import Store
from ..validation import validate
from . import theme
from .datepicker import DateField

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def fill_combo(combo: QComboBox, options: list[Option], current: str, placeholder: str = "Choose…") -> None:
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(placeholder, "")
    for o in options:
        combo.addItem(o.name, o.id)
    idx = combo.findData(current) if current else 0
    if current and idx < 0:  # value from Perk not in the cached list: keep it visible
        combo.addItem(f"(unavailable) {current}", current)
        idx = combo.count() - 1
    combo.setCurrentIndex(max(0, idx))
    combo.blockSignals(False)


def searchable(combo: QComboBox) -> QComboBox:
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    return combo


class ParticipantsEditor(QWidget):
    changed = Signal()

    def __init__(self, store_getter):
        super().__init__()
        self._store = store_getter
        self.people: list[Participant] = []
        self.list = QListWidget(objectName="Chips")
        self.list.setSizeAdjustPolicy(QListWidget.SizeAdjustPolicy.AdjustToContents)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.input = QLineEdit(placeholderText="Add by name or email…")
        self.add_btn = QPushButton("Add")
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.add_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(self.list)
        self.hint = QLabel("", objectName="Help")
        self.hint.setWordWrap(True)
        self.hint.hide()
        lay.addWidget(self.hint)
        self.add_btn.clicked.connect(self._add)
        self.input.returnPressed.connect(self._add)
        self.input.textEdited.connect(self._refresh_completer)

    def _refresh_completer(self, text: str) -> None:
        store: Store | None = self._store()
        if not store:
            return
        labels = [p.label for p in store.colleagues(text)]
        c = QCompleter(labels, self)
        c.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        c.setFilterMode(Qt.MatchFlag.MatchContains)
        self.input.setCompleter(c)

    def _add(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        m = re.search(r"<([^>]+)>", text)
        email = (m.group(1) if m else text).strip()
        name = text.split("<")[0].strip() if m else ""
        if not EMAIL.match(email):
            known = self._store().colleagues(text, 2) if self._store() else []
            if len(known) == 1:
                email, name = known[0].email, known[0].name
            else:
                self.hint.show()
                self.hint.setText("Enter the colleague's Perk email address (or pick a remembered colleague).")
                return
        if any(p.email.lower() == email.lower() for p in self.people):
            self.input.clear()
            return
        self.people.append(Participant(email=email, name=name))
        if self._store():
            self._store().remember_colleague(self.people[-1])
        self.input.clear()
        self.hint.setText("")
        self.hint.hide()
        self._render()
        self.changed.emit()

    def set_people(self, people: list[Participant]) -> None:
        self.people = list(people)
        self._render()

    def _render(self) -> None:
        self.list.clear()
        for p in self.people:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(4, 2, 4, 2)
            h.addWidget(QLabel(p.label), 1)
            rm = QPushButton("✕", objectName="Link")
            rm.setToolTip(f"Remove {p.label}")
            rm.clicked.connect(lambda _=False, email=p.email: self._remove(email))
            h.addWidget(rm)
            it = QListWidgetItem(self.list)
            it.setSizeHint(w.sizeHint())
            self.list.setItemWidget(it, w)
        # Only as tall as its rows (up to four), so there's no empty gap under the people.
        rows = sum(self.list.sizeHintForRow(i) for i in range(min(self.list.count(), 4)))
        self.list.setFixedHeight(rows + 4 if rows else 0)
        self.list.setVisible(bool(self.people))

    def _remove(self, email: str) -> None:
        self.people = [p for p in self.people if p.email != email]
        self._render()
        self.changed.emit()


class ExpenseForm(QScrollArea):
    changed = Signal(object)   # ExpenseItem
    project_picked = Signal(object, str)   # ExpenseItem, project id ("" = none)
    search_projects = Signal()             # "Can't find a project? Search Perk"

    def __init__(self, cfg: CompanyConfig, store_getter):
        super().__init__()
        self.cfg = cfg
        self.item: ExpenseItem | None = None
        self.fo: FormOptions | None = None
        self._loading = False
        self.locked = False   # True while Perk calls run: no edits, even after selecting another row
        self.setWidgetResizable(True)
        self.setStyleSheet("QScrollArea { border: none; background: white; }")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body = QWidget(objectName="FormBody")
        self.body = body   # disabled (and greyed) when there's nothing to edit; the panel still scrolls
        self.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(16, 16, 16, 16)

        self.header = QLabel("No receipt selected", objectName="Section")
        outer.addWidget(self.header)
        self.warn = QLabel("", objectName="Warn")
        self.warn.setWordWrap(True)
        outer.addWidget(self.warn)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.merchant = QLineEdit()
        self.date = DateField()
        self.date.setDisplayFormat("d MMM yyyy")
        self.amount = QDoubleSpinBox(decimals=2, maximum=1_000_000)
        self.currency = searchable(QComboBox())
        self.tax = QLabel("—", objectName="Help")
        money = QHBoxLayout()
        money.addWidget(self.amount, 2)
        money.addWidget(self.currency, 1)
        self.category = searchable(QComboBox())
        self.cost = searchable(QComboBox())
        self.tag_combos: dict[str, QComboBox] = {}
        self.comment = QPlainTextEdit(placeholderText="Please provide a business purpose")
        self.comment.setFixedHeight(80)
        self.participants = ParticipantsEditor(store_getter)

        def lab(t):
            return QLabel(t, objectName="FieldLabel")
        # Travel project (local): picking one sets the Perk project + comment and files the receipt.
        self.projects: list = []
        self.project = QComboBox()
        self.project.currentIndexChanged.connect(self._project_changed)
        prow = QFormLayout()
        prow.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        prow.addRow(lab("Project (from your travel dates)"), self.project)
        outer.addLayout(prow)

        # Receipt details: Perk reads these itself, so they only appear (for checking) after it has.
        self.pending = QLabel(
            "Perk reads the merchant, date, amount and GST from the receipt when you press "
            "<b>Read Receipts</b>. You don't need to type them. You can fill in the fields below now "
            "or after sending.", objectName="Help")
        self.pending.setWordWrap(True)
        outer.addWidget(self.pending)
        self.receipt_box = QFrame()
        rf = QFormLayout(self.receipt_box)
        rf.setContentsMargins(0, 0, 0, 0)
        rf.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        rf.addRow(lab("Read by Perk · check and correct if needed"))
        rf.addRow(lab("Description (merchant)"), self.merchant)
        rf.addRow(lab("Date"), self.date)
        rf.addRow(lab("Total amount / Currency"), money)
        rf.addRow(lab("GST / tax"), self.tax)
        outer.addWidget(self.receipt_box)
        form.addRow(lab("Participants*"), self.participants)
        form.addRow(lab("Category*"), self.category)
        form.addRow(lab("Cost object*"), self.cost)
        for tf in cfg.tag_fields:
            cb = searchable(QComboBox())
            if tf.help:
                cb.setToolTip(tf.help)
            self.tag_combos[tf.dimension] = cb
            form.addRow(lab(tf.label + ("*" if tf.required else "")), cb)
            cb.currentIndexChanged.connect(self._edited)
            if tf.key == "project":
                more = QLabel("<a href='#'>Can't find the project? Search Perk by project number</a>", objectName="Help")
                more.setToolTip("Searches Perk's full Project Name list, like typing in Perk's own dropdown.")
                more.linkActivated.connect(lambda _l: self.search_projects.emit())
                form.addRow("", more)
        form.addRow(lab("Comments*"), self.comment)
        outer.addLayout(form)

        self.problems = QLabel("", objectName="Error")
        self.problems.setWordWrap(True)
        outer.addWidget(self.problems)
        self.open_btn = QPushButton("Open in Perk", objectName="Link")
        self.open_btn.clicked.connect(lambda: self.item and self.item.expense_url
                                      and QDesktopServices.openUrl(QUrl(self.item.expense_url)))
        outer.addWidget(self.open_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        outer.addStretch(1)

        self.merchant.textEdited.connect(self._edited)
        self.date.dateChanged.connect(self._edited)
        self.amount.valueChanged.connect(self._edited)
        self.currency.currentIndexChanged.connect(self._edited)
        self.category.currentIndexChanged.connect(self._edited)
        self.cost.currentIndexChanged.connect(self._edited)
        self.comment.textChanged.connect(self._edited)
        self.participants.changed.connect(self._edited)
        # The mouse wheel scrolls the panel. It only changes a dropdown or amount once you've
        # clicked into it, so scrolling past "Category" can't silently change it.
        for w in body.findChildren(QComboBox) + body.findChildren(QAbstractSpinBox):
            w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            w.installEventFilter(self)
        self.body.setEnabled(False)

    def eventFilter(self, obj, e):  # noqa: N802
        if (e.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox))
                and not obj.hasFocus()):
            QCoreApplication.sendEvent(self.verticalScrollBar(), e)
            return True
        return super().eventFilter(obj, e)

    def set_projects(self, projects: list) -> None:
        self.projects = projects
        self.load(self.item)

    def _fill_projects(self, current: str) -> None:
        self.project.blockSignals(True)
        self.project.clear()
        self.project.addItem("No project", "")
        for p in self.projects:
            self.project.addItem(p.name, p.id)
        idx = self.project.findData(current) if current else 0
        if current and idx < 0:
            self.project.addItem("(deleted project)", current)
            idx = self.project.count() - 1
        self.project.setCurrentIndex(max(0, idx))
        self.project.blockSignals(False)

    def _project_changed(self, _i) -> None:
        if self._loading or not self.item:
            return
        self.project_picked.emit(self.item, self.project.currentData() or "")

    def set_options(self, fo: FormOptions | None) -> None:
        self.fo = fo
        self.load(self.item)

    def load(self, item: ExpenseItem | None) -> None:
        self._loading = True
        self.item = item
        self.body.setEnabled(item is not None and not self.locked and item.stage != Stage.SUBMITTED)
        fo = self.fo or FormOptions()
        if item is None:
            self.header.setText("No receipt selected · pick one from the list to edit it")
            # Blank, greyed fields: never leave a removed or submitted receipt's details showing.
            self.merchant.clear()
            self.amount.setValue(0)
            self.tax.setText("")
            self.comment.clear()
            self.participants.set_people([])
            for cb in [self.category, self.cost, *self.tag_combos.values()]:
                cb.setCurrentIndex(0 if cb.count() else -1)
            self.warn.setText("")
            self.problems.setText("")
            self.open_btn.setVisible(False)
            self._loading = False
            return
        self.header.setText(item.file_name)
        self._fill_projects(item.project_id)
        read = item.read_by_perk
        self.pending.setVisible(not read)
        self.receipt_box.setVisible(read)
        self.merchant.setText(item.merchant)
        d = QDate.fromString(item.expense_date, "yyyy-MM-dd")
        self.date.setDate(d if d.isValid() else QDate.currentDate())
        self.amount.setValue(item.total_amount or 0)
        fill_combo(self.currency, [Option(c, c) for c in (fo.currencies or ["AUD"])], item.currency, "Currency")
        self.tax.setText(f"{item.tax:.2f}" if item.tax is not None else "None found on the receipt")
        fill_combo(self.category, fo.categories, item.category_id)
        fill_combo(self.cost, fo.cost_objects, item.cost_center_id)
        for tf in self.cfg.tag_fields:
            cb, opts = self.tag_combos[tf.dimension], fo.tags.get(tf.dimension, [])
            if tf.key == "project":   # a long list of codes: alphabetical, type to search
                opts = sorted(opts, key=lambda o: o.name.lower())
                cb.setToolTip(f"{tf.help}\n{len(opts)} projects from Perk. Type to search." if opts else tf.help)
            fill_combo(cb, opts, item.tags.get(tf.dimension, ""), "Add…")
        self.comment.setPlainText(item.comment)
        self.participants.set_people(item.participants)
        self.warn.setText("\n".join(item.perk_warnings + ([item.last_error] if item.last_error else [])))
        self.open_btn.setVisible(bool(item.expense_url))
        self._loading = False
        self._show_problems()

    def _edited(self, *_):
        if self._loading or not self.item:
            return
        it = self.item
        if it.read_by_perk:   # before that, Perk's own reading fills these
            it.merchant = self.merchant.text()
            it.expense_date = self.date.date().toString("yyyy-MM-dd")
            it.total_amount = round(self.amount.value(), 2) or None
            it.currency = self.currency.currentData() or self.currency.currentText().strip().upper()[:3]
        it.category_id = self.category.currentData() or ""
        it.cost_center_id = self.cost.currentData() or ""
        for dim, cb in self.tag_combos.items():
            if cb.currentData():
                it.tags[dim] = cb.currentData()
            else:
                it.tags.pop(dim, None)
        it.comment = self.comment.toPlainText()
        it.participants = list(self.participants.people)
        it.dirty = True
        self._show_problems()
        self.changed.emit(it)

    def _show_problems(self) -> None:
        if not self.item:
            return
        errs = validate(self.item, self.fo, self.cfg)
        self.problems.setText("\n".join("• " + e for e in errs))
