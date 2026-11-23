import re

import pytest
from PIL import Image

from wb import images, store


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("COMIC_ROOT", str(tmp_path))
    return tmp_path


def solid(path, color, size=(40, 60)):
    Image.new("RGB", size, color).save(path)
    return path


def make_state(slug="ch", nos=(1,)):
    (store.comic_root() / slug).mkdir(parents=True, exist_ok=True)
    return {"slug": slug, "pages": [
        {"no": n, "name": f"p{n}", "versions": []} for n in nos]}


def test_compose_two(tmp_path):
    a = solid(tmp_path / "a.png", (255, 0, 0), (100, 200))
    b = solid(tmp_path / "b.png", (0, 255, 0), (50, 50))
    out = images.compose_refs([a, b], tmp_path / "out.png")
    with Image.open(out) as im:
        assert im.size == (512 + 1024, 1024)


def test_first_version_becomes_current(root):
    state = make_state()
    d = root / "ch"
    src = [solid(root / "t1.png", (1, 2, 3)), solid(root / "t2.png", (4, 5, 6))]
    images.add_versions(state, 1, src, seed=7)
    page = state["pages"][0]
    assert len(page["versions"]) == 2
    assert page["current"] == page["versions"][0]["file"]
    assert page["versions"][0]["file"].endswith("-1.png")
    assert page["versions"][1]["file"].endswith("-2.png")
    assert page["versions"][0]["seed"] == 7 and page["versions"][0]["created"]
    assert all((d / v["file"]).exists() for v in page["versions"])
    assert not src[0].exists()
    # second call does not change current
    images.add_versions(state, 1, [solid(root / "t3.png", (9, 9, 9))], seed=8)
    assert page["current"] == page["versions"][0]["file"]


def test_set_current_backs_up_previous(root):
    state = make_state()
    d = root / "ch"
    images.add_versions(state, 1, [solid(root / "t1.png", (255, 0, 0)),
                                   solid(root / "t2.png", (0, 0, 255))], seed=1)
    v1, v2 = [v["file"] for v in state["pages"][0]["versions"]]
    images.set_current(state, "ch", 1, v1)
    images.set_current(state, "ch", 1, v2)
    assert state["pages"][0]["current"] == v2
    with Image.open(d / "01-page-p1.png") as im:
        assert im.convert("RGB").getpixel((0, 0)) == (0, 0, 255)
    assert len(list(d.glob("01-page-p1-backup-*.png"))) == 2  # auto-current, v1, v2


def test_set_current_unknown_file(root):
    state = make_state()
    with pytest.raises(ValueError):
        images.set_current(state, "ch", 1, "nope.png")


def _two_pages(root):
    state = make_state(nos=(2, 1))
    for n, c in ((1, (255, 0, 0)), (2, (0, 255, 0))):
        images.add_versions(state, n, [solid(root / f"t{n}.png", c)], seed=n)
        images.set_current(state, "ch", n, next(
            p for p in state["pages"] if p["no"] == n)["current"])
    return state


def test_pdf_order_and_backup(root):
    state = _two_pages(root)
    out = images.build_pdf(state, "ch")
    assert out == root / "ch" / "ch.pdf" and out.stat().st_size > 0
    assert len(re.findall(rb"/Type\s*/Page\b(?!s)", out.read_bytes())) == 2
    images.build_pdf(state, "ch")
    assert len(list((root / "ch").glob("ch-backup-*.pdf"))) == 1


def test_pdf_missing_current(root):
    state = make_state(nos=(1, 2))
    images.add_versions(state, 1, [solid(root / "t.png", (1, 1, 1))], seed=1)
    images.set_current(state, "ch", 1, state["pages"][0]["current"])
    with pytest.raises(ValueError, match=r"pages_without_current: \[2\]"):
        images.build_pdf(state, "ch")
    assert not (root / "ch" / "ch.pdf").exists()


def test_pdf_after_add_versions_only(root):
    state = make_state()
    images.add_versions(state, 1, [solid(root / "t.png", (5, 6, 7))], seed=1)
    assert (root / "ch" / "01-page-p1.png").exists()
    out = images.build_pdf(state, "ch")
    assert len(re.findall(rb"/Type\s*/Page\b(?!s)", out.read_bytes())) == 1
