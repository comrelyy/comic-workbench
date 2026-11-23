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
    store.save_chapter(st)
    store.save_chapter(st)
    assert len(list((root / "abc").glob("workbench-backup-*.json"))) >= 1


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
