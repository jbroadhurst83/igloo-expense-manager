"""Bulk edit and preset dialogs. Only fields the employee ticks are changed."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from ..company import CompanyConfig
from ..models import ExpenseItem, FormOptions, Preset
from ..store import Store
from .form import ParticipantsEditor, fill_combo, searchable


class FieldPicker(QDialog):
    """Shared grid of 'apply this field?' checkboxes + editors."""

    def __init__(self, title: str, cfg: CompanyConfig, fo: FormOptions | None, store: Store, preset: Preset | None = None):
        super().__init__()
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.cfg, self.fo = cfg, fo or FormOptions()
        grid = QGridLayout()
        self.rows: dict[str, tuple[QCheckBox, object]] = {}
        r = 0

        def add(key: str, label: str, widget):
            nonlocal r
            cb = QCheckBox(label)
            grid.addWidget(cb, r, 0)
            grid.addWidget(widget, r, 1)
            self.rows[key] = (cb, widget)
            r += 1

        p = preset or Preset(name="")
        self.category = searchable(QComboBox())
        fill_combo(self.category, self.fo.categories, p.category_id)
        add("category", "Category", self.category)
        self.cost = searchable(QComboBox())
        fill_combo(self.cost, self.fo.cost_objects, p.cost_center_id)
        add("cost", "Cost object", self.cost)
        self.tag_combos = {}
        for tf in cfg.tag_fields:
            cb = searchable(QComboBox())
            fill_combo(cb, self.fo.tags.get(tf.dimension, []), p.tags.get(tf.dimension, ""), "Add…")
            self.tag_combos[tf.dimension] = cb
            add("tag:" + tf.dimension, tf.label, cb)
        self.comment = QPlainTextEdit(p.comment)
        self.comment.setFixedHeight(60)
        add("comment", "Comments", self.comment)
        self.participants = ParticipantsEditor(lambda: store)
        self.participants.set_people(p.participants)
        add("participants", "Participants", self.participants)
        if preset:
            for key, (cb, _) in self.rows.items():
                cb.setChecked(self._has_value(key))

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Tick the fields to apply. Unticked fields are left exactly as they are.",
                             objectName="Subtitle"))
        lay.addLayout(grid)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        for key, (cb, w) in self.rows.items():
            sig = getattr(w, "currentIndexChanged", None) or getattr(w, "textChanged", None) or getattr(w, "changed", None)
            if sig:
                sig.connect(lambda *_, c=cb: c.setChecked(True))

    def _has_value(self, key: str) -> bool:
        if key == "category":
            return bool(self.category.currentData())
        if key == "cost":
            return bool(self.cost.currentData())
        if key.startswith("tag:"):
            return bool(self.tag_combos[key[4:]].currentData())
        if key == "comment":
            return bool(self.comment.toPlainText().strip())
        return bool(self.participants.people)

    def chosen(self) -> dict:
        out = {}
        for key, (cb, _) in self.rows.items():
            if not cb.isChecked():
                continue
            if key == "category":
                out[key] = self.category.currentData() or ""
            elif key == "cost":
                out[key] = self.cost.currentData() or ""
            elif key.startswith("tag:"):
                out[key] = self.tag_combos[key[4:]].currentData() or ""
            elif key == "comment":
                out[key] = self.comment.toPlainText()
            else:
                out[key] = list(self.participants.people)
        return out


def apply_values(items: list[ExpenseItem], values: dict) -> None:
    """Apply only the chosen fields. Participants are added, not replaced."""
    for it in items:
        for key, v in values.items():
            if key == "category":
                it.category_id = v
            elif key == "cost":
                it.cost_center_id = v
            elif key.startswith("tag:"):
                if v:
                    it.tags[key[4:]] = v
                else:
                    it.tags.pop(key[4:], None)
            elif key == "comment":
                it.comment = v
            elif key == "participants":
                have = {p.email.lower() for p in it.participants}
                it.participants += [p for p in v if p.email.lower() not in have]
        it.dirty = True


def preset_from(values: dict, name: str, preset_id: str | None = None) -> Preset:
    p = Preset(name=name)
    if preset_id:
        p.id = preset_id
    p.category_id = values.get("category", "")
    p.cost_center_id = values.get("cost", "")
    p.tags = {k[4:]: v for k, v in values.items() if k.startswith("tag:") and v}
    p.comment = values.get("comment", "")
    p.participants = values.get("participants", [])
    return p


def preset_values(p: Preset) -> dict:
    out: dict = {}
    if p.category_id:
        out["category"] = p.category_id
    if p.cost_center_id:
        out["cost"] = p.cost_center_id
    for d, o in p.tags.items():
        out["tag:" + d] = o
    if p.comment:
        out["comment"] = p.comment
    if p.participants:
        out["participants"] = p.participants
    return out


class PresetsDialog(QDialog):
    """Create, edit, duplicate, delete and apply project/trip presets."""

    def __init__(self, cfg: CompanyConfig, fo: FormOptions | None, store: Store):
        super().__init__()
        self.setWindowTitle("Project and trip presets")
        self.setMinimumWidth(420)
        self.cfg, self.fo, self.store = cfg, fo, store
        self.applied: Preset | None = None
        self.list = QListWidget()
        row = QHBoxLayout()
        self.btns = {}
        for name in ("New", "Edit", "Duplicate", "Delete"):
            b = QPushButton(name)
            row.addWidget(b)
            self.btns[name] = b
        self.apply_btn = QPushButton("Apply to selected receipts", objectName="Primary")
        lay = QVBoxLayout(self)
        lay.addWidget(self.list)
        lay.addLayout(row)
        lay.addWidget(self.apply_btn)
        self.btns["New"].clicked.connect(self._new)
        self.btns["Edit"].clicked.connect(self._edit)
        self.btns["Duplicate"].clicked.connect(self._dup)
        self.btns["Delete"].clicked.connect(self._delete)
        self.apply_btn.clicked.connect(self._apply)
        self._reload()

    def _reload(self):
        self.list.clear()
        for p in self.store.load_presets():
            it = QListWidgetItem(p.name)
            it.setData(256, p)
            self.list.addItem(it)

    def _current(self) -> Preset | None:
        it = self.list.currentItem()
        return it.data(256) if it else None

    def _editor(self, p: Preset | None, title: str):
        name, ok = QInputDialog.getText(self, title, "Preset name", QLineEdit.EchoMode.Normal, p.name if p else "")
        if not ok or not name.strip():
            return
        dlg = FieldPicker(f"{title}: {name}", self.cfg, self.fo, self.store, p or Preset(name=name))
        if dlg.exec():
            self.store.save_preset(preset_from(dlg.chosen(), name.strip(), p.id if p and title == "Edit preset" else None))
            self._reload()

    def _new(self):
        self._editor(None, "New preset")

    def _edit(self):
        if self._current():
            self._editor(self._current(), "Edit preset")

    def _dup(self):
        p = self._current()
        if p:
            self.store.save_preset(preset_from(preset_values(p), p.name + " (copy)"))
            self._reload()

    def _delete(self):
        p = self._current()
        if p and QMessageBox.question(self, "Delete preset", f"Delete “{p.name}”?") == QMessageBox.StandardButton.Yes:
            self.store.delete_preset(p.id)
            self._reload()

    def _apply(self):
        self.applied = self._current()
        if self.applied:
            self.accept()


def stale_preset_values(p: Preset, fo: FormOptions | None) -> list[str]:
    """Preset values no longer offered by Perk (validated before use)."""
    if not fo:
        return []
    bad = []
    if p.category_id and fo.categories and not fo.name_of("categories", p.category_id):
        bad.append("category")
    if p.cost_center_id and fo.cost_objects and not fo.name_of("cost_objects", p.cost_center_id):
        bad.append("cost object")
    for d, o in p.tags.items():
        if fo.tags.get(d) and not fo.name_of("tag", o, d):
            bad.append("a tag option")
    return bad
