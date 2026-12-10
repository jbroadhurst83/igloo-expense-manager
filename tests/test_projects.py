from pathlib import Path

from igloo_app.company import DEFAULT
from igloo_app.models import ExpenseItem, FormOptions, Option, Stage
from igloo_app.projects import (
    Project, assign, auto_assign, file_as_submitted, file_into_project, folder_name, guess_perk_project, problems,
)
from igloo_app.store import Store

PROJ_DIM = DEFAULT.field("project").dimension
FO = FormOptions(tags={PROJ_DIM: [Option("o1", "IGV1146"), Option("o2", "IGV1127"), Option("o3", "MK153")]})


def read_item(tmp_path, date="2026-11-03", name="r.jpg"):
    f = tmp_path / name
    f.write_bytes(b"x")
    return ExpenseItem(path=str(f), sha256="h", expense_date=date, stage=Stage.READ_BY_PERK, base_dir=str(tmp_path))


def test_guess_perk_project_from_name():
    assert guess_perk_project("IGV-1127 Monash", FO, DEFAULT) == "o2"
    assert guess_perk_project("MK153 Expo", FO, DEFAULT) == "o3"
    assert guess_perk_project("Sydney office", FO, DEFAULT) == ""


def test_guess_prefers_exact_code_over_shorter_prefix():
    from igloo_app.models import FormOptions, Option
    fo = FormOptions(tags={PROJ_DIM: [Option("short", "IGV112"), Option("exact", "IGV1127")]})
    assert guess_perk_project("IGV-1127 Monash", fo, DEFAULT) == "exact"
    assert guess_perk_project("IGV1127Monash", fo, DEFAULT) == "exact"
    only_short = FormOptions(tags={PROJ_DIM: [Option("short", "IGV112")]})
    assert guess_perk_project("IGV-1127 Monash", only_short, DEFAULT) == ""


def test_auto_assign_by_date_sets_tag_and_comment(tmp_path):
    p = Project("IGV-1127 Monash", "2026-11-01", "2026-11-05", perk_project_id="o2")
    it = read_item(tmp_path)
    it.comment = "Dinner with client"
    assert auto_assign(it, [p], DEFAULT) is p
    assert it.project_id == p.id and it.tags[PROJ_DIM] == "o2"
    assert it.comment == "IGV-1127 Monash - Dinner with client"
    assign(it, p, DEFAULT)                       # idempotent comment
    assert it.comment.count("IGV-1127 Monash") == 1


def test_no_assign_outside_dates_or_before_read(tmp_path):
    p = Project("Trip", "2026-11-01", "2026-11-05")
    assert auto_assign(read_item(tmp_path, "2026-11-06"), [p], DEFAULT) is None
    it = read_item(tmp_path)
    it.stage = Stage.IMPORTED
    assert auto_assign(it, [p], DEFAULT) is None


def test_overlapping_projects_ask(tmp_path):
    a, b = Project("A", "2026-11-01", "2026-11-05"), Project("B", "2026-11-03", "2026-11-09")
    it = read_item(tmp_path)
    assert auto_assign(it, [a, b], DEFAULT) is None and "several projects" in it.perk_warnings[0]


def test_files_move_to_project_then_submitted(tmp_path):
    p = Project('IGV-1127 Monash: "day 1"', "2026-11-01", "2026-11-05")
    it = read_item(tmp_path)
    assert file_into_project(it, p) is None
    assert Path(it.path).parent == tmp_path / folder_name(p.name) and Path(it.path).exists()
    assert file_as_submitted(it) is None
    assert Path(it.path).parent == tmp_path / folder_name(p.name) / "Submitted"
    # name clash keeps both
    other = read_item(tmp_path, name="r.jpg")
    file_into_project(other, p)
    file_as_submitted(other)
    assert Path(other.path).name == "r (2).jpg"


def test_project_validation_and_storage(tmp_path):
    assert problems(Project("", "2026-11-05", "2026-11-01"))
    s = Store.for_user(tmp_path, "u")
    s.save_project(Project("IGV-1127 Monash", "2026-11-01", "2026-11-05", perk_project_id="o2"))
    assert s.load_projects()[0].perk_project_id == "o2"
