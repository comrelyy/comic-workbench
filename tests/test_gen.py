import json

import pytest

from wb import gen, llm, store

GOOD = {
    "characters": [{"name": "林夏", "description": "短发少女"},
                   {"name": "陈远", "description": "高个少年"}],
    "pages": [
        {"name": "Rainy Day", "characters": ["林夏"],
         "panels": [{"source": "天下起了雨。", "shot": "远景", "action": "雨落在街上",
                     "contact": "", "expression": "", "scene": "街道", "dialogue": ""}]},
        {"name": "第二页", "characters": ["林夏", "陈远"],
         "panels": [{"source": "他递来一把伞。", "shot": "中景", "action": "他递来一把伞",
                     "contact": "手指碰到她的手", "expression": "", "scene": "", "dialogue": "「拿着。」"}]},
    ],
}
GOOD_TEXT = "说明\n```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```\n结束"
PROFILE = {"base_url": "http://x/v1", "model": "m"}
TPL = {"storyboard": "SB", "character_prompt": "CP"}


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
    missing = json.loads(json.dumps(GOOD))
    del missing["pages"][0]["panels"][0]["contact"]
    with pytest.raises(ValueError):
        gen.parse_storyboard(json.dumps(missing))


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
    assert p["panels"] == [{"text": "景别：远景\n动作：雨落在街上\n场景：街道", "source": "天下起了雨。"}]
    assert st["pages"][1]["panels"][0]["text"] == "景别：中景\n动作：他递来一把伞\n接触：手指碰到她的手\n台词：「拿着。」"
    assert store.load_chapter("ch1") == st
    assert (chapter / "storyboard.md").exists()


def no_chat(monkeypatch):
    def chat(*a, **k):
        raise AssertionError("page prompt must not call the model")
    monkeypatch.setattr(llm, "chat", chat)


def test_page_prompt_assembled_without_model(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    st = store.load_chapter("ch1")
    st["defaults"]["style"] = "水彩"
    st["characters"][0]["description"] = "短发少女，穿白色睡裙"
    store.save_chapter(st)
    no_chat(monkeypatch)
    out = gen.generate_page_prompt("ch1", 2)
    assert out == ("9:16 竖版漫画页，共1格，按格号从上到下、从左到右排列。\n风格：水彩\n\n角色：\n"
                   "林夏：短发少女，穿白色睡裙\n陈远：高个少年\n\n第1格\n"
                   "景别：中景\n动作：他递来一把伞\n接触：手指碰到她的手\n台词：「拿着。」")
    assert store.load_chapter("ch1")["pages"][1]["prompt"] == out
    assert (chapter / "prompts" / "02-page-p2.md").read_text(encoding="utf-8") == out


def test_page_prompt_uses_hand_edited_panel_text_and_ref_line(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    st = store.load_chapter("ch1")
    st["pages"][0]["panels"][0]["text"] = "手改的格子"
    st["characters"][0]["ref_image"] = "characters/c1.png"
    store.save_chapter(st)
    no_chat(monkeypatch)
    out = gen.generate_page_prompt("ch1", 1)
    assert "人物的脸型和发型以参考图为准。" in out and out.endswith("第1格\n手改的格子")
    assert "风格" not in out
    with pytest.raises(StopIteration):
        gen.generate_page_prompt("ch1", 9)


def test_page_prompt_backup(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    gen.generate_page_prompt("ch1", 1)
    st = store.load_chapter("ch1")
    st["pages"][0]["panels"][0]["text"] = "改过"
    store.save_chapter(st)
    gen.generate_page_prompt("ch1", 1)
    names = [p.name for p in (chapter / "prompts").iterdir()]
    assert len([n for n in names if "-backup-" in n]) == 1


def test_page_style_overrides_default(chapter, monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    st = store.load_chapter("ch1")
    st["defaults"]["style"] = "水彩"
    st["pages"][0]["settings"]["style"] = "赛博"
    st["pages"][1]["settings"]["style"] = ""
    store.save_chapter(st)
    a, b = gen.generate_page_prompt("ch1", 1), gen.generate_page_prompt("ch1", 2)
    assert "风格：赛博" in a and "水彩" not in a
    assert "风格：水彩" in b


def test_character_prompt(monkeypatch):
    fake_chat(monkeypatch, GOOD_TEXT)
    gen.generate_storyboard("ch1", PROFILE, TPL)
    calls = fake_chat(monkeypatch, "SHEET")
    assert gen.generate_character_prompt("ch1", "c2", PROFILE, TPL) == "SHEET"
    assert "高个少年" in calls[0][1]
    assert store.load_chapter("ch1")["characters"][1]["sheet_prompt"] == "SHEET"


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
