"""Checks run before anything is saved to Perk."""
from __future__ import annotations

import datetime as dt
import os

from .company import CompanyConfig
from .models import ExpenseItem, FormOptions
from .service import MAX_RECEIPT_BYTES, RECEIPT_TYPES


def file_problems(path: str) -> list[str]:
    ext = os.path.splitext(path)[1].lower()
    if ext not in RECEIPT_TYPES:
        return [f"Perk accepts PDF, JPG, PNG, HEIC or WEBP receipts, not {ext or 'this file type'}."]
    if not os.path.isfile(path) or not os.access(path, os.R_OK):
        return ["The receipt file is missing or can't be read."]
    if os.path.getsize(path) > MAX_RECEIPT_BYTES:
        return ["The receipt is larger than Perk's 10 MB limit."]
    return []


def receipt_problems(item: ExpenseItem, fo: FormOptions | None) -> list[str]:
    errs: list[str] = []
    if not item.merchant.strip():
        errs.append("Perk couldn't read the merchant. Please add it.")
    try:
        d = dt.date.fromisoformat(item.expense_date)
        if d > dt.date.today() + dt.timedelta(days=1):
            errs.append("Date is in the future.")
    except ValueError:
        errs.append("Perk couldn't read the date. Please add it.")
    if item.total_amount is None or item.total_amount <= 0:
        errs.append("Perk couldn't read the amount. Please add it.")
    if not item.currency:
        errs.append("Currency is required.")
    elif fo and fo.currencies and item.currency not in fo.currencies:
        errs.append(f"Currency {item.currency} isn't enabled in Perk.")
    return errs


def validate(item: ExpenseItem, fo: FormOptions | None, cfg: CompanyConfig) -> list[str]:
    """Problems that block saving to Perk. Empty list means ready."""
    errs: list[str] = []
    if not item.perk_expense_id:
        errs += file_problems(item.path)
    if item.read_by_perk:   # receipt details come from Perk; only check them once it has read them
        errs += receipt_problems(item, fo)
    if cfg.require_category:
        if not item.category_id:
            errs.append("Category is required.")
        elif fo and fo.categories and not fo.name_of("categories", item.category_id):
            errs.append("Category is no longer available in Perk.")
    if cfg.require_cost_object:
        if not item.cost_center_id:
            errs.append("Cost object is required.")
        elif fo and fo.cost_objects and not fo.name_of("cost_objects", item.cost_center_id):
            errs.append("Cost object is no longer available in Perk.")
    if not item.category_id and item.saved_category_id:
        errs.append("Category is already set in Perk and can't be cleared from here. Choose another, or clear it in Perk.")
    if not item.cost_center_id and item.saved_cost_center_id:
        errs.append("Cost object is already set in Perk and can't be cleared from here. Choose another, or clear it in Perk.")
    for tf in cfg.tag_fields:
        val = item.tags.get(tf.dimension, "")
        if tf.required and not val:
            errs.append(f"{tf.label} is required.")
        if not val and item.saved_tags.get(tf.dimension):
            errs.append(f"{tf.label} is already set in Perk and can't be cleared from here. "
                        "Choose another option, or clear it in Perk.")
        if val and fo and fo.tags.get(tf.dimension) and not fo.name_of("tag", val, tf.dimension):
            errs.append(f"{tf.label}: the selected option is no longer available in Perk.")
    if cfg.require_comment and not item.comment.strip():
        errs.append("Comments are required.")
    if len(item.comment) > 500:
        errs.append("Comments must be 500 characters or fewer.")
    return errs
