# -*- coding: utf-8 -*-
import json
import os
import shutil
import unittest

import fixtures as fx
from wb import actions, comfy, config, jobs, layout, library, migrate, picks, prompting, storyboard, store

ROOT = fx.ROOT
SRC = os.path.join(ROOT, "docs_src")
FAKE = None


def setUpModule():
    global FAKE
    os.makedirs(SRC, exist_ok=True)
    for n, t in (("style.md", fx.STYLE_MD), ("characters.md", fx.CHARS_MD), ("wardrobe.md", fx.WARDROBE_MD)):
        open(os.path.join(SRC, n), "w", encoding="utf-8").write(t)
    FAKE = fx.FakeComfy(os.path.join(ROOT, "out"))
    store.write_json(store.path("workflows", "mac", "test.json"), fx.MAC_API)
    store.write_json(store.path("workflows", "mac", "old.json"), fx.OLD_API)
    config.save({"machine": "mac", "comfyui": {"url": FAKE.url, "output_dir": os.path.join(ROOT, "out"),
                                               "workflow_role": "workflows/mac/test.json", "workflow_free": "workflows/mac/test.json"}})
    jobs.load()
    library.create_work("艳遇传说", wid="yanyu")
    w = library.get_work("yanyu")
    w["chapters"] = [{"id": "rent-500", "name": "房租五百"}]
    library.save_work(w)
    library.import_apply(library.import_preview(SRC, "yanyu"), "yanyu")


def tearDownModule():
    FAKE.close()


def mother(cid, outfit=None):
    p = os.path.join(ROOT, "m_%s.png" % cid)
    open(p, "wb").write(fx.tiny_png())
    library.add_ref(cid, p, role="mother")
    if outfit:
        c = library.get_char(cid)
        c["mother_outfit"] = outfit
        library.save_char(c)


def drain(n=20):
    """推进队列：提交 → 假 ComfyUI 完成 → 轮询到结果"""
    for _ in range(n):
        jobs.tick()
        if not FAKE.finish_one() and not any(j["status"] in jobs.ACTIVE for j in jobs.all_jobs() if j.get("kind") != "storyboard"):
            break
    jobs.tick()


class TestComfy(unittest.TestCase):
    def test_detect_mac_workflow(self):
        d = comfy.describe(comfy.detect(fx.MAC_API))
        self.assertTrue(d["refs"])
        self.assertFalse(d["negative"])          # cfg=1
        self.assertIn("cfg", d["negative_why"])

    def test_detect_old_workflow(self):
        cap = comfy.detect(fx.OLD_API)
        self.assertEqual(cap["neg_mode"], "none")  # ConditioningZeroOut
        self.assertFalse(cap["refs"])
        with self.assertRaises(RuntimeError):
            comfy.build(fx.OLD_API, "p", "n", 768, 1344, "x", 5, ["wb/a.png"])

    def test_build_fills_everything(self):
        p, cap = comfy.build(fx.MAC_API, "POS", "NEG", 768, 1344, "PFX", 42, ["wb/a.png", "wb/b.png"])
        enc = p["452"]["inputs"]
        self.assertEqual((enc["prompt"], enc["negative_prompt"]), ("POS", "NEG"))
        self.assertEqual(p[enc["images.image_1"][0]]["inputs"]["image"], "wb/a.png")
        self.assertEqual(p[enc["images.image_2"][0]]["inputs"]["image"], "wb/b.png")
        self.assertEqual((p["456"]["inputs"]["width"], p["456"]["inputs"]["height"]), (768, 1344))
        self.assertEqual(p["458"]["inputs"]["seed"], 42)
        self.assertEqual(p["485"]["inputs"]["filename_prefix"], "PFX")

    def test_ui_format_with_named_widgets(self):
        ui = {"nodes": [{"id": 1, "type": "CLIPTextEncode", "inputs": [], "widgets_values_named": {"text": "a"}},
                        {"id": 2, "type": "Note", "inputs": []}], "links": []}
        api = comfy.to_api(ui)
        self.assertEqual(api, {"1": {"class_type": "CLIPTextEncode", "inputs": {"text": "a"}}})

    def test_translate_errors(self):
        self.assertEqual(comfy.translate("MPS backend out of memory")[2], "stop_ollama")
        self.assertEqual(comfy.translate("something odd")[0], "生成失败")


class TestTiers(unittest.TestCase):
    def setUp(self):
        self.old = config.load()
        cfg = dict(self.old)
        cfg["comfyui"] = dict(cfg["comfyui"], default_tier="lora8", tiers={
            "full": {"label": "full", "workflow": "workflows/mac/qwen21-full.json"},
            "lora8": {"label": "lora8", "workflow": "workflows/mac/test.json"},
            "turbo": {"label": "turbo", "workflow": "workflows/mac/qwen21-turbo.json"}})
        config.save(cfg)

    def tearDown(self):
        config.save(self.old)

    def test_turbo_detected(self):
        d = actions.capability("turbo")
        self.assertTrue(d["ok"] and d["refs"] and d["seed"])
        self.assertFalse(d["negative"])
        self.assertTrue(actions.capability("full")["negative"])
        p, cap = comfy.build(store.read_json(store.path("workflows/mac/qwen21-turbo.json")), "P", "N", 768, 1344, "x", 7, [])
        self.assertEqual(p[cap["seed"][0]]["inputs"]["noise_seed"], 7)

    def test_mac_defaults_turbo_and_local_storyboard_model(self):
        mac = store.read_json(store.path("config.example.json"))["mac"]
        self.assertEqual(mac["comfyui"]["default_tier"], "turbo")
        self.assertEqual(mac["ollama"]["model"], "huihui_ai/qwen3-vl-abliterated:8b-instruct-q8_0")

    def test_storyboard_template_keeps_source_body_detail(self):
        seen = []
        orig = storyboard._ollama
        storyboard._ollama = lambda p, system="", **k: seen.append(system) or '{"title": "t", "shots": []}'
        try:
            j = storyboard.generate("yanyu", "rent-500", "98", "他托住她的臀部。")
            for _ in range(100):
                if jobs.get(j["id"])["status"] != "running":
                    break
                import time; time.sleep(0.02)
        finally:
            storyboard._ollama = orig
        self.assertNotIn("不入画", seen[0])
        self.assertIn("照原文", seen[0])

    def test_resolve_order(self):
        w = library.get_work("yanyu")
        e = storyboard.get("yanyu", "rent-500", "07") or storyboard.create("yanyu", "rent-500", "07", "t")
        b = {"work": "yanyu", "chap": "rent-500", "ep": "07"}
        self.assertEqual(actions.resolve_tier(b), ("lora8", "本机默认"))
        w["default_tier"] = "full"; library.save_work(w)
        self.assertEqual(actions.resolve_tier(b)[0], "full")
        w["chapters"][0]["tier"] = "turbo"; library.save_work(w)
        self.assertEqual(actions.resolve_tier(b), ("turbo", "篇章默认"))
        e["tier"] = "full"; storyboard.save("yanyu", "rent-500", e)
        self.assertEqual(actions.resolve_tier(b), ("full", "本话"))
        self.assertEqual(actions.resolve_tier(dict(b, tier="lora8")), ("lora8", "这次选的"))
        jid = actions.generate_free({"work": "yanyu", "chap": "rent-500", "ep": "07", "text": "x", "n": 1})[0]
        self.assertEqual((jobs.get(jid)["tier"], jobs.get(jid)["workflow"]), ("full", "workflows/mac/qwen21-full.json"))
        jobs.cancel(jid)
        w["default_tier"] = ""; w["chapters"][0]["tier"] = ""; library.save_work(w)


class TestImport(unittest.TestCase):
    def test_characters_and_outfits(self):
        xr = library.get_char("xurong")
        self.assertTrue(xr["identity"].startswith("Xu Rong"))
        self.assertEqual(xr["en_name"], "Xu Rong")
        ids = [o["id"] for o in xr["outfits"]]
        self.assertEqual(ids[:2], ["15", "20"])
        self.assertIn("home", ids)
        self.assertIn("signature", ids)
        self.assertEqual(library.outfit(xr, "20")["neg_suggested"], ["upskirt", "cropped head"])
        self.assertIn("xurong-H-shirt-figure.png", xr["void_refs"])
        ly = library.get_char("liuyu")
        self.assertTrue(library.outfit(ly, "29").get("child_banned"))
        self.assertFalse(library.outfit(ly, "30")["adult_only"])
        self.assertEqual(library.outfit(ly, "30")["variants"][0]["id"], "child")
        self.assertTrue(library.get_char("shishi")["child"])
        self.assertFalse(ly.get("child"))
        self.assertEqual(library.get_char("liweijie")["outfits"][0]["id"], "default")

    def test_reimport_keeps_user_edits(self):
        c = library.get_char("liuyu")
        c["identity"] = "用户改过的身份段"
        library.save_char(c)
        rep = library.import_apply(library.import_preview(SRC, "yanyu"), "yanyu")
        self.assertEqual(library.get_char("liuyu")["identity"], "用户改过的身份段")
        self.assertIn("identity", next(r for r in rep if r["id"] == "liuyu")["kept"])

    def test_storyboard_markdown_formats(self):
        p1 = os.path.join(ROOT, "sb1.md")
        open(p1, "w", encoding="utf-8").write("# P1 浴室\n1 他推门\n2 她回头：「阿杰，你醒了？」\n# P2 搬走\n1 他站着\n")
        self.assertEqual(storyboard.import_markdown("yanyu", "c1", p1), ["01", "02"])
        e = storyboard.get("yanyu", "c1", "01")
        self.assertEqual(e["shots"][1]["dlg"], "阿杰，你醒了？")
        self.assertIn("xurong", e["shots"][1]["who"])
        p2 = os.path.join(ROOT, "sb2.md")
        open(p2, "w", encoding="utf-8").write("---\ntitle: x\n---\n# 第 1 页 · 背你走吧\n\n1. 远景：深夜街道。\n2. 中景：李伟杰扶着许蓉。\n")
        self.assertEqual(storyboard.import_markdown("yanyu", "c2", p2), ["01"])
        self.assertEqual(set(storyboard.get("yanyu", "c2", "01")["shots"][1]["who"]), {"liweijie", "xurong"})


class TestRulesAndPrompt(unittest.TestCase):
    def _c(self, cid):
        return library.get_char(cid)

    def test_child_rule_blocks_adult_outfits(self):
        blocked, _ = prompting.check_rules([(self._c("liuyu"), "29"), (self._c("shishi"), "default")])
        self.assertTrue(blocked)
        blocked, _ = prompting.check_rules([(self._c("xurong"), "15"), (self._c("shishi"), "default")])
        self.assertTrue(blocked)
        blocked, msgs = prompting.check_rules([(self._c("liuyu"), "30"), (self._c("shishi"), "default")])
        self.assertFalse(blocked)
        blocked, _ = prompting.check_rules([(self._c("xurong"), "15"), (self._c("liweijie"), "default")])
        self.assertFalse(blocked)

    def test_role_prompt_multi_person(self):
        mother("xurong", outfit="signature")
        mother("liweijie", outfit="default")
        work = library.get_work("yanyu")
        r = prompting.role_prompt(work, [{"cid": "xurong", "outfit": "home", "ref": "face"},
                                         {"cid": "liweijie", "outfit": "default", "ref": "face"}],
                                  "Wide shot of a living room.", neg_ok=False)
        lines = r["positive"].split("\n")
        self.assertTrue(lines[0].startswith("Semi-realistic"))
        self.assertEqual(lines[1], "Wide shot of a living room.")
        self.assertTrue(lines[2].startswith("Xu Rong is the woman in image 1 — same face, same hair."))
        self.assertNotIn("ignore", r["positive"])                       # 实测没用，不写
        self.assertIn("champagne-pink silk slip nightdress", lines[2])
        self.assertTrue(lines[3].startswith("Li Weijie is the man in image 2"))
        self.assertTrue(all(n["leak"] for n in r["ref_notes"]))         # 只有整张母图（测试图太小，不自动截脸）
        self.assertTrue(any("整张图" in m for k, m in r["checks"]))
        self.assertEqual(lines[-1], work["positive_negative_sentence"])
        self.assertEqual(len(r["refs"]), 2)
        self.assertIn("muted colors", r["negative"])

    def test_default_no_reference(self):
        mother("xurong", outfit="signature")
        work = library.get_work("yanyu")
        r = prompting.role_prompt(work, [{"cid": "xurong", "outfit": "home"}], "Wide shot.")
        self.assertEqual(r["refs"], [])                                  # 默认不带参考图
        self.assertNotIn("image 1", r["positive"])
        c = self._c("xurong")
        c["ref_mode"] = "face"
        library.save_char(c)
        r = prompting.role_prompt(work, [{"cid": "xurong", "outfit": "home", "ref": "auto"}], "Wide shot.")
        self.assertEqual(len(r["refs"]), 1)                              # 角色设成带脸部截图才带

    def test_face_ref_preferred_for_other_outfits(self):
        mother("liuyu", outfit="29")
        p = os.path.join(ROOT, "face.png")
        open(p, "wb").write(fx.tiny_png())
        library.add_ref("liuyu", p, role="face")
        c = self._c("liuyu")
        self.assertEqual(prompting.pick_ref(c, "30")[1:], ("脸部参考图", False))
        self.assertEqual(prompting.pick_ref(c, "29")[1:], ("脸部参考图", False))      # 同一套衣服也只用脸
        self.assertEqual(prompting.pick_ref(c, "29", "mother")[1:], ("母图（整张）", True))
        pp = prompting.card_panel_prompt(library.get_work("yanyu"), c, "30", "bust")
        self.assertEqual(pp["refs"], [])                                 # 默认不带
        c["ref_mode"] = "face"
        pp = prompting.card_panel_prompt(library.get_work("yanyu"), c, "30", "bust")
        self.assertEqual(pp["refs"], [path for path in [prompting.face_ref(c)]])

    def test_card_panel_drops_expression(self):
        work = library.get_work("yanyu")
        pp = prompting.card_panel_prompt(work, self._c("xurong"), "home", "smile")
        self.assertNotIn("Expression:", pp["positive"])
        self.assertEqual((pp["w"], pp["h"]), (1024, 1024))


class TestAutoFace(unittest.TestCase):
    def test_mother_creates_face_crop(self):
        if not layout.available():
            self.skipTest("no Pillow")
        from PIL import Image
        p = os.path.join(ROOT, "big_mother.png")
        Image.new("RGB", (768, 1344), (200, 180, 170)).save(p)
        c = library.add_ref("shishi", p, role="mother")
        faces = [r for r in c["refs"] if r["role"] == "face"]
        self.assertEqual(len(faces), 1)
        im = Image.open(store.absr(faces[0]["file"]))
        self.assertLess(im.size[1], 1344 * 0.3)                        # 只截了上面一截


class TestPendingRefs(unittest.TestCase):
    def test_pending_std_face(self):
        os.makedirs(os.path.join(store.LIB, "_pending"), exist_ok=True)
        p = os.path.join(store.LIB, "_pending", "x.png")
        open(p, "wb").write(fx.tiny_png())
        store.write_json(library.PENDING, [{"name": "许蓉", "file": store.rel(p), "role": "std"},
                                           {"name": "不存在", "file": store.rel(p), "role": "std"}])
        self.assertEqual(library.apply_pending(), ["许蓉"])
        c = library.get_char("xurong")
        self.assertTrue(prompting.std_face(c))
        self.assertEqual(len(store.read_json(library.PENDING)), 1)          # 没找到角色的留着


class TestDesignGaps(unittest.TestCase):
    def test_usage_from_storyboards(self):
        e = storyboard.create("yanyu", "rent-500", "07", "", [storyboard.new_shot(zh="a", who=["xurong"])])
        e["outfits"] = {"xurong": "home"}
        storyboard.save("yanyu", "rent-500", e)
        u = storyboard.usage("yanyu")["xurong"]
        self.assertIn("home", u["outfits"])
        self.assertTrue(any("第07话" in t for t in u["outfits"]["home"]))
        self.assertTrue(u["chapters"])

    def test_pose_ref_copied_on_pick(self):
        b64 = "data:image/png;base64," + __import__("base64").b64encode(fx.tiny_png()).decode()
        ids = actions.generate_role({"work": "yanyu", "chap": "rent-500", "cast": [{"cid": "liuyu", "outfit": "30"}],
                                     "en": "Close-up.", "pose": True, "pose_b64": b64, "pose_name": "pose.png", "n": 1})
        drain()
        picks.set_state(ids[0], "pick")
        refs = jobs.get(ids[0])["refs"]
        self.assertTrue(refs and all(r.startswith("library/refs/") for r in refs))
        self.assertTrue(os.path.exists(store.absr(refs[0])))

    def test_legacy_windows_jobs(self):
        p = os.path.join(ROOT, "old_jobs.json")
        store.write_json(p, {"job0001": {"status": "success", "input": "许蓉\n外形", "full_prompt": "style 许蓉",
                                         "images": [{"filename": "WB__00003_.png", "subfolder": ""}], "started": 100},
                             "job0002": {"status": "interrupted", "input": "x", "images": []}})
        recs = migrate.legacy_jobs(p, "win")
        self.assertEqual([r["id"] for r in recs], ["win-job0001", "win-job0002"])
        self.assertEqual((recs[0]["status"], recs[1]["status"]), ("success", "lost"))
        self.assertEqual(recs[0]["label"], "许蓉")
        self.assertEqual(jobs.import_records(recs), 2)
        self.assertEqual(jobs.import_records(recs), 0)                     # 重复导入跳过


class TestQueueEndToEnd(unittest.TestCase):
    def test_shot_generate_pick_and_switch(self):
        mother("xurong", outfit="15")
        e = storyboard.create("yanyu", "rent-500", "09", "测试", [storyboard.new_shot(zh="她回头", en="Close-up.", who=["xurong"])])
        sid = e["shots"][0]["id"]
        up0 = len(FAKE.uploads)
        ids = actions.generate_role(actions.shot_request("yanyu", "rent-500", "09", sid, n=2))
        self.assertEqual(len(ids), 2)
        jobs.tick()
        self.assertTrue(all(jobs.get(i).get("prompt_id") for i in ids))   # 一次全部交给 ComfyUI
        jobs.tick()
        running = [j for j in jobs.all_jobs() if j["status"] == "running"]
        self.assertEqual(len(running), 1)                  # ComfyUI 一次只跑 1 张
        drain()
        a, b = (jobs.get(i) for i in ids)
        self.assertEqual((a["status"], b["status"]), ("success", "success"))
        self.assertTrue(os.path.exists(jobs.image_path(a)))
        self.assertEqual(len(FAKE.uploads), up0)           # 默认不带参考图
        picks.set_state(a["id"], "pick")
        self.assertNotIn("seeds", library.get_char("xurong"))                        # 不写角色文件（防同步冲突）
        hints = actions.seed_hints([{"cid": "xurong"}])
        self.assertEqual(hints[0]["seed"], a["seed"])
        ids2 = actions.generate_role(dict(actions.shot_request("yanyu", "rent-500", "09", sid, n=2), seed=a["seed"]))
        self.assertEqual([jobs.get(i)["seed"] for i in ids2], [a["seed"], a["seed"] + 1])
        self.assertTrue(os.path.exists(store.absr(jobs.get(a["id"])["picked_path"])))
        self.assertEqual(storyboard.get("yanyu", "rent-500", "09")["shots"][0]["pick"], a["id"])
        picks.set_state(b["id"], "pick")                   # 换一张：旧的自动取消
        self.assertEqual(jobs.get(a["id"])["pick"], "none")
        self.assertEqual(storyboard.get("yanyu", "rent-500", "09")["shots"][0]["pick"], b["id"])
        tree = picks.tree("yanyu")
        ep = next(x for x in tree["chapters"][0]["eps"] if x["no"] == "09")
        self.assertEqual(ep["shots"][0]["pick"], b["id"])

    def test_error_lost_cancel(self):
        work = {"work": "yanyu", "text": "empty hallway", "style": "project", "n": 1}
        jid = actions.generate_free(work)[0]
        FAKE.fail_next = True
        drain()
        j = jobs.get(jid)
        self.assertEqual((j["status"], j["error"], j["fix"]), ("error", "内存不足", "stop_ollama"))
        jid = actions.generate_free(work)[0]
        jobs.tick()
        jobs.tick()                                        # 看到它在 ComfyUI 里开跑
        FAKE.forget_running()
        for _ in range(4):
            jobs.tick()
        self.assertEqual(jobs.get(jid)["status"], "lost")
        q1, q2 = actions.generate_free(dict(work, n=2))
        jobs.tick()
        self.assertTrue(jobs.cancel(q2))
        self.assertEqual(jobs.get(q2)["status"], "cancelled")
        drain()
        self.assertEqual(jobs.get(q1)["status"], "success")

    def test_card_key_panels_and_layout(self):
        mother("xurong", outfit="15")
        ids = actions.card_generate("yanyu", "xurong", "20", ["bust", "front"])
        self.assertEqual(len(ids), 2)
        self.assertFalse(actions.key_ready("xurong", "20"))
        drain()
        self.assertTrue(actions.key_ready("xurong", "20"))     # 成功后自动放进格子
        st = actions.card_state("xurong", "20")
        self.assertEqual(sum(1 for p in st["panels"] if p["file"]), 2)
        if layout.available():
            r = layout.render("xurong", "20")
            self.assertEqual(len(r["missing"]), 6)
            self.assertTrue(os.path.exists(store.absr(r["file"])))

    def test_other_machine_jobs_merge(self):
        store.write_json(store.path("jobs", "win.json"), {"win-0001": {"id": "win-0001", "machine": "win", "status": "success",
                                                                       "kind": "image", "work": "yanyu", "created": 1}})
        self.assertIsNotNone(jobs.get("win-0001"))
        self.assertTrue(all(j["id"].startswith(("mac-", "win-")) for j in jobs.all_jobs()))
        with self.assertRaises(PermissionError):
            picks.set_state("win-0001", "pick")


class TestSubmitAll(unittest.TestCase):
    """出图任务一次全部交给 ComfyUI 排队，工作台停了也能画完"""
    W = {"work": "yanyu", "text": "empty hallway", "style": "project", "n": 3}

    def setUp(self):
        drain()

    def tearDown(self):
        jobs.set_paused(False)
        jobs.clear_queue()
        drain()

    def test_all_queued_jobs_go_to_comfy_at_once(self):
        ids = actions.generate_free(self.W)
        jobs.tick()
        pids = [jobs.get(i)["prompt_id"] for i in ids]
        self.assertEqual(FAKE.pending, pids)
        jobs.tick()
        self.assertEqual([jobs.get(i)["status"] for i in ids], ["running", "queued", "queued"])

    def test_front_moves_job_ahead_inside_comfy(self):
        a, b, c = actions.generate_free(self.W)
        jobs.tick()
        jobs.move_front(c)
        jobs.tick()
        self.assertEqual(FAKE.pending, [jobs.get(x)["prompt_id"] for x in (a, c, b)])

    def test_pause_withdraws_waiting_and_resume_resubmits(self):
        a, b, c = actions.generate_free(self.W)
        jobs.tick()
        jobs.tick()
        jobs.set_paused(True)
        self.assertEqual(FAKE.pending, [jobs.get(a)["prompt_id"]])     # 正在跑的那张不动
        self.assertEqual([jobs.get(x).get("prompt_id") for x in (b, c)], [None, None])
        jobs.tick()
        self.assertEqual(len(FAKE.pending), 1)
        jobs.set_paused(False)
        jobs.tick()
        self.assertEqual(FAKE.pending, [jobs.get(x)["prompt_id"] for x in (a, b, c)])

    def test_comfy_restart_requeues_waiting_but_loses_running(self):
        a, b, c = actions.generate_free(self.W)
        jobs.tick()
        jobs.tick()
        FAKE.forget_running()
        for _ in range(4):
            jobs.tick()
        self.assertEqual(jobs.get(a)["status"], "lost")
        self.assertEqual(FAKE.pending, [jobs.get(x)["prompt_id"] for x in (b, c)])
        drain()
        self.assertEqual([jobs.get(x)["status"] for x in (b, c)], ["success", "success"])

    def test_clear_queue_removes_waiting_from_comfy(self):
        a, b, c = actions.generate_free(self.W)
        jobs.tick()
        jobs.tick()
        jobs.clear_queue()
        self.assertEqual(FAKE.pending, [jobs.get(a)["prompt_id"]])
        self.assertEqual([jobs.get(x)["status"] for x in (b, c)], ["cancelled", "cancelled"])


if __name__ == "__main__":
    unittest.main()
