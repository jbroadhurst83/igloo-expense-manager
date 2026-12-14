"""Bulk edit dialog. Only fields the employee ticks are changed."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QPlainTextEdit, QVBoxLayout,
)

from ..company import CompanyConfig
from ..models import ExpenseItem, FormOptions
from ..store import Store
from .form import ParticipantsEditor, fill_combo, searchable


class FieldPicker(QDialog):
    """Shared grid of 'apply this field?' checkboxes + editors."""

    def __init__(self, title: str, cfg: CompanyConfig, fo: FormOptions | None, store: Store):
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

        self.category = searchable(QComboBox())
        fill_combo(self.category, self.fo.categories, "")
        add("category", "Category", self.category)
        self.cost = searchable(QComboBox())
        fill_combo(self.cost, self.fo.cost_objects, "")
        add("cost", "Cost object", self.cost)
        self.tag_combos = {}
        for tf in cfg.tag_fields:
            cb = searchable(QComboBox())
            fill_combo(cb, self.fo.tags.get(tf.dimension, []), "", "Add…")
            self.tag_combos[tf.dimension] = cb
            add("tag:" + tf.dimension, tf.label, cb)
        self.comment = QPlainTextEdit()
        self.comment.setFixedHeight(60)
        add("comment", "Comments", self.comment)
        self.participants = ParticipantsEditor(lambda: store)
        add("participants", "Participants", self.participants)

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
