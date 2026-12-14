"""Company form configuration: which Perk tag dimensions are which fields.

Perk MCP returns tag *options* live but not the label of each tag dimension, so
the labels are deployment configuration. Defaults below match Igloo Vision's
Perk form (verified 2026-12-10). An admin can override them with company.json
in the app data folder. Default *options* are matched by name against the live
list at run time, never by hardcoded option id.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .uber_mail import UberRules


@dataclass
class TagField:
    key: str
    label: str
    dimension: str
    required: bool = False
    default_option_name: str = ""
    help: str = ""


@dataclass
class CompanyConfig:
    tag_fields: list[TagField] = field(default_factory=list)
    require_comment: bool = True
    require_category: bool = True
    require_cost_object: bool = True
    uber: UberRules = field(default_factory=UberRules)   # business/personal wording, payment option

    def field(self, key: str) -> TagField | None:
        return next((f for f in self.tag_fields if f.key == key), None)


DEFAULT = CompanyConfig(
    tag_fields=[
        TagField(
            key="card_used",
            label="Expense Type - Company Card used?",
            dimension="781667f6-9229-4720-9dd8-6cf4ffe18360",
            default_option_name="Company Credit Card",
            help="What type of card was used",
        ),
        TagField(
            key="non_project_travel",
            label="Non-project Travel",
            dimension="be2245cb-fa8d-40b2-94a7-e41658cd6cb6",
            help="If project name is N/A please attribute your spend to one of these options",
        ),
        TagField(
            key="project",
            label="Project Name",
            dimension="0fed325f-f7e3-4351-8359-52ae5384c7ca",
            help="Enter a project reference. If a project is missing, contact the finance team.",
        ),
    ]
)


def load(data_dir: Path) -> CompanyConfig:
    path = data_dir / "company.json"
    if not path.exists():
        return DEFAULT
    raw = json.loads(path.read_text(encoding="utf-8"))
    return CompanyConfig(
        tag_fields=[TagField(**t) for t in raw.get("tag_fields", [])] or DEFAULT.tag_fields,
        require_comment=raw.get("require_comment", True),
        require_category=raw.get("require_category", True),
        require_cost_object=raw.get("require_cost_object", True),
        uber=UberRules.from_dict(raw.get("uber")),
    )
