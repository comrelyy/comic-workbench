import json

import pytest

from wb import gen, llm, store

GOOD = {
    "characters": [{"name": "林夏", "description": "短发少女"},
                   {"name": "陈远", "description": "高个少年"}],
    "pages": [
        {"name": "Rainy Day", "characters": ["林夏"],
         "panels": [{"text": "下雨了", "source": "天下起了雨。"}]},
        {"name": "第二页", "characters": ["林夏", "陈远"],
         "panels": [{"text": "递伞", "source": "他递来一把伞。"}]},
    ],
}
GOOD_TEXT = "说明\n```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```\n结束"
PROFILE = {"base_url": "http://x/v1", "model": "m"}
TPL = {"storyboard": "SB", "page_prompt": "PP", "character_prompt": "CP"}


@pytest.fixture(autouse=True)
def chapter(tmp_path, monkeypatch):
    monkeypatch.setenv("COMIC_ROOT", str(tmp_path))
    store.create_chapter("ch1", "章", "天下起了雨。他递来一把伞。")
    return tmp_path / "ch1"


def fake_chat(monkeypatch, reply):
    calls = []

    def chat(profile, system, user, timeout=600):
        calls.append((system, user))
        return reply

    monkeypatch.setattr(llm, "chat", chat)
    return calls


def test_parse_storyboard_fenced():
    assert gen.parse_storyboard(GOOD_TEXT) == GOOD


def test_parse_storyboard_unfenced_and_bad_schema():
    assert gen.parse_storyboard(json.dumps(GOOD)) == GOOD
    with pytest.raises(ValueError):
        gen.parse_storyboard(json.dumps({"characters": [], "pages": [{"name": "a"}]}))


def test_storyboard_invalid_keeps_state(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    files = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in chapter.rglob("*") if p.is_file()}
    fake_chat(monkeypatch, "不是json")
    with pytest.raises(ValueError):
        gen.generate_storyboard("ch1", PROFILE, TPL)
    now = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in chapter.rglob("*") if p.is_file()}
    assert now == files


def test_generate_storyboard_ids(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    st = gen.generate_storyboard("ch1", PROFILE, TPL)
    assert [c["id"] for c in st["characters"]] == ["c1", "c2"]
    assert st["characters"][0]["ref_image"] is None
    assert st["characters"][0]["uploads"] == []
    p = st["pages"][0]
    assert p["no"] == 1 and p["characters"] == ["c1"]
    assert p["name"] == "rainy-day"
    assert st["pages"][1]["name"] == "p2"
    assert st["pages"][1]["characters"] == ["c1", "c2"]
    assert p["prompt"] == "" and p["settings"] == {} and p["versions"] == []
    assert store.load_chapter("ch1") == st
    assert (chapter / "storyboard.md").exists()


def test_style_goes_to_model_not_prompt(chapter, monkeypatch):
    calls = fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    st = store.load_chapter("ch1")
    st["defaults"]["style"] = "水彩"
    store.save_chapter(st)
    calls = fake_chat(monkeypatch, "PROMPT X")
    out = gen.generate_page_prompt("ch1", 1, PROFILE, TPL)
    assert "水彩" in calls[0][1] and "天下起了雨。" in calls[0][1]
    assert "短发少女" in calls[0][1]
    assert out == "PROMPT X"
    assert store.load_chapter("ch1")["pages"][0]["prompt"] == "PROMPT X"
    assert (chapter / "prompts" / "01-page-rainy-day.md").read_text(encoding="utf-8") == "PROMPT X"


def test_page_prompt_backup(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    fake_chat(monkeypatch, "P1")
    gen.generate_page_prompt("ch1", 1, PROFILE, TPL)
    fake_chat(monkeypatch, "P2")
    gen.generate_page_prompt("ch1", 1, PROFILE, TPL)
    names = [p.name for p in (chapter / "prompts").iterdir()]
    assert len([n for n in names if "-backup-" in n]) == 1


def test_character_prompt(monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    calls = fake_chat(monkeypatch, "SHEET")
    assert gen.generate_character_prompt("ch1", "c2", PROFILE, TPL) == "SHEET"
    assert "高个少年" in calls[0][1]
    assert store.load_chapter("ch1")["characters"][1]["sheet_prompt"] == "SHEET"


def test_page_style_overrides_default(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    st = store.load_chapter("ch1")
    st["defaults"]["style"] = "水彩"
    st["pages"][0]["settings"]["style"] = "赛博"
    st["pages"][1]["settings"]["style"] = ""
    store.save_chapter(st)
    calls = fake_chat(monkeypatch, "P")
    gen.generate_page_prompt("ch1", 1, PROFILE, TPL)
    gen.generate_page_prompt("ch1", 2, PROFILE, TPL)
    assert "风格：赛博" in calls[0][1] and "水彩" not in calls[0][1]
    assert "风格：水彩" in calls[1][1]


def test_storyboard_writes_characters_md_with_backup(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    cdir = chapter / "characters"
    cdir.mkdir()
    (cdir / "characters.md").write_text("旧的", encoding="utf-8")
    gen.generate_storyboard("ch1", PROFILE, TPL)
    md = (cdir / "characters.md").read_text(encoding="utf-8")
    assert "林夏" in md and "短发少女" in md and "陈远" in md and "参考图" in md
    (bak,) = cdir.glob("characters-backup-*.md")
    assert bak.read_text(encoding="utf-8") == "旧的"


def test_parse_storyboard_think_preamble_falls_back_to_brace_span():
    body = json.dumps(GOOD, ensure_ascii=False)
    for text in (f"<think>先想想再说</think>\n{body}\n完毕",
                 f"```json\n{{broken\n```\n```json\n{body}\n```"):
        assert gen.parse_storyboard(text) == GOOD
    with pytest.raises(ValueError):
        gen.parse_storyboard("<think>nothing</think> no json here")
