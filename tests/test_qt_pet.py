# -*- coding: utf-8 -*-
"""单元测试：心月狐 Qt 桌宠核心纯函数（无需 GUI、网络）。"""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app_qt"))
sys.path.insert(0, os.environ.get("XINYUE_QT_LIB") or os.path.join(ROOT, "app", "pylib_qt"))

import qt_pet  # noqa: E402


class TestPersonaAndParsing(unittest.TestCase):
    def setUp(self):
        self.persona = qt_pet.Persona()

    def test_prompt_mentions_character(self):
        self.assertIn("心月狐", self.persona.prompt)
        self.assertIn("鸣潮", self.persona.prompt)
        # 称呼：直接称对方「你」，不再用「旅人」
        self.assertIn("称对方「你」", self.persona.prompt)
        for g in self.persona.greetings:
            self.assertNotIn("旅人", g)

    def test_local_answer_identity(self):
        r = self.persona.local_answer("你是谁？")
        self.assertIsNotNone(r)
        self.assertIn("心月狐", r["text"])
        self.assertEqual(r["emotion"], "playful")

    def test_local_answer_time(self):
        r = self.persona.local_answer("现在几点了")
        self.assertIsNotNone(r)
        self.assertIn("此刻是", r["text"])

    def test_local_unknown(self):
        self.assertIsNone(self.persona.local_answer("量子力学的基本假设是什么"))

    def test_parse_reply_json_tag(self):
        text, emo = self.persona.parse_reply('你好呀\n{"emotion":"happy"}')
        self.assertEqual(text, "你好呀")
        self.assertEqual(emo, "happy")

    def test_parse_reply_bracket_tag(self):
        text, emo = self.persona.parse_reply("[害羞] 别取笑我了")
        self.assertEqual(emo, "shy")
        self.assertEqual(text, "别取笑我了")

    def test_parse_reply_unknown_emotion_defaults(self):
        text, emo = self.persona.parse_reply('好的{"emotion":"weird"}')
        self.assertIn("好的", text)

    def test_parse_plain_reply(self):
        text, emo = self.persona.parse_reply("月华如练，正好说几句闲话。")
        self.assertEqual(text, "月华如练，正好说几句闲话。")
        self.assertIn(emo, self.persona.emotions)


class TestConfig(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        old_dir, old_file = qt_pet.USER_DIR, qt_pet.CONFIG_FILE
        d = os.path.join(ROOT, "app", "userdata", "_unittest_cfg")
        os.makedirs(d, exist_ok=True)
        try:
            qt_pet.USER_DIR = d
            qt_pet.CONFIG_FILE = os.path.join(d, "config.json")
            cfg = dict(qt_pet.DEFAULT_CONFIG)
            cfg["apiKey"] = "sk-unit-test-123"
            cfg["filter"] = "crimson"
            cfg["_persona_prompt"] = "should not be persisted"
            qt_pet.save_config(cfg)
            raw = json.load(open(qt_pet.CONFIG_FILE, encoding="utf-8"))
            self.assertEqual(raw["apiKey"], "sk-unit-test-123")
            self.assertEqual(raw["filter"], "crimson")
            self.assertNotIn("_persona_prompt", raw)
            loaded = qt_pet.load_config()
            self.assertEqual(loaded["apiKey"], "sk-unit-test-123")
            self.assertEqual(loaded["filter"], "crimson")
        finally:
            qt_pet.USER_DIR, qt_pet.CONFIG_FILE = old_dir, old_file
            try:
                import shutil
                shutil.rmtree(d, ignore_errors=True)
            except Exception:
                pass


class _MockChat(BaseHTTPRequestHandler):
    captured = {}
    status = 200
    content = '月色正好。\n{"emotion":"happy"}'

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        self.captured["body"] = json.loads(self.rfile.read(n).decode("utf-8"))
        self.captured["auth"] = self.headers.get("Authorization")
        self.captured["path"] = self.path
        if self.status != 200:
            b = json.dumps({"error": {"message": "bad"}}).encode()
        else:
            b = json.dumps({"choices": [{"message": {"content": self.content}}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


class TestDeepSeekClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockChat)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.persona = qt_pet.Persona()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def _cfg(self):
        return {
            "apiKey": "sk-abc", "baseUrl": "http://127.0.0.1:%d" % self.port,
            "model": "deepseek-chat", "temperature": 0.85, "maxTokens": 360,
            "_persona_prompt": self.persona.prompt,
        }

    def test_success_and_request_shape(self):
        _MockChat.status = 200
        r = qt_pet.post_deepseek(self._cfg(), "你是谁", [{"role": "user", "text": "上一句"}])
        self.assertTrue(r["ok"])
        self.assertIn("月色", r["text"])
        cap = _MockChat.captured
        self.assertEqual(cap["path"], "/chat/completions")
        self.assertEqual(cap["auth"], "Bearer sk-abc")
        body = cap["body"]
        self.assertEqual(body["model"], "deepseek-chat")
        roles = [m["role"] for m in body["messages"]]
        self.assertEqual(roles[0], "system")
        self.assertEqual(roles[-1], "user")
        self.assertIn("心月狐", body["messages"][0]["content"])
        self.assertEqual(body["messages"][-1]["content"], "你是谁")
        self.assertTrue(any("上一句" == m["content"] for m in body["messages"]))

    def test_401_friendly(self):
        _MockChat.status = 401
        r = qt_pet.post_deepseek(self._cfg(), "hi", [])
        self.assertFalse(r["ok"])
        self.assertIn("API Key", r["error"])

    def test_402_friendly(self):
        _MockChat.status = 402
        r = qt_pet.post_deepseek(self._cfg(), "hi", [])
        self.assertIn("余额不足", r["error"])

    def test_connection_error(self):
        cfg = self._cfg()
        cfg["baseUrl"] = "http://127.0.0.1:1"
        r = qt_pet.post_deepseek(cfg, "hi", [])
        self.assertFalse(r["ok"])
        self.assertIn("网络", r["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
