"""Projects window: travel projects with dates, Perk project code and comment text."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QDate, QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from ..company import CompanyConfig
from ..models import FormOptions
from ..projects import Project, guess_perk_project, problems
from ..store import Store
from . import theme
from .datepicker import DateField
from .form import fill_combo, searchable

MOVE_KEY = "move_to_project_folders"


def short_range(p: Project) -> str:
    try:
        a, b = dt.date.fromisoformat(p.start), dt.date.fromisoformat(p.end)
    except ValueError:
        return ""
    fmt = "%d %b" if a.year == b.year else "%d %b %Y"
    return f"{a.strftime(fmt).lstrip('0')} – {b.strftime('%d %b %Y').lstrip('0')}"


class ProjectsDialog(QDialog):
    def __init__(self, cfg: CompanyConfig, fo: FormOptions | None, store: Store, parent=None,
                 find_perk_project=None):
        """find_perk_project(parent, project name) searches Perk's full Project Name list and returns
        (option id, name, updated form options), or None if nothing was chosen."""
        super().__init__(parent)
        self.find_perk_project = find_perk_project
        self.setWindowTitle("Projects")
        self.resize(760, 460)
        self.cfg, self.fo, self.store = cfg, fo, store
        self.current: Project | None = None
        self._loading = False

        # left: list
        self.list = QListWidget(objectName="CardList")
        self.list.setSpacing(0)
        self.list.currentRowChanged.connect(self._select)
        b_new = QPushButton("New project", objectName="Primary")
        b_new.clicked.connect(self._new)
        self.b_del = QPushButton("Delete")
        self.b_del.clicked.connect(self._delete)
        left = QVBoxLayout()
        left.addWidget(QLabel("Your projects", objectName="Section"))
        left.addWidget(self.list, 1)
        lb = QHBoxLayout()
        lb.addWidget(b_new)
        lb.addWidget(self.b_del)
        left.addLayout(lb)

        # right: editor
        self.name = QLineEdit(placeholderText="e.g. IGV-1127 Monash")
        self.start = DateField()
        self.end = DateField()
        for d in (self.start, self.end):
            d.setDisplayFormat("d MMM yyyy")
        self.start.range_partner, self.end.range_partner = self.end, self.start   # show the trip span
        self.perk = searchable(QComboBox())
        self.comment = QLineEdit(placeholderText="Defaults to the project name")
        self.err = QLabel("", objectName="Error")
        self.err.setWordWrap(True)
        self.b_save = QPushButton("Save project", objectName="Primary")
        self.b_save.clicked.connect(self._save)
        tf = cfg.field("project")
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.addRow(QLabel("Project name*", objectName="FieldLabel"), self.name)
        dates = QHBoxLayout()
        dates.addWidget(self.start)
        dates.addWidget(QLabel("to"))
        dates.addWidget(self.end)
        form.addRow(QLabel("Travel dates*", objectName="FieldLabel"), dates)
        form.addRow(QLabel(f"Perk {tf.label if tf else 'project'}", objectName="FieldLabel"), self.perk)
        if find_perk_project:
            more = QLabel("<a href='#'>Can't find the project? Search Perk by project number</a>", objectName="Help")
            more.setToolTip("Searches Perk's full Project Name list, like typing in Perk's own dropdown.")
            more.linkActivated.connect(lambda _l: self.search_perk())
            form.addRow("", more)
        form.addRow(QLabel("Comment text", objectName="FieldLabel"), self.comment)
        help_ = QLabel(
            "Receipts dated within these travel dates are assigned to this project after Perk reads them: "
            "the Perk project is set, the comment text is added, and the file moves into a folder named "
            "after the project.", objectName="Help")
        help_.setWordWrap(True)
        self.editor = QFrame(objectName="Panel")
        rl = QVBoxLayout(self.editor)
        rl.setContentsMargins(18, 18, 18, 18)
        rl.addLayout(form)
        rl.addWidget(help_)
        rl.addWidget(self.err)
        rl.addStretch(1)
        rl.addWidget(self.b_save, alignment=Qt.AlignmentFlag.AlignRight)

        self.move = QCheckBox("Move receipts into project folders, and into a Submitted folder once submitted")
        self.move.setChecked(bool(store.get(MOVE_KEY, True)))
        self.move.toggled.connect(lambda v: store.put(MOVE_KEY, bool(v)))
        done = QPushButton("Done")
        done.clicked.connect(self.accept)

        top = QHBoxLayout()
        top.addLayout(left, 2)
        top.addWidget(self.editor, 3)
        bottom = QHBoxLayout()
        bottom.addWidget(self.move, 1)
        bottom.addWidget(done)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addLayout(bottom)

        self.name.textEdited.connect(self._name_edited)
        # Once the user picks a Perk project themselves, typing in the name no longer changes it.
        self._perk_manual = False
        self.perk.activated.connect(lambda _i: setattr(self, "_perk_manual", True))
        self.start.dateChanged.connect(lambda d: self.end.date() < d and self.end.setDate(d))
        self._reload()

    # ------------------------------------------------------------------
    def _perk_options(self):
        tf = self.cfg.field("project")
        return (self.fo.tags.get(tf.dimension, []) if (self.fo and tf) else [])

    def _perk_name(self, option_id: str) -> str:
        return next((o.name for o in self._perk_options() if o.id == option_id), "") if option_id else ""

    def _reload(self, select_id: str = "") -> None:
        self.projects = self.store.load_projects()
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for i, p in enumerate(self.projects):
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, p.id)
            card = QWidget()
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(2)
            cl.addWidget(QLabel(p.name, objectName="CardTitle"))
            perk = self._perk_name(p.perk_project_id)
            cl.addWidget(QLabel(short_range(p) + (f"  ·  Perk {perk}" if perk else ""), objectName="CardSub"))
            it.setSizeHint(card.sizeHint() + QSize(0, 6))
            self.list.addItem(it)
            self.list.setItemWidget(it, card)
            if p.id == select_id:
                row = i
        self.list.blockSignals(False)
        if self.projects:
            self.list.setCurrentRow(row)
            self._select(row)
        else:
            self._new()

    def _select(self, row: int) -> None:
        if not (0 <= row < len(self.projects)):
            return
        self._show(self.projects[row])

    def _show(self, p: Project) -> None:
        self._loading = True
        self.current = p
        self.name.setText(p.name)
        for w, iso in ((self.start, p.start), (self.end, p.end)):
            d = QDate.fromString(iso, "yyyy-MM-dd")
            w.setDate(d if d.isValid() else QDate.currentDate())
        fill_combo(self.perk, self._perk_options(), p.perk_project_id, "None / not a Perk project")
        self._perk_manual = bool(p.perk_project_id)   # a saved choice is kept
        self.comment.setText(p.comment)
        self.err.setText("")
        self.b_del.setEnabled(any(x.id == p.id for x in self.projects))
        self._loading = False

    def search_perk(self) -> None:
        """Pick the Perk project from Perk's own search; it's set on this project (save to keep it)."""
        # Start from the number in the project's name ("IGV-1216 Shell" → 1216): it finds it best.
        found = self.find_perk_project(self, self.name.text()) if self.find_perk_project else None
        if not found:
            return
        oid, _name, fo = found
        self.fo = fo or self.fo
        keep = self.current
        fill_combo(self.perk, self._perk_options(), oid, "None / not a Perk project")
        self.current = keep
        self._perk_manual = True
        self.err.setText("")

    def _new(self) -> None:
        today = dt.date.today().isoformat()
        self.list.clearSelection()
        self._show(Project(name="", start=today, end=today))
        self.name.setFocus()

    def _name_edited(self, text: str) -> None:
        if self._loading or self._perk_manual:
            return
        # Re-guess on every keystroke: "IGV-112" may match IGV112 on the way to "IGV-1127".
        idx = self.perk.findData(guess_perk_project(text, self.fo, self.cfg) or "")
        self.perk.setCurrentIndex(max(idx, 0))

    def _save(self) -> None:
        p = self.current or Project(name="", start="", end="")
        p.name = self.name.text().strip()
        p.start = self.start.date().toString("yyyy-MM-dd")
        p.end = self.end.date().toString("yyyy-MM-dd")
        p.perk_project_id = self.perk.currentData() or ""
        p.comment = self.comment.text().strip()
        errs = problems(p)
        clash = [x.name for x in self.projects if x.id != p.id and x.start <= p.end and p.start <= x.end]
        if errs:
            self.err.setText("\n".join(errs))
            return
        self.store.save_project(p)
        self._reload(select_id=p.id)
        if clash:
            self.err.setText("Saved. Note: these dates overlap " + ", ".join(clash) +
                             ". Receipts on overlapping days will ask you to choose.")

    def _delete(self) -> None:
        p = self.current
        if not p or QMessageBox.question(self, "Delete project", f"Delete “{p.name}”? Receipts keep their "
                                         "Perk values and stay where they are.") != QMessageBox.StandardButton.Yes:
            return
        self.store.delete_project(p.id)
        self.current = None
        self._reload()
