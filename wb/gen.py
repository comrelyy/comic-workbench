"""Storyboard, character sheet and page prompt generation."""
import json
import re

from wb import images, llm, store

_FENCE = re.compile(r"```json\s*(.*?)```", re.S)
_SLUG = re.compile(r"[^a-z0-9]+")


def _chat(profile: dict, system: str, user: str) -> str:
    """llm.chat with every model-side failure (network, timeout, malformed reply) as LLMError.

    Only this call is wrapped, so local disk errors elsewhere are not mistaken for model errors."""
    try:
        return llm.chat(profile, system, user)
    except llm.LLMError:
        raise
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        raise llm.LLMError(f"{type(e).__name__}: {e}") from e


def parse_storyboard(text: str) -> dict:
    # first fenced block that parses, else the whole reply, else the first "{" .. last "}" span
    # (covers <think>…</think> preambles from reasoning models)
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    if "{" in text:
        candidates.append(text[text.index("{"):text.rindex("}") + 1] if "}" in text else "")
    err = None
    for c in candidates:
        try:
            data = json.loads(c)
            break
        except json.JSONDecodeError as e:
            err = err or e
    else:
        raise ValueError(f"storyboard is not valid JSON: {err}") from err
    _validate(data)
    return data


def _is_list_of(v, check) -> bool:
    return isinstance(v, list) and all(check(x) for x in v)


def _str_keys(x, *keys) -> bool:
    return isinstance(x, dict) and all(isinstance(x.get(k), str) for k in keys)


def _validate(data) -> None:
    ok = (
        isinstance(data, dict)
        and _is_list_of(data.get("characters"), lambda c: _str_keys(c, "name", "description"))
        and _is_list_of(data.get("pages"), lambda p: (
            _str_keys(p, "name")
            and _is_list_of(p.get("characters"), lambda n: isinstance(n, str))
            and _is_list_of(p.get("panels"), lambda q: _str_keys(q, "text", "source"))))
    )
    if not ok:
        raise ValueError("storyboard does not match schema")


def _page_slug(name: str, no: int) -> str:
    s = _SLUG.sub("-", name.lower()).strip("-")
    return s if s and store.SLUG_RE.match(s) else f"p{no}"


def _build_state(state: dict, data: dict) -> None:
    chars = [{"id": f"c{i}", "name": c["name"], "description": c["description"],
              "ref_image": None, "uploads": []}
             for i, c in enumerate(data["characters"], 1)]
    ids = {c["name"]: c["id"] for c in chars}
    pages = []
    for no, p in enumerate(data["pages"], 1):
        unknown = [n for n in p["characters"] if n not in ids]
        if unknown:
            raise ValueError(f"page {no} references unknown characters: {unknown}")
        pages.append({"no": no, "name": _page_slug(p["name"], no),
                      "characters": [ids[n] for n in p["characters"]],
                      "panels": p["panels"], "prompt": "", "settings": {}, "versions": []})
    state["characters"], state["pages"] = chars, pages


def _storyboard_md(state: dict) -> str:
    lines = [f"# {state['title']}", "", "## 角色", ""]
    for c in state["characters"]:
        lines.append(f"- {c['id']} {c['name']}：{c['description']}")
    names = {c["id"]: c["name"] for c in state["characters"]}
    for p in state["pages"]:
        lines += ["", f"## 第 {p['no']} 页 {p['name']}",
                  "出场：" + "、".join(names[c] for c in p["characters"]), ""]
        for i, q in enumerate(p["panels"], 1):
            lines += [f"{i}. {q['text']}", f"   > {q['source']}"]
    return "\n".join(lines) + "\n"


def write_characters_md(state: dict) -> None:
    """Human-readable characters/characters.md; rewritten (old one backed up) only when it changes."""
    lines = [f"# {state.get('title', state['slug'])} 角色", ""]
    for c in state["characters"]:
        if not isinstance(c, dict):
            continue
        lines += [f"## {c.get('name') or c.get('id', '')}（{c.get('id', '')}）", "",
                  f"描述：{c.get('description') or ''}", f"参考图：{c.get('ref_image') or '无'}", ""]
    text = "\n".join(lines)
    f = store.comic_root() / state["slug"] / "characters" / "characters.md"
    if f.exists() and f.read_text(encoding="utf-8") == text:
        return
    f.parent.mkdir(exist_ok=True)
    store.backup(f)
    f.write_text(text, encoding="utf-8")


def _style_line(state: dict, page: dict = None) -> str:
    style = (page or {}).get("settings", {}).get("style") or state["defaults"].get("style", "")
    return f"风格：{style}"


def generate_storyboard(slug: str, profile: dict, templates: dict) -> dict:
    d = store.comic_root() / slug
    state = store.load_chapter(slug)
    source = (d / "source.txt").read_text(encoding="utf-8")
    reply = _chat(profile, templates["storyboard"], f"{source}\n\n{_style_line(state)}")
    data = parse_storyboard(reply)
    _build_state(state, data)
    md = d / "storyboard.md"
    store.backup(md)
    md.write_text(_storyboard_md(state), encoding="utf-8")
    store.save_chapter(state)
    write_characters_md(state)
    return state


def write_prompt_md(slug: str, page: dict) -> None:
    """prompts/NN-page-<name>.md holds the page prompt verbatim; the old file is backed up first."""
    f = store.comic_root() / slug / "prompts" / f"{images.page_stem(page)}.md"
    f.parent.mkdir(exist_ok=True)
    store.backup(f)
    f.write_bytes(page["prompt"].encode("utf-8"))


def generate_page_prompt(slug: str, no: int, profile: dict, templates: dict) -> str:
    state = store.load_chapter(slug)
    page = next(p for p in state["pages"] if p["no"] == no)
    by_id = {c["id"]: c for c in state["characters"]}
    panels = "\n".join(f"第{i}格：{q['text']}\n原文：{q['source']}"
                       for i, q in enumerate(page["panels"], 1))
    chars = "\n".join(f"{by_id[c]['name']}：{by_id[c]['description']}" for c in page["characters"])
    user = f"{panels}\n\n出场角色：\n{chars}\n\n{_style_line(state, page)}"
    out = _chat(profile, templates["page_prompt"], user)
    page["prompt"] = out
    write_prompt_md(slug, page)
    store.save_chapter(state)
    return out


def generate_character_prompt(slug: str, cid: str, profile: dict, templates: dict) -> str:
    state = store.load_chapter(slug)
    char = next(c for c in state["characters"] if c["id"] == cid)
    user = f"{char['name']}：{char['description']}\n\n{_style_line(state)}"
    out = _chat(profile, templates["character_prompt"], user)
    char["sheet_prompt"] = out
    store.save_chapter(state)
    return out
