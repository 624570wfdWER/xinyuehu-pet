# -*- coding: utf-8 -*-
"""
心月狐 · 桌宠 自我测试
----------------------
不联网也可运行：本地问答、DeepSeek 请求格式（本地 mock）、语音合成播放、麦克风录音→听写、设置保存。
用法：python -X utf8 app_qt\自我测试.py
"""
import sys, os, json, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app_qt"))
sys.path.insert(0, os.environ.get("XINYUE_QT_LIB") or os.path.join(ROOT, "app", "pylib_qt"))
os.environ["PY_QT_DEBUG"] = "0"
os.environ["XINYUE_ALLOW_MULTI"] = "1"

import qt_pet
from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import QTimer

CAPTURED = {}


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        CAPTURED["auth"] = self.headers.get("Authorization")
        CAPTURED["path"] = self.path
        CAPTURED["body"] = body
        if body.get("model") == "deepseek-reasoner":
            self.send_response(402); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "Insufficient Balance"}}).encode())
            return
        content = "咳……旅人这张嘴。再夸下去，我身上的月色都要红了。\n{\"emotion\":\"shy\"}"
        data = {"choices": [{"message": {"role": "assistant", "content": content}}]}
        b = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pet = qt_pet.PetWindow()
    pet.show()
    # 备份配置，测试结束后还原
    backup = dict(pet.cfg)
    results = {}
    checks = []

    def ok(name, cond, detail=""):
        checks.append((name, bool(cond), detail))
        print(("  [PASS] " if cond else "  [FAIL] ") + name + ((" — " + str(detail)[:120]) if detail else ""), flush=True)

    def q(sec, fn):
        QTimer.singleShot(int(sec * 1000), fn)

    def s1():
        pet.user_says("你是谁？", "text")
        q(1.6, s2)

    def s2():
        ok("本地问答（你是谁）", "心月狐" in pet.recent_bubble_text, pet.recent_bubble_text[:30])
        ok("情绪切换 playful", pet.mood == "playful", pet.mood)
        ok("对话写入记录", any(t["who"] == "bot" for t in pet.transcript))
        pet.user_says("讲个笑话", "text")
        q(1.4, s3)

    def s3():
        ok("无 Key 时提示配置且不崩溃", "API Key" in pet.recent_bubble_text, pet.recent_bubble_text[:30])
        pet.apply_settings({"apiKey": "sk-test-mock-123456", "baseUrl": "http://127.0.0.1:%d" % port, "model": "deepseek-chat"})
        pet.user_says("夸夸我", "text")
        q(2.2, s4)

    def s4():
        ok("DeepSeek 调用（mock）收到回答", "月色" in pet.recent_bubble_text, pet.recent_bubble_text[:30])
        ok("Bearer 鉴权头正确", CAPTURED.get("auth") == "Bearer sk-test-mock-123456", CAPTURED.get("auth"))
        ok("请求路径 /chat/completions", CAPTURED.get("path") == "/chat/completions", CAPTURED.get("path"))
        msgs = (CAPTURED.get("body") or {}).get("messages") or []
        ok("system 人设已注入", bool(msgs) and "心月狐" in msgs[0].get("content", ""))
        ok("情绪标签解析 shy", pet.mood == "shy", pet.mood)
        ok("回答正文去掉了情绪标签", "emotion" not in pet.last_reply)
        pet.apply_settings({"model": "deepseek-reasoner"})
        pet.user_says("讲个故事吧", "text")
        q(2.0, s5)

    def s5():
        ok("402 余额不足给出友好提示", "余额不足" in pet.recent_bubble_text, pet.recent_bubble_text[:30])
        ok("错误后情绪 sad", pet.mood == "sad", pet.mood)
        pet.apply_settings({"model": "deepseek-chat", "apiKey": ""})
        pet.test_voice()
        q(6.0, s6)

    def s6():
        alive = pet.voice.tts_alive()
        ok("TTS 服务在线", alive)
        ok("语音合成并开始播放", pet.state == "speaking" or str(pet.player.playbackState()).endswith("PlayingState"), str(pet.player.playbackState()))
        pet._start_recording()
        q(1.8, s7)

    def s7():
        ok("麦克风录音进行中", pet.recording and pet.rec_buffer.size() > 8000, pet.rec_buffer.size() if pet.rec_buffer else 0)
        pet._stop_recording(True)
        q(9.0, s8)

    def s8():
        ok("录音→听写→提问 链路已触发", any(t["who"] == "user" for t in pet.transcript[-3:]) or any("没听清" in t["text"] or "尚未就绪" in t["text"] for t in pet.transcript[-3:]),
           (pet.transcript[-2:] if len(pet.transcript) >= 2 else []))
        pet.open_settings()
        q(0.9, s9)

    def s9():
        dlg = pet.settings_dialog
        dlg.key.setText("sk-new-key-0001")
        dlg.filter.setCurrentIndex(2)  # 绯月(crimson)
        dlg.volume.setValue(70)
        dlg.save()
        ok("设置保存：Key 已写入", pet.cfg.get("apiKey") == "sk-new-key-0001")
        ok("设置保存：滤镜 crimson", pet.art.filter == "crimson", pet.art.filter)
        ok("设置保存：音量 0.7", abs(float(pet.cfg.get("ttsVolume")) - 0.7) < 0.01, pet.cfg.get("ttsVolume"))
        # 配置持久化到磁盘
        try:
            disk = json.load(open(qt_pet.CONFIG_FILE, encoding="utf-8"))
            ok("配置已持久化 json", disk.get("apiKey") == "sk-new-key-0001")
        except Exception as e:
            ok("配置已持久化 json", False, e)
        # 恢复备份
        pet.apply_settings({k: v for k, v in backup.items() if not k.startswith("_")})
        with open(os.path.join(ROOT, "app", "logs", "selftest_report.txt"), "w", encoding="utf-8") as f:
            passed = sum(1 for _, c, _ in checks if c)
            f.write("心月狐桌宠 自我测试  %s\n通过 %d / %d\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), passed, len(checks)))
            for name, c, detail in checks:
                f.write(("PASS  " if c else "FAIL  ") + name + ("\n" if not detail else "  ← " + str(detail) + "\n"))
        print("SELFTEST DONE: %d/%d passed" % (passed, len(checks)), flush=True)
        pet._quit()

    q(2.6, s1)
    q(48.0, lambda: (print("HARD TIMEOUT", flush=True), pet._quit()))
    app.exec()
    return 0 if all(c for _, c, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
