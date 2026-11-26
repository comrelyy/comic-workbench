import json
from datetime import datetime

import pytest

from wb import store


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("COMIC_ROOT", str(tmp_path))
    return tmp_path


def test_create_and_load(root):
    store.create_chapter("fever-night-piggyback-wb", "高烧夜", "正文")
    d = root / "fever-night-piggyback-wb"
    assert (d / "source.txt").read_text(encoding="utf-8") == "正文"
    st = store.load_chapter("fever-night-piggyback-wb")
    assert st["title"] == "高烧夜"
    assert st["characters"] == [] and st["pages"] == []
    df = st["defaults"]
    assert df["width"] == 832 and df["steps"] == 40
    assert df["seed"] == 20261121 and df["negative"] == ""
    assert df["mode"] == "turbo"


@pytest.mark.parametrize("slug", ["高烧夜", "A-b", "a--b"])
def test_bad_slug(slug):
    with pytest.raises(ValueError):
        store.create_chapter(slug, "t", "x")


def test_existing_dir_rejected(root):
    (root / "abc").mkdir()
    with pytest.raises(FileExistsError):
        store.create_chapter("abc", "t", "x")
    assert list((root / "abc").iterdir()) == []


def test_save_backs_up(root):
    st = store.create_chapter("abc", "t", "x")
    first = dict(st)
    st["title"] = "second"
    store.save_chapter(st)
    st2 = dict(st, title="third")
    store.save_chapter(st2)
    backups = sorted((root / "abc").glob("workbench-backup-*.json"))
    assert len(backups) == 2
    titles = sorted(json.loads(b.read_text(encoding="utf-8"))["title"] for b in backups)
    assert titles == ["second", "t"]
    assert json.loads((root / "abc" / "workbench.json").read_text(encoding="utf-8"))["title"] == "third"
    assert first["title"] == "t"


def test_backup_same_second_gets_suffix(root, monkeypatch):
    class FixedDT:
        @staticmethod
        def now():
            return datetime(2026, 11, 23, 10, 0, 0)

    monkeypatch.setattr(store, "datetime", FixedDT)
    f = root / "a.json"
    f.write_text("v1", encoding="utf-8")
    b1 = store.backup(f)
    f.write_text("v2", encoding="utf-8")
    b2 = store.backup(f)
    f.write_text("v3", encoding="utf-8")
    b3 = store.backup(f)
    assert b1.name == "a-backup-20261123-100000.json"
    assert b2.name == "a-backup-20261123-100000-2.json"
    assert b3.name == "a-backup-20261123-100000-3.json"
    assert [b.read_text() for b in (b1, b2, b3)] == ["v1", "v2", "v3"]
    assert store.backup(root / "missing.json") is None


def test_list_legacy(root):
    old = root / "old"
    old.mkdir()
    (old / "01-page-a.png").write_bytes(b"x")
    (old / "01-page-a-backup-20261120-163827.png").write_bytes(b"x")
    (old / "old.pdf").write_bytes(b"x")
    item = next(c for c in store.list_chapters() if c["slug"] == "old")
    assert item["editable"] is False and item["title"] == "old"
    assert store.legacy_files("old") == {"images": ["01-page-a.png"], "pdfs": ["old.pdf"]}


def test_list_library(root):
    a = root / "character-library" / "x"
    a.mkdir(parents=True)
    (a / "reference.png").write_bytes(b"x")
    (a / "character.md").write_text("desc", encoding="utf-8")
    (root / "character-library" / "y").mkdir()
    assert store.list_library() == [
        {"name": "x", "description": "desc",
         "image": "character-library/x/reference.png"}]


def test_write_state_is_atomic(root, monkeypatch):
    import os
    st = store.create_chapter("abc", "t", "x")
    wb = root / "abc" / "workbench.json"
    before = wb.read_bytes()
    seen = []

    def boom(src, dst):
        seen.append((os.fspath(src), os.fspath(dst)))
        raise OSError("disk full")
    monkeypatch.setattr(store.os, "replace", boom)
    with pytest.raises(OSError):
        store.save_chapter(dict(st, title="new"))
    assert wb.read_bytes() == before  # a failed write never leaves a truncated workbench.json
    (src, dst), = seen
    assert os.path.dirname(src) == str(root / "abc") and dst == str(wb)
    monkeypatch.undo()
    monkeypatch.setenv("COMIC_ROOT", str(root))
    store.save_chapter(dict(st, title="new"))
    assert store.load_chapter("abc")["title"] == "new"
    assert sorted(p.name for p in (root / "abc").iterdir() if "backup" not in p.name) == ["source.txt", "workbench.json"]


def test_list_chapters_marks_corrupt_instead_of_failing(root):
    store.create_chapter("good", "好", "x")
    (root / "bad").mkdir()
    (root / "bad" / "workbench.json").write_text('{"title": "trunc', encoding="utf-8")
    assert store.list_chapters() == [
        {"slug": "bad", "title": "bad", "editable": False, "error": "corrupt"},
        {"slug": "good", "title": "好", "editable": True}]
