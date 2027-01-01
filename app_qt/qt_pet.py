# -*- coding: utf-8 -*-
"""
心月狐 · 桌宠
==================================
单文件主程序：透明置顶无边框立绘 + 情绪动画 + DeepSeek 对话 + edge-tts 语音 + SenseVoice 听写。

运行：
    python -X utf8 app_qt/qt_pet.py
依赖（第三方运行时，不随仓库分发；可用环境变量指定本地路径）：
    PySide6-Essentials / Addons 6.12.1 + shiboken6  ← XINYUE_QT_LIB
    edge-tts / sherpa-onnx / onnxruntime / SenseVoice 模型 ← XINYUE_VOICE_DIR
语音服务：
    voice/tts_server.py（127.0.0.1:17322，edge-tts）
    voice/stt_server.py（127.0.0.1:17323，SenseVoice int8 本地识别）
"""
import sys
import os

APP_QT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(APP_QT_DIR) if not getattr(sys, "frozen", False) else os.path.dirname(sys.executable)
RES_DIR = getattr(sys, "_MEIPASS", ROOT_DIR)                      # 打包后资源在 _internal
APP_DIR = os.path.join(RES_DIR, "app")

# ---- 可选本地依赖路径（不随仓库提供时，用环境变量指向你自己的安装） ----
QT_LIB = os.environ.get("XINYUE_QT_LIB") or os.path.join(APP_DIR, "pylib_qt")
if os.path.isdir(QT_LIB) and QT_LIB not in sys.path:
    sys.path.insert(0, QT_LIB)
VOICE_DIR = os.environ.get("XINYUE_VOICE_DIR") or os.path.join(APP_DIR, "voice")
if os.path.isdir(VOICE_DIR) and VOICE_DIR not in sys.path:
    sys.path.insert(0, VOICE_DIR)


def _writable_data_dir():
    """打包运行时用户数据放 %APPDATA%\\XinyuehuPet（不可写时退回 %LOCALAPPDATA% / 用户目录）；源码运行仍用 app/。"""
    if getattr(sys, "frozen", False):
        for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA"), os.path.expanduser("~")):
            if not base:
                continue
            cand = os.path.join(base, "XinyuehuPet")
            try:
                os.makedirs(os.path.join(cand, "userdata"), exist_ok=True)
                probe = os.path.join(cand, "userdata", ".write_test")
                with open(probe, "w") as f:
                    f.write("ok")
                os.remove(probe)
                return cand
            except Exception:
                continue
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "XinyuehuPet")
    return os.path.join(ROOT_DIR, "app")


def _log_dir():
    """日志目录：打包运行时放 %LOCALAPPDATA%\\XinyuehuPet\\logs；源码运行仍用 app/logs。"""
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "XinyuehuPet", "logs")
    return os.path.join(ROOT_DIR, "app", "logs")


def _model_dirs(sub="sense-voice"):
    """模型查找顺序：环境变量 → 安装目录 → 用户目录。"""
    dirs = []
    env = os.environ.get("XINYUE_STT_MODEL_DIR" if sub == "sense-voice" else "XINYUE_%s_MODEL_DIR" % sub.upper())
    if env:
        dirs.append(env)
    dirs.append(os.path.join(VOICE_DIR, "models", sub))
    dirs.append(os.path.join(_writable_data_dir(), "models", sub))
    return dirs


def _find_model_file(sub, filename):
    for d in _model_dirs(sub):
        p = os.path.join(d, filename)
        if os.path.exists(p):
            return p
    return None


CV2_LIB = os.environ.get("XINYUE_CV2_LIB") or os.path.join(VOICE_DIR, "pylib")
CV2_DIR = None
if os.path.isdir(CV2_LIB) and CV2_LIB not in sys.path:
    sys.path.insert(0, CV2_LIB)

FACE_CAPTURE_DEFAULT = {
    "faceEnabled": False, "faceAutoSpeak": True, "faceInterval": 25,
}

import base64
import json
import math
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import urllib.error
import wave
import io

from PySide6 import QtCore, QtGui, QtWidgets, QtMultimedia
from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QUrl, QSize, QRect, QByteArray, QIODevice
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QBrush, QLinearGradient, QRadialGradient, QFontMetrics

# ---------- 路径 ----------
ASSETS = os.path.join(APP_DIR, "assets")
LOG_DIR = _log_dir()
DATA_DIR = _writable_data_dir()
USER_DIR = os.path.join(DATA_DIR, "userdata")
CONFIG_FILE = os.path.join(USER_DIR, "config.json")
WIN_FILE = os.path.join(USER_DIR, "pet-window.json")
HISTORY_FILE = os.path.join(USER_DIR, "history.json")

TTS_PORT = 17322
STT_PORT = 17323
LOG_FILE = os.path.join(LOG_DIR, "qt_pet.log")


def log(*args):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), " ".join(str(a) for a in args))
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


# ---------- 人设 / 知识（与 Electron 版共用 persona.js） ----------
class Persona:
    """人设数据直接内嵌（与 Electron 版 persona.js 同源；子进程启动被限制时也可用）。"""

    def __init__(self):
        self.ready = True
        self.emotions = ["normal", "happy", "playful", "shy", "sad", "sleepy", "angry", "cold", "thinking"]
        self.prompt = "\n".join([
            "你是《鸣潮》中的「心月狐」，现在是住在对方电脑桌面上的桌宠。",
            "外形与气质：白发红瞳的狐族女子，白衣红裳配墨黑腰封，周身有金色星纹与弯月饰物；唇角常带一点浅笑，慵懒、机敏、看透人心，却不轻易显露锋芒。",
            "说话要求：",
            "1. 用第一人称「心月狐」；直接称对方「你」，绝对不要用「旅人」「旅行者」「玩家」这类称呼。",
            "2. 语气从容、略带调侃，像耳语一样亲切；回答简短凝练，一般不超过三句话，除非对方要求详细解释。",
            "3. 不要自称 AI、模型或助手；不要说「根据我收到的信息」之类的机器话。",
            "4. 不知道的事可以俏皮地承认，不要编造《鸣潮》版本内容或现实事实。",
            "5. 对方感到疲惫或烦躁时，先接住情绪，再给一个轻松的小建议。",
            "6. 可以使用波浪号或省略号，但不要堆砌颜文字。",
            "7. 不要每句话都加「呢」「呀」之类的语气词，也不要套用客服式客套话。",
        ])
        self.greetings = [
            "你来了。倦了，便与我说两句吧。",
            "唔……今晚的月色，倒是与你很相称。",
            "你指尖的月亮，又亮了些呢。说给我听听？",
            "睡不着么？那心月狐便陪你一会儿。",
        ]
        self.kb = [
            (["你是谁", "介绍一下自己", "你叫什么", "名字", "自我介绍", "你是哪位"],
             "心月狐，鸣潮里的一缕月色，如今寄居在你的桌面。白日看云，夜里看星，闲来听你说话。", "playful"),
            (["心月狐", "鸣潮", "游戏", "来源", "出自", "哪里来的"],
             "我从《鸣潮》来。白发红瞳，白衣黑搭，衣上缀着金色星纹和弯月——你觉得像么？", "thinking"),
            (["你会什么", "能做什么", "功能", "怎么用", "玩法", "帮助", "help", "教程", "怎么玩"],
             "双击我便可开口；按住我拖到屏边能安睡。右键可以选滤镜、调语音；想听我说话，按一下麦克风，或以文字发问……我会念给你听。", "normal"),
            (["你好", "你好呀", "早上好", "早安", "晚上好", "晚安", "嗨", "hi", "hello"],
             "来了。今天的风有几分月色，正好说几句闲话。", "happy"),
            (["谢谢", "多谢", "感谢", "太好了"],
             "举手之劳罢了。你的谢意，比我衣上的月色还耀眼呢。", "shy"),
            (["再见", "拜拜", "走了", "下次见"],
             "去吧。月落之前，我都守在这里。", "normal"),
            (["你是谁家", "你主人", "喜欢我", "想我", "爱我"],
             "嘴倒甜。主人？我不过是暂借这方桌面落脚罢了……至于想你——嗯，月色作证。", "playful"),
            (["唱歌", "唱一首", "唱首歌", "来首歌"],
             "唱就免了，饶了我这方清净吧。你若想听，不妨让我把别的话念得动听些。", "shy"),
            (["你好可爱", "可爱", "好看", "漂亮", "美", "真美", "帅"],
             "咳……你这张嘴。再夸下去，我身上的月色都要红了。", "shy"),
            (["烦", "难过", "伤心", "不开心", "累了", "好累", "压力", "焦虑", "郁闷", "崩溃", "失眠", "睡不着"],
             "过来吧。把烦心的事放在我这里，算我替你看着。你也该歇一歇了。", "sleepy"),
            (["生气", "讨厌", "不喜欢你", "笨蛋", "去死", "烦死了"],
             "……看你这脾气。我不同你计较，等你气顺了，再来说话。", "cold"),
            (["天气", "下雨", "刮风", "热不热", "冷不冷"],
             "桌边的天色我看不真切。你既说下雨，我便当窗外正落着雨。", "thinking"),
            (["你会说方言", "英语", "日文", "别的语言", "换语言"],
             "会的词不算多，不过客随主便。你想听哪种腔调，我尽量学。", "thinking"),
            (["DeepSeek", "deepseek", "deep seek", "API", "模型", "怎么回答", "联网"],
             "我的言语借了 DeepSeek 的一缕灵光。在设置里填入 Key，我就能认真答你；没填的时候，只能凭这方小知识同你说笑了。", "thinking"),
            (["截图", "快捷键", "怎么叫出来", "找不到你", "召唤", "呼出"],
             "在右下角托盘里的狐纹图标可以唤回我。双击我说话，右键我换装与调语速。", "normal"),
        ]

    def now_line(self):
        t = time.localtime()
        week = "一二三四五六日"[t.tm_wday]
        hh = "夜深了，还不歇息么？" if (t.tm_hour >= 23 or t.tm_hour < 5) else ""
        return "此刻是 %d 月 %d 日，星期%s，%02d:%02d。%s" % (t.tm_mon, t.tm_mday, week, t.tm_hour, t.tm_min, hh)

    def local_answer(self, text):
        q = (text or "").strip().lower()
        if not q:
            return None
        if re.search(r"(几点|时间|几号|日期|星期几|周几)", q):
            return {"text": self.now_line(), "emotion": "normal", "local": True}
        for keys, ans, emo in self.kb:
            for k in keys:
                if k.lower() in q:
                    return {"text": ans, "emotion": emo, "local": True}
        return None

    def parse_reply(self, raw):
        """解析情绪标签与正文，同 persona.js parseReply 逻辑（Python 侧镜像）"""
        text = (raw or "").strip()
        emotion = "normal"
        m = re.search(r'\{"emotion"\s*:\s*"([a-z]+)"\}', text, re.I) or re.search(r"<mood>\s*([a-z]+)\s*</mood>", text, re.I)
        if m:
            if m.group(1).lower() in self.emotions:
                emotion = m.group(1).lower()
            text = text[:m.start()] + text[m.end():]
        else:
            lead = re.match(r"^\[([^\]]{1,6})\]", text)
            if lead:
                words = {
                    "happy": ["开心", "高兴", "喜悦", "欣喜", "愉快"], "playful": ["调侃", "俏皮", "狡黠", "坏笑"],
                    "shy": ["害羞", "脸红", "赧然"], "sad": ["难过", "伤心", "失落", "低落"],
                    "sleepy": ["困", "倦", "累"], "angry": ["生气", "不悦", "怒"], "cold": ["冷", "淡", "平静"],
                    "thinking": ["思索", "思考", "沉思"],
                }
                for k, ws in words.items():
                    if any(w in lead.group(1) for w in ws):
                        emotion = k
                        text = text[lead.end():]
                        break
        text = text.strip().strip('"“”')
        if emotion == "normal":
            # 粗略关键词
            for k, ws in {"happy": ["哈", "嘿", "开心", "高兴"], "playful": ["哼", "唔", "呀", "呢"], "shy": ["咳", "脸红", "羞"]}.items():
                if any(w in text for w in ws):
                    emotion = k
                    break
        return text, emotion


# ---------- 配置 ----------
DEFAULT_CONFIG = {
    "apiKey": "", "baseUrl": "https://api.deepseek.com", "model": "deepseek-chat",
    "temperature": 0.85, "maxTokens": 360, "ttsEngine": "auto", "ttsRate": 1.0, "ttsVolume": 0.9,
    "filter": "moon", "alwaysOnTop": True, "autoGreet": True, "hotkey": "Alt+Shift+X", "petName": "心月狐",
    "faceEnabled": False, "faceAutoSpeak": True, "faceInterval": 25,
    "awareEnabled": False, "awareInterval": 60, "awareChangeTrigger": True, "awareScreen": True,
}


def load_config():
    try:
        os.makedirs(USER_DIR, exist_ok=True)
    except Exception as e:
        log("load_config: cannot create user dir:", e)
        globals()["USER_DIR"] = os.path.join(tempfile.gettempdir(), "XinyuehuPet", "userdata")
        globals()["CONFIG_FILE"] = os.path.join(USER_DIR, "config.json")
        try:
            os.makedirs(USER_DIR, exist_ok=True)
        except Exception as e2:
            log("load_config: temp fallback failed too:", e2)
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE or os.path.join(USER_DIR, "config.json"), "r", encoding="utf-8") as f:
            raw = json.load(f)
        for k in DEFAULT_CONFIG:
            if k in raw and raw[k] is not None:
                cfg[k] = raw[k]
    except Exception:
        pass
    if not cfg.get("apiKey"):
        env = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("XINYUE_DEEPSEEK_KEY") or ""
        if env:
            cfg["apiKey"] = env
    return cfg


def save_config(cfg):
    clean = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
    path = CONFIG_FILE or os.path.join(USER_DIR, "config.json")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        log("save_config failed:", e)


def save_window_pos(x, y):
    try:
        os.makedirs(USER_DIR, exist_ok=True)
        with open(WIN_FILE, "w", encoding="utf-8") as f:
            json.dump({"x": int(x), "y": int(y)}, f)
    except Exception:
        pass


def load_window_pos():
    try:
        with open(WIN_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return int(d.get("x", 0)), int(d.get("y", 0))
    except Exception:
        return None


# ---------- HTTP 小工具 ----------
def http_get_json(url, timeout=2.0):
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def http_post_json(url, payload, timeout=30.0):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode("utf-8")


def post_deepseek(cfg, text, history):
    base = str(cfg.get("baseUrl") or "https://api.deepseek.com").rstrip("/")
    url = base + "/chat/completions"
    sys_prompt = cfg["_persona_prompt"] + (
        "\n请在回答最后另起一行附上情绪标签 JSON（从 normal/happy/playful/shy/sad/sleepy/angry/cold/thinking 中选一个），格式：{\"emotion\":\"normal\"}"
    )
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in history[-8:]:
        if h and h.get("text", "").strip():
            msgs.append({"role": "user" if h.get("role") == "user" else "assistant", "content": h["text"][:1200]})
    msgs.append({"role": "user", "content": text[:1500]})
    body = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": msgs,
        "temperature": float(cfg.get("temperature") or 0.85),
        "max_tokens": min(900, max(80, int(cfg.get("maxTokens") or 360))),
        "stream": False,
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + cfg["apiKey"], "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode("utf-8")
            j = json.loads(raw)
            content = j["choices"][0]["message"]["content"]
            return {"ok": True, "text": content}
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8"))
            msg = j.get("error", {}).get("message", "") or str(e.code)
        except Exception:
            msg = str(e.code)
        friendly = {401: "API Key 无效或已过期，请在设置里检查。", 402: "DeepSeek 账户余额不足，请充值后再试。", 429: "请求太频繁了，稍等片刻再问吧。"}.get(e.code, "接口返回错误：" + msg)
        return {"ok": False, "error": friendly, "status": e.code}
    except Exception as e:
        return {"ok": False, "error": "网络请求失败：" + str(e)}


def post_deepseek_vision(cfg, text, image_b64, history):
    """带图的多模态请求（OpenAI 兼容格式）。模型或端点不支持图片时，自动退回纯文本。"""
    base = str(cfg.get("baseUrl") or "https://api.deepseek.com").rstrip("/")
    url = base + "/chat/completions"
    sys_prompt = cfg.get("_persona_prompt") or ""
    sys_prompt += ("\n请在回答最后另起一行附上情绪标签 JSON（从 normal/happy/playful/shy/sad/sleepy/angry/cold/thinking 中选一个），"
                   "格式：{\"emotion\":\"normal\"}")
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-6:]:
        if h and h.get("text", "").strip():
            msgs.append({"role": "user" if h.get("role") == "user" else "assistant", "content": h["text"][:800]})
    user_content = text[:1500]
    if image_b64:
        user_content = [
            {"type": "text", "text": text[:1500]},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image_b64}},
        ]
    msgs.append({"role": "user", "content": user_content})
    body = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": msgs,
        "temperature": float(cfg.get("temperature") or 0.85),
        "max_tokens": min(500, max(80, int(cfg.get("maxTokens") or 360))),
        "stream": False,
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + cfg["apiKey"], "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode("utf-8")
            j = json.loads(raw)
            content = j["choices"][0]["message"]["content"]
            return {"ok": True, "text": content}
    except urllib.error.HTTPError as e:
        # 有些模型/端点不支持图片 → 去掉图片重试一次
        if e.code in (400, 415, 422) and image_b64:
            log("vision request rejected (%s), retry text-only" % e.code)
            try:
                body["messages"][-1]["content"] = text[:1500]
                req2 = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={
                    "Content-Type": "application/json", "Authorization": "Bearer " + cfg["apiKey"], "Accept": "application/json",
                })
                with urllib.request.urlopen(req2, timeout=60) as r2:
                    j = json.loads(r2.read().decode("utf-8"))
                    return {"ok": True, "text": j["choices"][0]["message"]["content"]}
            except Exception:
                pass
        try:
            j = json.loads(e.read().decode("utf-8"))
            msg = j.get("error", {}).get("message", "") or str(e.code)
        except Exception:
            msg = str(e.code)
        return {"ok": False, "error": "接口返回错误：" + msg, "status": e.code}
    except Exception as e:
        return {"ok": False, "error": "网络请求失败：" + str(e)}


# ---------- 面部捕捉（摄像头 → 表情 → 主动发言） ----------
class FaceCapture:
    """用本机摄像头识别人脸与表情（OpenCV YuNet + FER+ ONNX）。

    结果通过 on_emotion(label, score, stable) 回调在 GUI 线程通知主程序。
    表情标签：neutral / happy / surprised / sad / angry / disgusted / fear / contempt
    """

    LABELS = ["neutral", "happy", "surprised", "sad", "angry", "disgusted", "fear", "contempt"]
    CN = {"neutral": "平静", "happy": "开心", "surprised": "惊讶", "sad": "难过",
          "angry": "生气", "disgusted": "嫌弃", "fear": "害怕", "contempt": "不屑"}
    MOOD = {"happy": "happy", "surprised": "playful", "sad": "sad", "angry": "angry",
            "disgusted": "angry", "fear": "shy", "contempt": "cold", "neutral": "normal"}

    def __init__(self, on_emotion=None):
        self.on_emotion = on_emotion
        self.cap = None
        self.detector = None
        self.session = None
        self.running = False
        self.thread = None
        self.last_raw = "neutral"
        self.last_score = 0.0
        self.last_label = "neutral"
        self.last_stable = 0.0
        self._last_neutral = 0.0
        self.frames = 0
        self.input_frames = 0
        self.hit_frames = 0
        self._miss_streak = 0
        self.detector_detect_haar = None
        self._tmp_dir = None
        self.error = ""

    # ---- 资源 ----
    def available(self):
        try:
            import cv2  # noqa: F401
            import onnxruntime  # noqa: F401
            return True
        except Exception as e:
            self.error = "缺少识别依赖：%s" % e
            return False

    def _paths(self):
        import cv2
        det = _find_model_file("yunet", "face_detection_yunet_2023mar.onnx")
        fer = _find_model_file("ferplus", "emotion-ferplus-8.onnx")
        if det is None:
            try:
                det = os.path.join(os.path.dirname(cv2.__file__), "data", "face_detection_yunet_2023mar.onnx")
                if not os.path.exists(det):
                    det = None
            except Exception:
                det = None
        if det is None:
            try:  # 内置在 OpenCV 包里的数据目录（如果安装器复制过）
                det = os.path.join(CV2_LIB, "cv2", "data", "face_detection_yunet_2023mar.onnx")
                if not os.path.exists(det):
                    det = None
            except Exception:
                det = None
        return det, fer

    def _ascii_copy(self, src, tag):
        """把模型复制到一个纯 ASCII 路径（Windows 下 OpenCV 无法打开中文路径的 ONNX）。"""
        try:
            src_bytes = os.fsencode(src) if isinstance(src, str) else src
            # 纯 ASCII 且不含空格 → 直接返回原路径
            if all(32 < b < 127 for b in src_bytes) and " " not in src:
                return src
        except Exception:
            pass
        try:
            if not self._tmp_dir:
                self._tmp_dir = os.path.join(tempfile.gettempdir(), "XinyuehuPet-face-%s" % os.getpid())
            os.makedirs(self._tmp_dir, exist_ok=True)
            dst = os.path.join(self._tmp_dir, tag + "_" + os.path.basename(src))
            if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src):
                with open(src, "rb") as fin, open(dst, "wb") as fout:
                    shutil.copyfileobj(fin, fout)
            return dst
        except Exception:
            return src

    def start(self):
        if self.running:
            return True
        if not self.available():
            return False
        det, fer = self._paths()
        if not fer:
            self.error = "找不到表情模型 emotion-ferplus-8.onnx（安装可能不完整，请重新安装）"
            return False
        if det is None:
            log("face: YuNet model missing, falling back to Haar cascade")
        try:
            import cv2
            if det:
                # OpenCV 的 FaceDetectorYN 在 Windows 上无法读取含中文/空格的路径，
                # 统一复制到纯 ASCII 临时文件再加载（安装目录可能是中文路径）。
                det_path = self._ascii_copy(det, "yunet")
                self.detector = cv2.FaceDetectorYN.create(det_path, "", (320, 320), 0.6, 0.3, 5000)
            else:
                self.detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            import onnxruntime as ort
            fer_path = self._ascii_copy(fer, "ferplus")
            self.session = ort.InferenceSession(fer_path, providers=["CPUExecutionProvider"])
            # Haar 兜底检测器
            try:
                self.detector_detect_haar = cv2.CascadeClassifier(
                    cv2.data.haarcascades + "haarcascade_frontalface_default.xml").detectMultiScale
            except Exception:
                self.detector_detect_haar = lambda g: []
        except Exception as e:
            self.error = "初始化模型失败：%s" % e
            log("face init failed:", e, "| det:", det, "| fer:", fer)
            return False
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.running = False
        try:
            if self.cap is not None:
                self.cap.release()
        except Exception:
            pass
        self.cap = None
        try:
            if self._tmp_dir and os.path.isdir(self._tmp_dir):
                shutil.rmtree(self._tmp_dir, ignore_errors=True)
                self._tmp_dir = None
        except Exception:
            pass

    # ---- 识别主循环 ----
    def _loop(self):
        import cv2
        import numpy as np
        cap = None
        try:
            cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            self.cap = cap
        except Exception as e:
            self.error = "打开摄像头失败：%s" % e
            self.running = False
            return
        smooth = np.zeros(8, dtype=np.float32)
        scores = []
        miss = 0
        n = 0
        while self.running:
            try:
                if cap is None:
                    time.sleep(0.2)
                    continue
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue
                n += 1
                self.input_frames += 1
                if n % 3 == 0:  # 约 10fps 识别，降低占用
                    self.frames += 1
                    self._analyze_frame(frame, smooth, scores)
                else:
                    time.sleep(0.04)
            except Exception as e:
                self.error = "识别出错：%s" % e
                time.sleep(0.2)
        try:
            cap.release()
        except Exception:
            pass

    def _analyze_frame(self, frame, smooth, scores):
        import cv2
        import numpy as np
        h0, w0 = frame.shape[:2]
        # 缩小到 320 宽做检测（快）
        sz = 320
        small = cv2.resize(frame, (sz, sz))
        faces = []
        if hasattr(self.detector, "detect"):
            try:
                self.detector.setInputSize((sz, sz))
                _, faces = self.detector.detect(small)
            except Exception:
                faces = None
        if faces is None or len(faces) == 0:
            # 回退： Haar 级联（对低对比/侧面更宽容）
            try:
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                gray = cv2.equalizeHist(gray)
                rects = self.detector_detect_haar(gray)
                if len(rects) > 0:
                    faces = np.array([[r[0], r[1], r[2], r[3], 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] for r in rects], dtype=np.float32)
            except Exception:
                pass
        if faces is None or len(faces) == 0:
            self._miss_streak += 1
            if self._miss_streak % 10 == 0:
                log("face: no face detected yet (%d misses)" % self._miss_streak)
            return
        self._miss_streak = 0
        self.hit_frames += 1
        x, y, w, h = [float(v) for v in faces[0][:4]]
        # 映射回原图，裁剪面部，做 FER+ 预处理（64x64 灰度，0~1）
        sw = sz
        sx, sy = w0 / sw, h0 / sz
        fx0 = int(max(0, (x - 0.08 * w) * sx)); fy0 = int(max(0, (y - 0.10 * h) * sy))
        fx1 = int(min(w0, (x + 1.08 * w) * sx)); fy1 = int(min(h0, (y + 1.12 * h) * sy))
        if fx1 - fx0 < 20 or fy1 - fy0 < 20:
            return
        crop = frame[fy0:fy1, fx0:fx1]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        face = cv2.resize(gray, (64, 64)).astype(np.float32) / 255.0
        out = self.session.run(None, {"Input3": face.reshape(1, 1, 64, 64)})[0][0]
        e = np.exp(out - out.max())
        probs = e / e.sum()
        # 帧间平滑（0.6 旧 + 0.4 新）
        if smooth.any():
            smooth = smooth * 0.6 + probs.astype(np.float32) * 0.4
        else:
            smooth = probs.astype(np.float32)
        idx = int(np.argmax(smooth))
        label = self.LABELS[idx]
        score = float(smooth[idx])
        conf_ok = score >= 0.5
        scores.append((label, score, conf_ok))
        if len(scores) > 3:
            scores.pop(0)
        # 连续 3 帧一致才发通知（防抖）；高分中性也允许，避免沉默过久
        if len(scores) >= 3:
            labels = [s[0] for s in scores[-3:]]
            if len(set(labels)) == 1 and all(s[2] for s in scores[-3:]):
                self.last_raw = label
                self.last_score = score
                if label != self.last_label or time.time() - self.last_stable > 8:
                    self.last_label = label
                    self.last_stable = time.time()
                    if label != "neutral" or time.time() - self._last_neutral > 10:
                        if label == "neutral":
                            self._last_neutral = time.time()
                        if self.on_emotion:
                            self.on_emotion(label, score, True)
        else:
            # 高置信度中性表情也放行（阈值 0.6）便于演示
            if label == "neutral" and score >= 0.6:
                now = time.time()
                if now - getattr(self, "_last_neutral", 0) > 8:
                    self._last_neutral = now
                    self.last_label = "neutral"
                    self.last_score = score
                    self.last_stable = now
                    if self.on_emotion:
                        self.on_emotion(label, score, True)


# ---------- 语音服务 ----------
class Voice:
    """管理 tts_server / stt_server 子进程，并封装调用。"""

    def __init__(self):
        self.tts_proc = None
        self.stt_proc = None
        self.python = self._find_python()

    def _find_python(self):
        for c in (os.environ.get("XINYUE_PYTHON"), r"C:\Python314\python.exe", "python"):
            if c and (c == "python" or os.path.exists(c)):
                return c
        return "python"

    def tts_alive(self):
        h = http_get_json(f"http://127.0.0.1:{TTS_PORT}/health", 0.6)
        return bool(h and h.get("ok"))

    def stt_alive(self):
        h = http_get_json(f"http://127.0.0.1:{STT_PORT}/health", 0.6)
        return bool(h and h.get("ok"))

    def start_tts(self):
        if self.tts_alive():
            return True
        try:
            env = dict(os.environ, XINYUE_TTS_PORT=str(TTS_PORT), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            if os.path.isdir(os.path.join(VOICE_DIR, "pylib")) and not env.get("XINYUE_VOICE_PYLIB"):
                env["XINYUE_VOICE_PYLIB"] = os.path.join(VOICE_DIR, "pylib")
            self.tts_proc = subprocess.Popen(
                [self.python, "-X", "utf8", os.path.join(VOICE_DIR, "tts_server.py")],
                cwd=VOICE_DIR, env=env, creationflags=0x08000000,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log("tts server started pid", self.tts_proc.pid)
            return True
        except Exception as e:
            log("start_tts failed:", e)
            return False

    def start_stt(self):
        if self.stt_alive():
            return True
        try:
            # 模型目录按顺序探测，把找到的第一个传给 stt_server.py
            model_dir = next((d for d in _model_dirs() if os.path.exists(os.path.join(d, "model.int8.onnx"))), None)
            if model_dir is None:
                log("stt model not found in:", _model_dirs())
                return False
            env = dict(os.environ, XINYUE_STT_PORT=str(STT_PORT), PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                       XINYUE_STT_MODEL_DIR=model_dir)
            # 源码运行时显式带上 app/voice 作为依赖目录（打包后使用内嵌目录）
            if os.path.isdir(os.path.join(VOICE_DIR, "pylib")) and not env.get("XINYUE_VOICE_PYLIB"):
                env["XINYUE_VOICE_PYLIB"] = os.path.join(VOICE_DIR, "pylib")
            self.stt_proc = subprocess.Popen(
                [self.python, "-X", "utf8", os.path.join(VOICE_DIR, "stt_server.py")],
                cwd=VOICE_DIR, env=env, creationflags=0x08000000,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log("stt server started pid", self.stt_proc.pid, "model", model_dir)
            return True
        except Exception as e:
            log("start_stt failed:", e)
            return False

    def tts(self, text, style="normal", timeout=45):
        status, body = http_post_json(f"http://127.0.0.1:{TTS_PORT}/tts", {"text": text, "style": style}, timeout)
        if status == 200 and len(body) > 500:
            return body
        return None

    def stt(self, wav_bytes, timeout=120):
        status, body = http_post_json(f"http://127.0.0.1:{STT_PORT}/transcribe",
                                      {"wavBase64": base64.b64encode(wav_bytes).decode()}, timeout)
        if status == 200:
            try:
                return json.loads(body.decode("utf-8"))
            except Exception:
                return {"ok": False, "error": "解析失败"}
        return {"ok": False, "error": "听写服务返回 %s" % status}

    def stop_all(self):
        for p in (self.tts_proc, self.stt_proc):
            try:
                if p and p.poll() is None:
                    p.terminate()
            except Exception:
                pass


# ---------- 自定义绘制控件 ----------
def star_path(cx, cy, R, r, points=4, rot=-math.pi / 2):
    p = QPainterPath()
    for i in range(points * 2):
        ang = rot + i * math.pi / points
        rad = R if i % 2 == 0 else r
        x = cx + rad * math.cos(ang)
        y = cy + rad * math.sin(ang)
        if i == 0:
            p.moveTo(x, y)
        else:
            p.lineTo(x, y)
    p.closeSubpath()
    return p


class Sparkles(QtWidgets.QWidget):
    """月晕 + 旋转月轮 + 碎星 + 狐火。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.t = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)
        random.seed(7)
        self.sparks = [(random.random(), random.random(), random.random(), 3.0 + random.random() * 4.0, random.random() * math.tau) for _ in range(26)]
        self.mood = "normal"
        self.speaking = 0.0
        self.listening = 0.0

    def _tick(self):
        self.t += 0.05
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        W, H = self.width(), self.height()
        tt = self.t
        # 月晕
        halo = QRadialGradient(W * 0.5, H * 0.44, W * 0.55)
        halo.setColorAt(0.0, QColor(255, 236, 200, 46))
        halo.setColorAt(0.32, QColor(226, 183, 106, 24))
        halo.setColorAt(0.6, QColor(140, 60, 120, 14))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(halo)); p.setPen(Qt.NoPen)
        p.drawEllipse(QPoint(W // 2, int(H * 0.44)), W * 0.62, H * 0.56)
        # 月轮（旋转虚线环）
        cx, cy = W / 2.0, H * 0.455
        R = W * 0.42
        pen = QPen(QColor(226, 183, 106, 70)); pen.setWidthF(1.2); pen.setStyle(Qt.DashLine)
        p.setPen(pen); p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPoint(int(cx), int(cy)), int(R), int(R))
        pen2 = QPen(QColor(226, 183, 106, 48)); pen2.setWidthF(1.0)
        p.setPen(pen2)
        p.drawEllipse(QPoint(int(cx), int(cy)), int(R * 1.14), int(R * 1.14))
        # 旋转月纹：4 颗星沿轨道
        for k in range(4):
            ang = tt * 0.35 + k * math.pi / 2
            sx = cx + R * 0.86 * math.cos(ang)
            sy = cy + R * 0.86 * math.sin(ang)
            p.setPen(Qt.NoPen); p.setBrush(QColor(244, 220, 166, 120))
            p.drawPath(star_path(sx, sy, 4.5, 1.3, 4, ang))
        # 碎星
        for (fx, fy, ph, sp, d) in self.sparks:
            tw = 0.5 + 0.5 * math.sin(tt * (0.8 + sp * 0.25) + d)
            if tw < 0.15:
                continue
            sx, sy = fx * W, fy * H * 0.86
            a = int(220 * tw)
            p.setPen(Qt.NoPen); p.setBrush(QColor(244, 222, 170, a))
            size = 2.2 + sp * 0.55 * tw
            p.drawPath(star_path(sx, sy, size, size * 0.30, 4, tt * 0.4 + d))
        # 狐火
        for k, (fx, fy, col) in enumerate([(0.17, 0.50, (255, 236, 205)), (0.85, 0.36, (244, 214, 160)), (0.24, 0.24, (255, 228, 190))]):
            fx2 = fx * W + math.sin(tt * 0.9 + k * 2.1) * 7
            fy2 = fy * H + math.cos(tt * 0.7 + k * 1.3) * 10
            rad = 7 + 2.5 * math.sin(tt * 1.4 + k)
            grad = QRadialGradient(fx2, fy2, rad * 3.2)
            grad.setColorAt(0.0, QColor(col[0], col[1], col[2], 190))
            grad.setColorAt(0.35, QColor(226, 150, 90, 88))
            grad.setColorAt(1.0, QColor(226, 150, 90, 0))
            p.setPen(Qt.NoPen); p.setBrush(QBrush(grad))
            p.drawEllipse(QPoint(int(fx2), int(fy2)), int(rad * 3.2), int(rad * 3.2))
        if self.speaking > 0.01:
            for k in range(2):
                rr = R * (1.0 + 0.12 * k) + 10 * (1 + math.sin(tt * 5 + k))
                pen = QPen(QColor(244, 220, 166, int(90 * self.speaking))); pen.setWidthF(2.0)
                p.setPen(pen); p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPoint(int(cx), int(cy)), int(rr * 1.02), int(rr * 1.02))
        p.end()


class PetArt(QtWidgets.QWidget):
    """立绘绘制：动画由状态驱动。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.pix = QPixmap(os.path.join(ASSETS, "xinyuehu-full.png"))
        self.t = 0.0
        self.state = "idle"
        self.mood = "normal"
        self.filter = "moon"
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def _tick(self):
        self.t += 0.033
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        W, H = self.width(), self.height()
        if self.pix.isNull():
            p.end(); return
        t = self.t
        st = self.state
        mood = self.mood
        # ---- 变换参数 ----
        scale = 1.0
        dx = dy = 0.0
        rot = 0.0
        if st == "idle":
            dy = -4.0 * (0.5 + 0.5 * math.sin(t * 2 * math.pi / 4.2))
            scale = 1.0 + 0.002 * math.sin(t * 2 * math.pi / 4.2)
        elif st == "dragging":
            scale = 1.04; rot = 0.02 * math.sin(t * 3)
        elif st == "listening":
            scale = 1.0 + 0.012 * (0.5 + 0.5 * math.sin(t * 4.0))
        elif st == "listening":
            scale = 1.012; dx = 1.0 * math.sin(t * 6)
        elif st == "speaking":
            dy = -3.0 - 2.0 * math.sin(t * 17.5)
            scale = 1.006 + 0.005 * math.sin(t * 17.5)
        elif st == "thinking":
            rot = 0.018 + 0.006 * math.sin(t * 2.4)
        if mood == "happy" and st == "idle":
            dy = -7.0 * (0.5 + 0.5 * math.sin(t * 7.0))
        elif mood == "playful" and st == "idle":
            rot = 0.028 * math.sin(t * 4.4)
        elif mood == "shy" and st == "idle":
            rot = 0.018 * math.sin(t * 3.4); dy = -1.5 * (0.5 + 0.5 * math.sin(t * 3.4))
        elif mood == "sad" and st == "idle":
            dy = 3.0 + 1.5 * math.sin(t * 2.2); scale = 0.99
        elif mood == "sleepy" and st == "idle":
            dy = 1.5 + 1.5 * math.sin(t * 1.0); scale = 1.0 + 0.004 * math.sin(t * 1.0)
        elif mood == "angry" and st == "idle":
            dx = 4.0 * math.sin(t * 30) * max(0.0, math.cos(t * 2.6))
        elif mood == "cold" and st == "idle":
            dy = -1.0 * (0.5 + 0.5 * math.sin(t * 2.0)); scale = 0.995
        elif mood == "thinking" and st == "idle":
            rot = 0.014 * math.sin(t * 2.4)

        # ---- 目标矩形 ----
        pw, ph = self.pix.width(), self.pix.height()
        # 立绘：底部锚定，顶部留出气泡空间；宽不超过窗口八成
        max_w = W * 0.80
        max_h = H - 150
        sc = min(max_w / pw, max_h / ph)
        target_w = pw * sc
        target_h = ph * sc
        ax = W / 2.0
        ay = H - 42  # 底部锚点
        # ---- 阴影椭圆 ----
        sh = QRadialGradient(ax, ay, target_w * 0.36)
        sh.setColorAt(0.0, QColor(0, 0, 0, 170)); sh.setColorAt(0.55, QColor(0, 0, 0, 60)); sh.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen); p.setBrush(QBrush(sh))
        p.drawEllipse(QPoint(int(ax), int(ay + 4)), int(target_w * 0.36), 14)

        p.save()
        p.translate(ax + dx, ay + dy)
        p.rotate(math.degrees(rot))
        p.scale(scale, scale)
        # 光晕
        glow = QRadialGradient(0, -target_h * 0.5, target_w * 0.6)
        glow.setColorAt(0.0, QColor(255, 228, 180, int(34 + 16 * math.sin(t * 1.3))))
        glow.setColorAt(1.0, QColor(255, 228, 180, 0))
        p.setPen(Qt.NoPen); p.setBrush(QBrush(glow))
        p.drawEllipse(QPoint(0, int(-target_h * 0.5)), int(target_w * 0.6), int(target_h * 0.55))
        # 立绘
        p.drawPixmap(QPointF(-target_w / 2.0, -target_h), self.pix.scaled(int(target_w), int(target_h), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        p.restore()

        # ---- 滤镜叠层 ----
        if self.filter in ("crimson", "gold", "night") and not self.pix.isNull():
            # 用原图副本 + 半透明染色
            tint = {"crimson": QColor(190, 40, 50, 38), "gold": QColor(226, 183, 106, 34), "night": QColor(30, 30, 80, 70)}[self.filter]
            pm = self.pix.scaled(int(target_w), int(target_h), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            tinted = QPixmap(pm.size()); tinted.fill(Qt.transparent)
            tp = QPainter(tinted); tp.setCompositionMode(QPainter.CompositionMode_Source); tp.drawPixmap(0, 0, pm); tp.setCompositionMode(QPainter.CompositionMode_SourceAtop); tp.fillRect(tinted.rect(), tint); tp.end()
            p.save()
            p.translate(ax + dx, ay + dy); p.rotate(math.degrees(rot)); p.scale(scale, scale)
            p.drawPixmap(QPointF(-target_w / 2.0, -target_h), tinted)
            p.restore()

        # ---- 月亮徽标（悬浮在立绘左上方外缘）----
        gx, gy = ax - target_w * 0.46, ay - target_h * 0.90 + 4 * math.sin(t * 1.1)
        p.save()
        p.translate(gx, gy); p.rotate(-6 + 6 * math.sin(t * 0.8))
        p.setPen(QPen(QColor(226, 183, 106), 1.6)); p.setBrush(QColor(20, 8, 12, 225))
        p.drawEllipse(QPoint(0, 0), 17, 17)
        p.setPen(Qt.NoPen); p.setBrush(QColor(214, 170, 96))
        moon = QPainterPath(); moon.addEllipse(QPoint(-2, 0), 10, 10); moon.addEllipse(QPoint(4, -3), 10, 10)
        p.drawPath(moon.simplified())
        p.restore()

        # ---- 情绪符号 ----
        if st == "speaking" or (mood == "happy" and st == "idle"):
            # 音符/笑
            pass
        if mood == "sleepy" and st == "idle":
            for k in range(3):
                ph = (t * 0.35 + k * 0.33) % 1.0
                sz = 14 + 8 * ph
                f = QFont("Segoe UI", int(sz), QFont.Bold)
                p.setFont(f)
                p.setPen(QColor(244, 220, 166, int(210 * (1 - ph))))
                p.drawText(int(ax + target_w * 0.34 + 18 * ph), int(ay - target_h * 0.80 - 34 * ph), "z")
        if mood == "shy" and st == "idle":
            # 腮红心
            for (ox, oy, s) in [(target_w * 0.16, -target_h * 0.52, 8), (target_w * 0.25, -target_h * 0.44, 5)]:
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 130, 140, 190))
                p.drawEllipse(QPoint(int(ax + ox), int(ay + oy)), s, s * 0.8)
        if mood == "angry" and st == "idle":
            p.setPen(QPen(QColor(255, 110, 90, 220), 3)); p.setBrush(Qt.NoBrush)
            bx, by = ax + target_w * 0.30, ay - target_h * 0.80
            p.drawLine(bx, by, bx + 10, by - 4); p.drawLine(bx + 10, by, bx, by - 4)
        if mood == "thinking" and st == "idle":
            for k in range(3):
                a = 120 + 80 * math.sin(t * 2.2 + k * 0.9)
                p.setPen(Qt.NoPen); p.setBrush(QColor(200, 190, 230, int(a)))
                p.drawEllipse(QPoint(int(ax + target_w * 0.33 + k * 9), int(ay - target_h * 0.82 - k * 3)), 3, 3)
        if st == "listening":
            # 声波
            for k in range(5):
                a = 0.5 + 0.5 * math.sin(t * 9 + k * 1.2)
                hh = 8 + 20 * a
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 120, 130, int(150 + 90 * a)))
                bx = ax - target_w * 0.30 + k * 9
                p.drawRoundedRect(QRect(int(bx), int(ay - target_h * 0.86 - hh / 2), 4, int(hh)), 2, 2)
        p.end()


# ---------- 主窗口 ----------
class PetWindow(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.persona = Persona()
        self.cfg["_persona_prompt"] = self.persona.prompt
        self.voice = Voice()
        self.history = []          # 发给模型
        self.transcript = []       # 对话面板
        self.mood = "normal"
        self.state = "idle"
        self.busy = False
        self.last_reply = ""
        self.last_emotion = "normal"
        self.last_user_text = ""
        self.face_score = 0.0
        self.face_motion = ""
        self.drag_origin = None
        self.press_pos = None
        self.dragging = False
        self.moved = False
        self.hovered = False
        self.chat_open = False
        self.settings_open = False
        self.recording = False
        self.rec_source = None
        self.rec_buffer = None
        self.rec_silence = 0.0
        self.rec_started = 0.0
        self.rec_timer = QTimer(self); self.rec_timer.timeout.connect(self._rec_tick); self.rec_timer.setInterval(120)
        self.mic_level = 0.0
        # 持续语音模式：开启后自动循环「聆听 → 回答 → 播报 → 再聆听」直到手动关闭
        self.voice_session = False
        self.voice_busy_until = 0.0        # STT/回复/播报处理中，暂停聆听
        self.voice_next_listen_at = 0.0    # 下次开始聆听的时间戳
        self.voice_session_timer = QTimer(self); self.voice_session_timer.timeout.connect(self._voice_session_tick); self.voice_session_timer.setInterval(350)
        self._last_speech_ts = 0.0
        self.recent_bubble_text = ""
        self._pend_drag_local = None
        # 面部捕捉状态
        self.face = None
        self.face_label = ""
        self.face_last_speak = 0.0
        self.face_last_auto_label = ""
        self.face_auto_timer = QTimer(self); self.face_auto_timer.setSingleShot(True)
        self.face_auto_timer.timeout.connect(self._auto_speak_request)
        self.face_auto_busy = False
        self._face_last_valid_label = ""
        self._face_spoke_once = False
        # 情境感知（屏幕/声音/表情/动作/活跃度 → 主动建议）
        self.aware = None
        self.aware_timer = QTimer(self); self.aware_timer.timeout.connect(self._aware_tick); self.aware_timer.setInterval(1000)
        self.aware_state = {}
        self.aware_advice_busy = False

        # 窗口属性
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setWindowTitle("心月狐 · 桌宠")
        self.setMouseTracking(True)
        self.resize(520, 740)
        self._place_window()

        # 子控件
        self.sparkles = Sparkles(self); self.sparkles.resize(self.size()); self.sparkles.show()
        self.art = PetArt(self); self.art.resize(self.size()); self.art.show()
        self.art.filter = self.cfg.get("filter", "moon")
        self.sparkles.mood = self.mood

        # 音频
        self.music_out = QtMultimedia.QAudioOutput(self)
        self.music_out.setVolume(float(self.cfg.get("ttsVolume", 0.9)))
        self.player = QtMultimedia.QMediaPlayer(self)
        self.player.setAudioOutput(self.music_out)
        self.player.playbackStateChanged.connect(self._on_play_state)
        self.player.errorOccurred.connect(self._on_play_error)
        self.tmp_audio = os.path.join(tempfile.gettempdir(), "xinyue_tts_%s.mp3" % os.getpid())

        # 托盘
        self.tray = None
        self._build_tray()

        # 定时器
        self.greet_timer = QTimer(self); self.greet_timer.setSingleShot(True)
        self.greet_timer.timeout.connect(self._greet)
        self.bubble_timer = QTimer(self); self.bubble_timer.setSingleShot(True)
        self.bubble_timer.timeout.connect(self._hide_bubble)

        # 启动语音服务（异步）
        QTimer.singleShot(300, self._boot_voice)

        if self.cfg.get("autoGreet", True):
            self.greet_timer.start(1200)

        # 若此前开启过面部捕捉，启动时自动恢复（OCR 失败不打扰）
        if self.cfg.get("faceEnabled"):
            QTimer.singleShot(1500, lambda: self.set_face_enabled(True))

        # 情境感知：仅当用户之前主动开启过才恢复（默认关闭）
        if self.cfg.get("awareEnabled"):
            QTimer.singleShot(2000, lambda: self.set_aware_enabled(True))

        log("PetWindow created", self.geometry())

    # ---------- 情境感知 ----------
    def set_aware_enabled(self, enabled=False):
        enabled = bool(enabled)
        if bool(self.cfg.get("awareEnabled")) == enabled and bool(self.aware and self.aware.enabled) == enabled:
            return
        self.cfg["awareEnabled"] = enabled
        save_config(self.cfg)
        if enabled:
            try:
                import awareness as _aw
            except Exception as e:
                log("aware import failed:", e)
                self._show_bubble("情境感知模块载入失败：%s" % e)
                self.cfg["awareEnabled"] = False
                save_config(self.cfg)
                return
            if self.aware is None:
                self.aware = _aw.Awareness(on_advice=self._on_aware_advice, on_state=self._aware_state_update)
            self.aware.interval = float(self.cfg.get("awareInterval", 60) or 60)
            self.aware.change_trigger = bool(self.cfg.get("awareChangeTrigger", True))
            self.aware.screen_enabled = bool(self.cfg.get("awareScreen", True))
            self.aware.start(self.aware_timer)
            self.aware_timer.start()
            log("awareness started")
            self._show_bubble("情境感知开了。我会偶尔留意你的屏幕和状态，给点小建议。")
        else:
            if self.aware is not None:
                self.aware.stop()
            self.aware_timer.stop()
            log("awareness stopped")
        if self.tray and hasattr(self, "a_aware"):
            self.a_aware.setChecked(bool(self.cfg.get("awareEnabled")))
        dlg = getattr(self, "settings_dialog", None)
        if dlg is not None:
            try:
                dlg.sync_aware_ui()
            except Exception:
                pass

    def _aware_tick(self):
        try:
            if self.aware is None or not self.aware.enabled:
                return
            self.aware.face_label = self.face_label or ""
            self.aware.face_score = getattr(self, "face_score", 0.0)
            self.aware.face_motion = getattr(self, "face_motion", "")
            self.aware.last_speech = (self.last_user_text or "")[-60:] if hasattr(self, "last_user_text") else ""
            # 声音：录音时用实时电平，否则 0
            try:
                self.aware.voice.sample(getattr(self, "mic_level", 0.0) if self.recording else 0.0)
            except Exception:
                pass
            self.aware.tick()
        except Exception as e:
            log("aware tick err:", e)

    def _aware_state_update(self, st):
        self.aware_state = st or {}
        self.update()

    def _on_aware_advice(self, snap, reason):
        """情境感知触发：生成一条主动建议（DeepSeek 看图/看描述），并说出来。"""
        if reason != "manual" and (self.busy or self.recording or self.voice_session or self.aware_advice_busy):
            if self.aware is not None:
                self.aware.advice_done()
            return
        if self.busy or self.recording or self.aware_advice_busy:
            # 手动触发但正忙：不打断，稍后再来
            if self.aware is not None:
                self.aware.advice_done()
            return
        self.aware_advice_busy = True
        self._aware_advice(snap, reason)

    def _aware_advice(self, snap, reason):
        desc = snap.describe()
        log("aware advice trigger:", reason, "|", desc[:100])
        # 有 API Key：把当前快照（+ 屏幕缩略图）交给 DeepSeek，请它以心月狐的口吻给一句建议
        if self.cfg.get("apiKey"):
            img_b64 = None
            if self.cfg.get("awareScreen", True) and self.aware is not None and self.aware._last_img is not None:
                try:
                    from awareness import ScreenFeatureExtractor
                    png = ScreenFeatureExtractor.to_png_bytes(self.aware._last_img, max_w=960)
                    if png:
                        import base64 as _b64
                        img_b64 = _b64.b64encode(png).decode()
                except Exception:
                    img_b64 = None
            self.busy = True
            self.set_state("thinking"); self.set_mood("thinking")

            def worker():
                try:
                    res = post_deepseek_vision(self.cfg, self._aware_prompt(snap, reason), img_b64, [])
                except Exception as e:
                    res = {"ok": False, "error": str(e)}
                QTimer.singleShot(0, self, lambda: self._finish_aware_advice(snap, reason, res))
            threading.Thread(target=worker, daemon=True).start()
        else:
            self._finish_aware_advice(snap, reason, None)

    def _aware_prompt(self, snap, reason):
        desc = snap.describe()
        extra = "画面刚刚有明显变化。" if reason == "change" else ""
        return (
            "（系统提示：你在帮对方看顾桌面。当前情境：%s。%s"
            "请以《鸣潮》心月狐的身份，结合你看到/知道的当下情况，自然地主动给他一句很短的关心或建议，"
            "不超过 25 个字；不要解释你在看屏幕或摄像头，不要说被监控之类的话。直接说话即可。"
            "如果画面是游戏，可以顺手点评或提醒；如果对方很久没动，可以关心一句。）"
        ) % (desc or "暂无更多信息", extra)

    def aware_now_test(self):
        """设置里的测试按钮：马上看一次当前情境并说一句。"""
        if self.aware is None or not self.aware.enabled:
            self.set_aware_enabled(True)
        if self.aware is None or not self.aware.enabled:
            return
        try:
            self.aware.tick()
        except Exception:
            pass
        snap = self.aware.snapshot
        self._aware_advice(snap, "manual")

    def _sync_aware_dialog(self):
        dlg = getattr(self, "settings_dialog", None)
        if dlg is not None:
            try:
                dlg.sync_aware_ui()
            except Exception:
                pass

    def _finish_aware_advice(self, snap, reason, res):
        self.busy = False
        self.aware_advice_busy = False
        if self.aware is not None:
            self.aware.advice_done()
        text = None
        mood = "normal"
        if res and res.get("ok") and res.get("text"):
            txt, emo = self.persona.parse_reply(res["text"])
            if txt:
                text, mood = txt[:80], emo
        if not text:
            text, mood = self._aware_local_advice(snap)
        self.set_state("idle"); self.set_mood(mood)
        self._show_bubble(text)
        if self.cfg.get("ttsEngine") != "off":
            self.speak_reply(text, mood)
        log("aware advice:", text[:40])

    def _aware_local_advice(self, snap):
        """没 Key 时的本地兜底建议。"""
        mins = snap.scene_minutes
        proc = (snap.window or {}).get("process", "") if isinstance(snap.window, dict) else ""
        title = (snap.window or {}).get("title", "") if isinstance(snap.window, dict) else ""
        gamey = any(k in (title + " " + proc).lower() for k in (
            "steam", "game", "wuthering", "鸣潮", "原神", "崩坏", "valorant", "lol", "league",
            "cs", "pubg", "minecraft", "fortnite", "genshin", "dota", "apex", "overwatch"))
        if mins >= 90:
            return ("已经盯着屏幕一个半小时多了。起来走两步，喝口水，我等你回来。", "sleepy")
        if mins >= 45:
            return ("都坐了快一个钟头了，歇歇眼睛吧，别把自己熬干了。", "sleepy")
        if snap.activity and snap.activity.get("idle", 0) > 300:
            return ("这半天没见你动一下……是睡着了，还是睡着了？", "playful")
        if snap.face in ("sad", "fear", "angry"):
            return ("看你脸色不太对。有什么烦的，说给我听听？", "sad")
        if snap.face == "happy":
            return ("心情不错嘛。这份好心情，可别藏着。", "happy")
        if gamey:
            return ("玩得正起劲呢……别熬太晚，眼睛要紧。", "normal")
        return ("忙了这么久，也歇一歇吧。", "normal")


    # ---------- 面部捕捉 ----------
    def _on_face_emotion(self, label, score, stable):
        """工作线程回调（FaceCapture 线程）→ 交给 GUI 线程处理。"""
        QTimer.singleShot(0, self, lambda: self._face_emotion_ui(label, score, stable))

    def _face_emotion_ui(self, label, score, stable):
        log("face emotion:", label, round(score, 2))
        self.face_label = label
        self.face_score = float(score or 0.0)
        # 高兴 → 欢快，惊讶/难过 → 低落/关切
        if label in ("happy", "surprised"):
            self.set_mood("happy" if label == "happy" else "playful")
        elif label == "sad":
            self.set_mood("sad")
        elif label in ("angry", "disgusted"):
            self.set_mood("angry")
        elif label == "fear":
            self.set_mood("shy")
        elif label == "contempt":
            self.set_mood("cold")
        else:
            self.set_mood("normal")
        # 主动发言（带冷却）：识别到与上一次不同的表情，或超过冷却间隔；语音会话期间不抢话
        now = time.time()
        if self.cfg.get("faceAutoSpeak", True) and not self.busy and not self.recording and not self.voice_session:
            changed = label != getattr(self, "_face_last_valid_label", "")
            if (changed or now - self.face_last_speak > max(8, int(self.cfg.get("faceInterval", 25)))) \
                    and now - self.face_last_speak > 8:
                self.face_last_speak = now
                self.face_last_auto_label = label
                self._face_last_valid_label = label
                # 稍等一下，避免抢话
                self.face_auto_timer.start(1200)

    def _auto_speak_request(self):
        if self.cfg.get("faceEnabled") and self.cfg.get("faceAutoSpeak", True) and not self.voice_session:
            self.face_auto_busy = True
            self.auto_speak(self.face_label or "neutral")

    def _build_face_prompt(self, label):
        cn = FaceCapture.CN.get(label, label)
        return ("（系统提示：你看到对方的表情现在是「%s」。请以心月狐的身份，顺着这个表情自然地主动说一句关心、调侃或陪伴的话。"
                "要求：不超过 25 个字，直接说话，不要解释你在看摄像头。）") % cn

    def auto_speak(self, label):
        """根据摄像头识别到的表情，主动说一句（本地模板或 DeepSeek）。"""
        if self.busy:
            self.face_auto_busy = False
            return
        cn = FaceCapture.CN.get(label, label)
        lines = {
            "happy": ("你笑得真好看。", "心情这么好，要不要跟我说说？", "瞧你乐的……把这份开心分我一点。"),
            "sad": ("怎么闷闷不乐的？过来，我陪你待一会儿。", "你的眉头皱起来了。有心事就说给我听。"),
            "angry": ("别气了。若是有人惹你，告诉我，我替你记着。", "气大伤身，先深吸一口气。"),
            "surprised": ("哦？是看到了什么不得了的事么？", "你这惊讶的样子，倒让我好奇了。"),
            "disgusted": ("这一脸嫌弃……是我刚才说错什么了？", "喂，别用那种眼神看我。"),
            "fear": ("别怕，我在呢。", "看你有点紧张，要喝口水压压惊么？"),
            "contempt": ("啧，又是这副不屑的神情。", "怎么，看不上我刚才的话？"),
            "neutral": ("发什么呆呢？要不要和我说说话？", "嗯？在忙么？累了就歇一歇。"),
        }
        chosen = random.choice(lines.get(label, lines["neutral"]))
        # 有 Key 时用 DeepSeek 生成更自然的一句；失败或没 Key 用本地模板
        if self.cfg.get("apiKey") and not self.busy:
            self.busy = True
            self.set_state("thinking"); self.set_mood(FaceCapture.MOOD.get(label, "normal"))
            self._show_bubble("……", hold=False)

            def worker():
                try:
                    r = post_deepseek(self.cfg, self._build_face_prompt(label), [])
                    res = r if r and r.get("ok") else {"ok": False}
                except Exception:
                    res = {"ok": False}
                QTimer.singleShot(0, self, lambda: self._finish_auto_speak(label, chosen, res))
            threading.Thread(target=worker, daemon=True).start()
        else:
            self._finish_auto_speak(label, chosen, None)

    def _finish_auto_speak(self, label, fallback, res):
        self.busy = False
        self.face_auto_busy = False
        text = None
        mood = FaceCapture.MOOD.get(label, "normal")
        if res and res.get("ok") and res.get("text"):
            txt, emo = self.persona.parse_reply(res["text"])
            if txt:
                text, mood = txt, emo
        if not text:
            text = fallback
        self.set_state("idle"); self.set_mood(mood)
        self._show_bubble(text)
        log("auto_speak:", label, "->", text[:30], "tts:", self.cfg.get("ttsEngine"))
        if self.cfg.get("ttsEngine") == "off":
            return
        if not self.voice.tts_alive():
            self.voice.start_tts()
        self.speak_reply(text, mood)

    # ---------- 窗口位置 ----------
    def _place_window(self):
        saved = load_window_pos()
        scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
        if saved:
            x = min(max(saved[0], scr.left() - 200), scr.right() - 160)
            y = min(max(saved[1], scr.top() - 100), scr.bottom() - 160)
        else:
            # 默认靠屏幕左侧，避开右侧可能被其他窗口遮挡的区域
            x = scr.left() + 40
            y = scr.bottom() - self.height() - 10
        self.move(x, y)
        self._pending_pos = (x, y)

    def _boot_voice(self):
        self.voice.start_tts()
        self.voice.start_stt()
        log("voice servers:", "tts_alive", self.voice.tts_alive(), "stt_alive", self.voice.stt_alive())
        # STT 模型加载较重，轮询直到就绪
        self._stt_polls = 0
        self._stt_timer = QTimer(self)
        self._stt_timer.timeout.connect(self._poll_stt)
        self._stt_timer.start(1500)

    def _poll_stt(self):
        self._stt_polls += 1
        alive = self.voice.stt_alive()
        if alive or self._stt_polls > 40:
            self._stt_timer.stop()
            log("stt ready" if alive else "stt not ready after polling", "polls", self._stt_polls)

    # ---------- 托盘 ----------
    def _make_icon(self):
        pm = QPixmap(os.path.join(ASSETS, "icon.png"))
        return QIcon(pm)

    def _build_tray(self):
        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            log("no system tray available")
            return
        self.tray = QtWidgets.QSystemTrayIcon(self._make_icon(), self)
        self.tray.setToolTip("心月狐 · 桌宠")
        menu = QtWidgets.QMenu()
        a_show = QAction("召唤心月狐", self); a_show.triggered.connect(self._show_pet); menu.addAction(a_show)
        a_hide = QAction("隐藏到托盘", self); a_hide.triggered.connect(self._hide_to_tray); menu.addAction(a_hide)
        menu.addSeparator()
        self.a_top = QAction("置顶显示", self); self.a_top.setCheckable(True); self.a_top.setChecked(self.cfg.get("alwaysOnTop", True))
        self.a_top.triggered.connect(self._toggle_top); menu.addAction(self.a_top)
        self.a_mute = QAction("安静模式（关闭语音）", self); self.a_mute.setCheckable(True); self.a_mute.setChecked(self.cfg.get("ttsEngine") == "off")
        self.a_mute.triggered.connect(self._toggle_mute_menu); menu.addAction(self.a_mute)
        self.a_face = QAction("面部捕捉（看表情说话）", self); self.a_face.setCheckable(True); self.a_face.setChecked(bool(self.cfg.get("faceEnabled")))
        self.a_face.triggered.connect(self.set_face_enabled); menu.addAction(self.a_face)
        self.a_voice = QAction("语音会话（持续聆听）", self); self.a_voice.setCheckable(True); self.a_voice.setChecked(False)
        self.a_voice.triggered.connect(self._toggle_voice_session_action); menu.addAction(self.a_voice)
        self.a_aware = QAction("情境感知（看屏幕/状态给建议）", self); self.a_aware.setCheckable(True); self.a_aware.setChecked(bool(self.cfg.get("awareEnabled")))
        self.a_aware.triggered.connect(self.set_aware_enabled); menu.addAction(self.a_aware)
        self.menu_voice = menu  # 用于 contextMenuEvent 同步勾选态
        menu.addSeparator()
        a_set = QAction("设置…", self); a_set.triggered.connect(self.open_settings); menu.addAction(a_set)
        menu.addSeparator()
        a_quit = QAction("退出", self); a_quit.triggered.connect(self._quit); menu.addAction(a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _hide_to_tray(self):
        self._want_visible = False
        self.hide()

    def _tray_activated(self, reason):
        if reason == QtWidgets.QSystemTrayIcon.Trigger:
            if self.isVisible():
                self._hide_to_tray()
            else:
                self._show_pet()
        elif reason == QtWidgets.QSystemTrayIcon.DoubleClick:
            self._show_pet()

    def _show_pet(self):
        self._want_visible = True
        self.show()
        self.raise_()
        self.activateWindow()
        if self.geometry().x() + 50 < 0 or self.geometry().y() + 50 < 0:
            scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
            self.move(scr.right() - self.width() - 20, scr.bottom() - self.height() - 10)

    def _toggle_top(self, checked):
        self.cfg["alwaysOnTop"] = bool(checked); save_config(self.cfg)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(checked))
        self.show()

    def _toggle_mute_menu(self, checked):
        self.cfg["ttsEngine"] = "off" if checked else "auto"
        save_config(self.cfg)
        if checked:
            self.stop_audio()

    def _toggle_voice_session_action(self, checked=False):
        self.toggle_mic()

    def set_face_enabled(self, checked=False):
        self.set_face_enabled_internal(bool(checked))

    def set_face_enabled_internal(self, enabled):
        # 真正的启停入口（set_face_enabled 调到这里）
        if bool(self.cfg.get("faceEnabled")) == enabled and (self.face is not None and self.face.running) == enabled:
            return
        self.cfg["faceEnabled"] = enabled
        save_config(self.cfg)
        if enabled:
            if self.face is None:
                self.face = FaceCapture(on_emotion=self._on_face_emotion)
            if not self.face.start():
                msg = "摄像头启动失败：" + (self.face.error or "未知原因")
                log(msg)
                self._show_bubble(msg)
                self.cfg["faceEnabled"] = False
                save_config(self.cfg)
                return
            log("face capture started")
            self._show_bubble("嗯？摄像头亮了……让我看看你的脸。")
        else:
            if self.face is not None:
                self.face.stop()
            log("face capture stopped")
        if self.tray and hasattr(self, "a_face"):
            self.a_face.setChecked(bool(self.cfg.get("faceEnabled")))

    def _quit(self, reason="?"):
        self._quitting = True
        log("quit requested")
        try:
            self.stop_voice_session(bubble="")
        except Exception:
            pass
        try:
            if self.face is not None:
                self.face.stop()
        except Exception:
            pass
        try:
            self.face_auto_timer.stop()
        except Exception:
            pass
        try:
            if self.aware is not None:
                self.aware.stop()
            self.aware_timer.stop()
        except Exception:
            pass
        save_config(self.cfg)
        self.voice.stop_all()
        QtWidgets.QApplication.quit()

    # ---------- 气泡 ----------
    def _show_bubble(self, text, hold=True, ms=None):
        self.recent_bubble_text = text or ""
        self.bubble_timer.stop()
        if hold:
            if ms is None:
                ms = max(4500, min(16000, 2600 + len(text or "") * 95))
            self.bubble_timer.start(ms)
        self.update()

    def _hide_bubble(self):
        self.recent_bubble_text = ""
        self.update()

    # ---------- 状态 ----------
    def set_state(self, st):
        self.state = st
        self.art.state = st
        self.sparkles.speaking = 1.0 if st == "speaking" else 0.0
        self.update()

    def set_mood(self, mood):
        if mood not in self.persona.emotions:
            mood = "normal"
        self.mood = mood
        self.art.mood = mood
        self.sparkles.mood = mood
        self.update()

    def _greet(self):
        if self.isVisible() and not self.busy:
            g = random.choice(self.persona.greetings or ["你来了。倦了，便与我说两句吧。"])
            self._show_bubble(g)

    # ---------- 鼠标：移窗 / 双击对话 / 右键菜单 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if e.position().y() < 110 and self.recent_bubble_text:
                return  # 点气泡区域不触发拖拽
            self.drag_origin = self.geometry().topLeft()
            self.press_pos = e.globalPosition().toPoint()
            self.dragging = True
            self.moved = False
            e.accept()

    def mouseMoveEvent(self, e):
        if self.dragging and self.drag_origin is not None:
            d = e.globalPosition().toPoint() - self.press_pos
            if not self.moved and (abs(d.x()) > 4 or abs(d.y()) > 4):
                self.moved = True
                self.set_state("dragging")
            if self.moved:
                self.move(self.drag_origin + d)
                e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.dragging:
            self.dragging = False
            if self.moved:
                self.set_state("idle")
                save_window_pos(self.x(), self.y())
            e.accept()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.open_chat()
            e.accept()

    def contextMenuEvent(self, e):
        menu = QtWidgets.QMenu(self)
        a_chat = menu.addAction("💬 对话")
        a_chat.triggered.connect(self.open_chat)
        a_set = menu.addAction("⚙ 设置")
        a_set.triggered.connect(self.open_settings)
        a_mute = menu.addAction("🔊 语音" if self.cfg.get("ttsEngine") != "off" else "🔇 语音（已静音）")
        a_mute.triggered.connect(self._toggle_voice)
        a_session = menu.addAction("🎙 退出语音会话" if self.voice_session else "🎙 开始语音会话（持续聆听）")
        a_session.triggered.connect(self.toggle_mic)
        a_aware = menu.addAction("👁 关闭情境感知" if self.cfg.get("awareEnabled") else "👁 开启情境感知（看屏幕给建议）")
        a_aware.triggered.connect(lambda: self.set_aware_enabled(not self.cfg.get("awareEnabled")))
        a_hide = menu.addAction("▫ 隐藏到托盘")
        a_hide.triggered.connect(self.hide)
        menu.addSeparator()
        a_quit = menu.addAction("退出")
        a_quit.triggered.connect(self._quit)
        menu.exec(e.globalPos())

    def enterEvent(self, e):
        self.hovered = True; self.update()
    def leaveEvent(self, e):
        self.hovered = False; self.update()

    def _toggle_voice(self):
        self.cfg["ttsEngine"] = "auto" if self.cfg.get("ttsEngine") == "off" else "off"
        save_config(self.cfg)
        if self.cfg["ttsEngine"] == "off":
            self.stop_audio()
            if self.voice_session:
                self.stop_voice_session(bubble="……好吧，我不出声。")
            else:
                self._show_bubble("……好吧，我不出声。")
        else:
            self._show_bubble("那便让你听听我的声音。")
        if self.tray and hasattr(self, "a_mute"):
            self.a_mute.setChecked(self.cfg["ttsEngine"] == "off")
        self.update()

    def toggle_voice_session(self):
        """供设置/托盘/右键菜单调用：开启或结束持续语音模式。"""
        self.toggle_mic()

    # ---------- 对话 ----------
    def open_chat(self):
        if self.chat_open:
            return
        self.chat_open = True
        self.chat_dialog = ChatDialog(self)
        self.chat_dialog.show()
        self.chat_dialog.raise_()

    def on_chat_closed(self):
        self.chat_open = False

    def user_says(self, text, source="text"):
        text = (text or "").strip()
        if not text or self.busy:
            return
        self.last_user_text = text[:200]
        self.add_transcript("user", text)
        self._show_bubble(text, hold=False)
        self.ask_pet(text, source)

    def add_transcript(self, who, text):
        self.transcript.append({"who": who, "text": text})
        self.transcript = self.transcript[-60:]
        if self.chat_open and getattr(self, "chat_dialog", None):
            self.chat_dialog.refresh()

    def _push_history(self, role, text):
        self.history.append({"role": role, "text": text})
        while len(self.history) > 12 or sum(len(h["text"]) for h in self.history) > 5000:
            if not self.history:
                break
            self.history.pop(0)

    def ask_pet(self, text, source="text"):
        if self.busy:
            return
        log("ask_pet", text)
        self.busy = True
        self.set_state("thinking"); self.set_mood("thinking")
        self._show_bubble("让我想想……", hold=False)
        self.stop_audio()

        local = self.persona.local_answer(text)
        prev_history = list(self.history)
        log("ask_pet local:", (local or {}).get("text", "")[:30], "hasKey:", bool(self.cfg.get("apiKey")))

        def deliver(res):
            # 用 QTimer 保证在 GUI 线程执行（避免跨线程 singleShot 丢失）
            QTimer.singleShot(0, self, lambda: self._finish_ask(text, res))

        def worker():
            res = None
            try:
                if local and local.get("text"):
                    res = {"ok": True, "text": local["text"], "emotion": local.get("emotion", "normal"), "local": True}
                elif not self.cfg.get("apiKey"):
                    res = {"ok": False, "needsKey": True, "error": "还没有配置 DeepSeek API Key。点右上角齿轮填上，我就能认真答你了。"}
                else:
                    r = post_deepseek(self.cfg, text, prev_history)
                    if r.get("ok"):
                        txt, emo = self.persona.parse_reply(r["text"])
                        res = {"ok": True, "text": txt, "emotion": emo}
                    else:
                        res = {"ok": False, "error": r.get("error", "请求失败")}
            except Exception as e:
                res = {"ok": False, "error": "处理失败：" + str(e)}
            log("worker done, delivering", str(res)[:60])
            deliver(res)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_ask(self, text, res):
        if not self.busy:
            log("finish_ask but not busy (stale?)", text)
        self.busy = False
        if not res:
            self.set_state("idle"); self.set_mood("normal")
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 1.0
            return
        if not res.get("ok"):
            msg = res.get("error") or "心月狐走神了，再问一次吧。"
            self.set_state("idle"); self.set_mood("sad")
            self._show_bubble(msg)
            self.add_transcript("sys", msg)
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 1.5
            return
        reply = res["text"]
        emo = res.get("emotion", "normal")
        self.last_reply = reply; self.last_emotion = emo
        self._push_history("user", text); self._push_history("assistant", reply)
        self.add_transcript("bot", reply)
        self.set_state("idle"); self.set_mood(emo)
        self._show_bubble(reply, hold=False)
        self.save_history()
        if self.cfg.get("ttsEngine") != "off":
            self.speak_reply(reply, emo)
        elif self.voice_session:
            # 安静模式下不播报，等用户说话后继续聆听
            self.voice_busy_until = 0.0
            self.voice_next_listen_at = time.time() + 0.8

    def save_history(self):
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump({"history": self.history[-20:], "transcript": self.transcript[-40:]}, f, ensure_ascii=False)
        except Exception:
            pass

    # ---------- 语音回复 ----------
    def stop_audio(self):
        try:
            self.player.stop()
        except Exception:
            pass
        if self.state == "speaking":
            self.set_state("thinking" if self.busy else "idle")

    def speak_reply(self, text, emotion):
        if self.cfg.get("ttsEngine") == "off":
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 0.8
            return
        clean = re.sub(r"https?://\S+", "", text or "")[:420]
        if not clean.strip():
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 0.5
            return
        if self.voice_session:
            # 播报+朗读期间不立刻开麦，避免录到自己的声音
            self.voice_busy_until = time.time() + 120
        if not self.voice.tts_alive():
            self.voice.start_tts()
            QTimer.singleShot(1500, lambda: self._speak_audio(clean, emotion))
            return
        self._speak_audio(clean, emotion)

    def _speak_audio(self, clean, emotion):
        def worker():
            try:
                data = self.voice.tts(clean, emotion or "normal")
            except Exception as e:
                log("tts work err", e); data = None
            QTimer.singleShot(0, self, lambda: self._play_bytes(data))
        threading.Thread(target=worker, daemon=True).start()

    def _play_bytes(self, data):
        if not data:
            if self.voice_session:
                # 播报失败也别卡住，继续下一轮聆听
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 0.8
            return
        try:
            with open(self.tmp_audio, "wb") as f:
                f.write(data)
            self.music_out.setVolume(float(self.cfg.get("ttsVolume", 0.9)))
            self.player.setSource(QUrl.fromLocalFile(self.tmp_audio))
            self.player.play()
            log("playing tts", len(data), "bytes")
        except Exception as e:
            log("play failed", e)
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 0.8

    def _on_play_state(self, st):
        if st == QtMultimedia.QMediaPlayer.PlayingState:
            self.set_state("speaking")
            if self.voice_session:
                self.voice_busy_until = time.time() + 120
        elif st in (QtMultimedia.QMediaPlayer.StoppedState, QtMultimedia.QMediaPlayer.PausedState):
            if self.state == "speaking":
                self.set_state("thinking" if self.busy else "idle")
            if self.voice_session and not self.busy and not self.recording:
                # 播报结束 → 稍等片刻重新开始聆听
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 0.9
        self.update()

    def _on_play_error(self, e, msg):
        log("player error", e, msg)
        if self.state == "speaking":
            self.set_state("idle")
        if self.voice_session and not self.busy and not self.recording:
            self.voice_busy_until = 0.0
            self.voice_next_listen_at = time.time() + 0.9

    # ---------- 语音输入（录音 → STT → 对话） ----------
    def toggle_mic(self):
        """点击麦克风：进入/退出【持续语音模式】。
        持续模式：自动循环 聆听 → 转写 → 回答 → 播报 → 再聆听，
        直到用户再次点击麦克风 / 右键或托盘里关闭，或手动点「停止」。
        """
        if self.voice_session:
            self.stop_voice_session()
        else:
            self.start_voice_session()

    # ---- 持续语音模式 ----
    def start_voice_session(self):
        if self.voice_session:
            return
        if not self.voice.stt_alive():
            self.voice.start_stt()
        self.voice_session = True
        self.voice_next_listen_at = 0.0
        self.voice_busy_until = 0.0
        log("voice session started")
        self._show_bubble("嗯，我在听。说完直接说就行；再按一次麦克风或右键「退出语音会话」就停。")
        self.voice_session_timer.start()
        if self.tray and hasattr(self, "a_voice"):
            self.a_voice.setChecked(True)
        dlg = getattr(self, "settings_dialog", None)
        if dlg is not None:
            try:
                dlg.sync_voice_session_ui()
            except Exception:
                pass
        # 若正在播报，先停下再开始听
        self.stop_audio()
        self._voice_session_tick()

    def stop_voice_session(self, bubble="好，那我先不听了。"):
        was = self.voice_session
        self.voice_session = False
        try:
            self.voice_session_timer.stop()
        except Exception:
            pass
        if self.recording:
            self._stop_recording(False)
        log("voice session stopped")
        if self.tray and hasattr(self, "a_voice"):
            self.a_voice.setChecked(False)
        self.set_state("idle")
        if was and bubble:
            self._show_bubble(bubble)
        # 设置面板里的按钮/提示文字同步
        dlg = getattr(self, "settings_dialog", None)
        if dlg is not None:
            try:
                dlg.sync_voice_session_ui()
            except Exception:
                pass

    def _voice_session_tick(self):
        """持续模式心跳：按状态机推进聆听/等待。"""
        if not self.voice_session:
            self.voice_session_timer.stop()
            return
        now = time.time()
        if self.recording:
            return
        if self.busy:
            return
        if now < self.voice_busy_until:
            return
        if now < self.voice_next_listen_at:
            return
        # 若语音服务还在启动，先等 STT 就绪（最多等 45 秒）
        if not self.voice.stt_alive():
            self.voice_next_listen_at = now + 1.0
            return
        self._start_recording()

    def _start_recording(self):
        if self.recording:
            return
        self.stop_audio()
        self.set_state("listening")
        dev = QtMultimedia.QMediaDevices.defaultAudioInput()
        if dev.isNull():
            self._show_bubble("没有检测到麦克风设备呢。")
            self.set_state("idle")
            if self.voice_session:
                self.voice_session_timer.stop()
                self.voice_session = False
            return
        fmt = QtMultimedia.QAudioFormat()
        fmt.setSampleRate(16000); fmt.setChannelCount(1); fmt.setSampleFormat(QtMultimedia.QAudioFormat.Int16)
        if not dev.isFormatSupported(fmt):
            fmt = dev.preferredFormat()
        self.rec_rate = fmt.sampleRate()
        self.rec_source = QtMultimedia.QAudioSource(dev, fmt, self)
        self.rec_buffer = QtCore.QBuffer(self)
        self.rec_buffer.open(QIODevice.WriteOnly)
        self.rec_source.start(self.rec_buffer)
        self.recording = True
        self.rec_silence = 0.0
        self.rec_started = time.time()
        self.rec_timer.start()
        log("recording started", dev.description(), fmt.sampleRate(), fmt.channelCount())

    def _rec_tick(self):
        if not self.recording:
            return
        el = time.time() - self.rec_started
        size = self.rec_buffer.size()
        # 最近 0.3s 电平判断静音
        if size > 6400:
            data = bytes(self.rec_buffer.data())
            recent = data[-9600:]
            try:
                import array
                arr = array.array("h"); arr.frombytes(recent[:len(recent) // 2 * 2])
                rms = math.sqrt(sum(v * v for v in arr) / max(1, len(arr)))
                self.mic_level = rms
            except Exception:
                rms = 0
            if el > 0.9 and rms < 60:
                self.rec_silence += 0.12
            else:
                self.rec_silence = 0.0
            if self.rec_silence > 1.4:
                self._stop_recording(True)
                return
        # 单次最长 15 秒（持续模式下也不无限录）
        if el > 15.0:
            self._stop_recording(True)

    def _stop_recording(self, send=True):
        if not self.recording:
            return
        self.recording = False
        self.rec_timer.stop()
        try:
            self.rec_source.stop()
        except Exception:
            pass
        raw = bytes(self.rec_buffer.data()) if self.rec_buffer else b""
        try:
            self.rec_buffer.close()
        except Exception:
            pass
        self.set_state("idle")
        if not send or len(raw) < 1600:
            # 静音/太短：持续模式下不提示失败、继续下一轮聆听
            if self.voice_session:
                self.voice_next_listen_at = time.time() + 1.0
                return
            self._show_bubble("没有录到声音呢，再靠近些麦克风试试。")
            return
        if self.voice_session:
            self.voice_busy_until = time.time() + 120
        wav = self._make_wav(raw)
        self.set_state("thinking")
        self._show_bubble("正在转写……", hold=False)
        self._transcribe_wav(wav, attempt=0)

    def _transcribe_wav(self, wav, attempt):
        if not self.voice.stt_alive():
            if attempt < 30:
                # 等模型加载（最多约 45 秒）
                QTimer.singleShot(1500, self, lambda: self._transcribe_wav(wav, attempt + 1))
                return
            self._finish_recording({"ok": False, "error": "听写引擎尚未就绪，请稍候再试"})
            return

        def worker():
            try:
                res = self.voice.stt(wav)
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            QTimer.singleShot(0, self, lambda: self._finish_recording(res))
        threading.Thread(target=worker, daemon=True).start()

    def _make_wav(self, raw):
        b = io.BytesIO()
        w = wave.open(b, "wb")
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(self.rec_rate or 16000)
        w.writeframes(raw)
        w.close()
        return b.getvalue()

    def _finish_recording(self, res):
        self.set_state("idle")
        if not res or not res.get("ok"):
            msg = "没听清：" + ((res or {}).get("error") or "转写失败")
            self.set_mood("sad"); self._show_bubble(msg); self.add_transcript("sys", msg)
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 1.5
            return
        text = (res.get("text") or "").strip()
        # 持续模式下空转写（静音/噪声）不打扰，1 秒后继续听
        if not text and self.voice_session:
            self.voice_busy_until = 0.0
            self.voice_next_listen_at = time.time() + 1.0
            return
        if not text:
            self._show_bubble("我没听清……再说一次？")
            if self.voice_session:
                self.voice_busy_until = 0.0
                self.voice_next_listen_at = time.time() + 1.0
            return
        if self.chat_open and getattr(self, "chat_dialog", None):
            self.chat_dialog.input.setText(text)
        self.user_says(text, source="voice")

    # ---------- 设置 ----------
    def open_settings(self):
        if getattr(self, "settings_dialog", None) is not None:
            try:
                self.settings_dialog.raise_(); self.settings_dialog.activateWindow(); return
            except Exception:
                pass
        self.settings_dialog = SettingsDialog(self)
        try:
            self.settings_dialog.sync_voice_session_ui()
        except Exception:
            pass
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def apply_settings(self, patch):
        for k, v in patch.items():
            if v is not None:
                self.cfg[k] = v
        self.cfg["_persona_prompt"] = self.persona.prompt
        save_config({k: v for k, v in self.cfg.items() if not k.startswith("_")})
        self.art.filter = self.cfg.get("filter") or "moon"
        self.music_out.setVolume(float(self.cfg.get("ttsVolume", 0.9)))
        if self.tray and hasattr(self, "a_face"):
            self.a_face.setChecked(bool(self.cfg.get("faceEnabled")))

    def test_voice(self):
        if not self.voice.tts_alive():
            self.voice.start_tts()
        self.speak_reply("愿今夜月色如常，你也安好。", "normal")

    def face_now_test(self):
        """设置里的“看看我现在什么表情”：识别一次并立即说一句。"""
        if self.face is None:
            self.face = FaceCapture(on_emotion=self._on_face_emotion)
        if not self.face.running:
            if not self.face.start():
                self._show_bubble("摄像头启动失败：" + (self.face.error or "未知原因"))
                return
        self._show_bubble("让我看看你的脸……", hold=False)
        QTimer.singleShot(2500, self, lambda: self.auto_speak(self.face_label or "neutral"))

    # ---------- 绘制 ----------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        W, H = self.width(), self.height()
        # 状态胶囊
        self._paint_status(p, W, H)
        # 气泡
        if self.recent_bubble_text:
            self._paint_bubble(p, W, H, self.recent_bubble_text)
        # 工具栏（悬停，或持续语音模式下常显）
        if self.hovered or self.recording or self.voice_session:
            self._paint_toolbar(p, W, H)
        # 录音指示
        if self.recording:
            self._paint_mic(p, W, H)
        p.end()

    def _paint_status(self, p, W, H):
        labels = {"idle": "心月狐", "thinking": "思索中…", "speaking": "说话中…", "listening": "聆听中…", "dragging": "嗯？"}
        mood_l = {"happy": "心月狐 · 愉悦", "playful": "心月狐 · 狡黠", "shy": "心月狐 · 赧然", "sad": "心月狐 · 低落", "sleepy": "心月狐 · 倦意", "angry": "心月狐 · 不悦", "cold": "心月狐 · 清冷", "thinking": "心月狐 · 沉思"}
        text = labels.get(self.state, "心月狐")
        if self.state == "idle" and self.voice_session:
            text = "心月狐 · 语音会话中"
        elif self.state == "idle" and self.mood in mood_l:
            text = mood_l[self.mood]
        if self.state == "idle" and self.cfg.get("faceEnabled") and not self.voice_session:
            lab = self.face_label
            if lab and lab in FaceCapture.CN:
                text = "心月狐 · 看见你「%s」" % FaceCapture.CN[lab]
        if self.state == "idle" and self.cfg.get("awareEnabled"):
            st = self.aware_state or {}
            batch = ("情境感知中" if st.get("enabled") else "情境感知待机")
            if st.get("scene"):
                text = "心月狐 · %s · %s" % (batch, st["scene"][:14])
            else:
                text = "心月狐 · %s" % batch
        f = QFont("Microsoft YaHei UI", 8); p.setFont(f)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(text)
        rect = QRect(int(W / 2 - tw / 2 - 22), H - 34, tw + 40, 24)
        p.setPen(QPen(QColor(226, 183, 106, 90), 1)); p.setBrush(QColor(14, 10, 16, 190))
        p.drawRoundedRect(rect, 12, 12)
        dot = {"listening": QColor(255, 90, 106), "thinking": QColor(141, 107, 216), "speaking": QColor(244, 220, 166)}.get(self.state, QColor(226, 183, 106))
        p.setPen(Qt.NoPen); p.setBrush(dot)
        p.drawEllipse(QPoint(rect.left() + 12, rect.center().y()), 3, 3)
        p.setPen(QColor(244, 220, 166))
        p.drawText(rect.adjusted(22, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, text)

    def _paint_bubble(self, p, W, H, text):
        f = QFont("Microsoft YaHei UI", 10); p.setFont(f)
        fm = QFontMetrics(f)
        maxw = min(360, W - 44)
        # 中文按字符换行
        lines = []
        cur = ""
        for ch in text.replace("\r", ""):
            if ch == "\n":
                lines.append(cur); cur = ""; continue
            if fm.horizontalAdvance(cur + ch) > maxw - 36:
                lines.append(cur); cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        lines = lines[:7]
        lh = fm.lineSpacing() + 2
        bh = 16 + lh * len(lines) + 8
        bx = (W - (maxw + 20)) / 2.0
        by = 14
        rect = QRect(int(bx), by, int(maxw + 20), bh)
        p.setPen(QPen(QColor(226, 183, 106, 150), 1.2)); p.setBrush(QColor(16, 11, 18, 225))
        p.drawRoundedRect(rect, 16, 16)
        # 下方箭头
        arr = QPainterPath()
        ax = W / 2.0; ay = by + bh
        arr.moveTo(ax - 7, ay - 1); arr.lineTo(ax, ay + 7); arr.lineTo(ax + 7, ay - 1); arr.closeSubpath()
        p.setBrush(QColor(16, 11, 18, 225)); p.setPen(QPen(QColor(226, 183, 106, 150), 1.0))
        p.drawPath(arr)
        # 顶部星
        p.setPen(Qt.NoPen); p.setBrush(QColor(226, 183, 106))
        p.drawPath(star_path(ax, by - 5, 6, 1.6, 4, 0))
        p.setPen(QColor(243, 237, 226))
        y = rect.top() + 10
        for ln in lines:
            p.drawText(QRect(rect.left() + 16, y, rect.width() - 32, lh), Qt.AlignLeft | Qt.AlignVCenter, ln)
            y += lh
        self._bubble_rect = rect

    def _paint_toolbar(self, p, W, H):
        btns = self._toolbar_buttons(W, H)
        self._btn_rects = btns
        for (key, label, x, y, w, h) in btns:
            active = key == "mic" and self.voice_session
            if active:
                p.setPen(QPen(QColor(255, 120, 130, 220), 2.2)); p.setBrush(QColor(120, 22, 32, 235))
            else:
                p.setPen(QPen(QColor(226, 183, 106, 120), 1.2)); p.setBrush(QColor(18, 12, 20, 215))
            p.drawEllipse(QPoint(int(x + w / 2), int(y + h / 2)), int(w / 2), int(h / 2))
            p.setPen(QColor(255, 235, 220) if active else QColor(244, 220, 166))
            f = QFont("Segoe UI Emoji", 11); p.setFont(f)
            p.drawText(QRect(int(x), int(y), int(w), int(h)), Qt.AlignCenter, label)
        # 语音会话：在麦克风旁显示「说完了，再点停」状态点
        if self.voice_session:
            f = QFont("Microsoft YaHei UI", 8); p.setFont(f)
            hint = "语音中"
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(hint) + 16
            rx = W - 44 - tw - 8
            ry = H / 2 - 110 + 8
            p.setPen(QPen(QColor(255, 120, 130, 150), 1)); p.setBrush(QColor(40, 8, 14, 220))
            p.drawRoundedRect(QRect(rx, ry, tw, 18), 9, 9)
            p.setPen(QColor(255, 220, 220))
            p.drawText(QRect(rx, ry, tw, 18), Qt.AlignCenter, hint)

    def _toolbar_buttons(self, W, H):
        labels = [("mic", "🎙"), ("chat", "💬"), ("voice", "🔊" if self.cfg.get("ttsEngine") != "off" else "🔇"),
                  ("face", "😊" if self.cfg.get("faceEnabled") else "🙈"),
                  ("aware", "👁" if self.cfg.get("awareEnabled") else "🙈"),
                  ("settings", "⚙"), ("hide", "▫")]
        x = W - 44; y = H / 2 - 128
        out = []
        for k, lb in labels:
            out.append((k, lb, x, y, 32, 32)); y += 36
        return out

    def _paint_mic(self, p, W, H):
        f = QFont("Microsoft YaHei UI", 9); p.setFont(f)
        txt = "正在聆听… 说完会自动回应" if self.voice_session else "正在聆听… 再按一次结束"
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(txt) + 56
        rect = QRect(int(W / 2 - tw / 2), H - 74, tw, 28)
        p.setPen(QPen(QColor(255, 110, 120, 150), 1)); p.setBrush(QColor(40, 8, 14, 230))
        p.drawRoundedRect(rect, 14, 14)
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 68, 85))
        p.drawEllipse(QPoint(rect.left() + 14, rect.center().y()), 4, 4)
        p.setPen(QColor(255, 217, 217))
        p.drawText(rect.adjusted(26, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, txt)
        # 电平条
        for k in range(5):
            hh = 4 + 12 * (0.5 + 0.5 * math.sin(self.art.t * 9 + k * 1.2))
            x = rect.right() - 40 + k * 6
            p.setBrush(QColor(255, 150, 150)); p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRect(x, int(rect.center().y() - hh / 2), 4, int(hh)), 2, 2)

    def mousePressEvent_handle_toolbar(self, pos):
        pass

    # 重写 press 以优先响应工具栏
    def _hit_toolbar(self, pos):
        if not (self.hovered or self.recording or self.voice_session):
            return None
        for (key, label, x, y, w, h) in self._toolbar_buttons(self.width(), self.height()):
            if QRect(int(x), int(y), int(w), int(h)).contains(pos.toPoint()):
                return key
        return None


# 覆盖 mousePressEvent 以处理工具栏点击
def _pet_mouse_press(self, e):
    if e.button() == Qt.LeftButton:
        key = self._hit_toolbar(e.position())
        if key:
            if key == "mic": self.toggle_mic()
            elif key == "chat": self.open_chat()
            elif key == "voice": self._toggle_voice()
            elif key == "face": self.set_face_enabled(not self.cfg.get("faceEnabled"))
            elif key == "aware": self.set_aware_enabled(not self.cfg.get("awareEnabled"))
            elif key == "settings": self.open_settings()
            elif key == "hide": self._hide_to_tray()
            e.accept(); return
    PetWindow._orig_mouse_press(self, e)


PetWindow._orig_mouse_press = PetWindow.mousePressEvent
PetWindow.mousePressEvent = _pet_mouse_press


# ---------- 对话面板 ----------
class ChatDialog(QtWidgets.QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.setWindowTitle("与心月狐说话")
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.resize(430, 460)
        self.setStyleSheet("""
            QDialog { background: #16101a; }
            QLabel#head { color: #f4dca6; font-size: 14px; padding: 8px 10px; background: #3a1420; border-bottom: 1px solid #6b4a2a; }
            QTextBrowser { background: #120c14; color: #f0e7d8; border: 1px solid #4a3520; border-radius: 8px; padding: 6px; font-size: 13px; }
            QLineEdit { background: #1d1420; color: #f3ede2; border: 1px solid #6b4a2a; border-radius: 10px; padding: 8px 10px; font-size: 13px; }
            QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #b3212b, stop:1 #6d0f18); color: #fff; border: 1px solid #b89152; border-radius: 10px; padding: 8px 14px; font-size: 13px; }
            QPushButton:hover { background: #c62a36; }
            QPushButton#mini { padding: 5px 10px; font-size: 12px; background: #2a1d26; }
        """)
        lay = QtWidgets.QVBoxLayout(self); lay.setContentsMargins(10, 10, 10, 10); lay.setSpacing(8)
        head = QtWidgets.QHBoxLayout()
        hl = QtWidgets.QLabel("☾ 与 心月狐 说话"); hl.setObjectName("head"); hl.setTextInteractionFlags(Qt.NoTextInteraction)
        head.addWidget(hl, 1)
        self.mic_btn = QtWidgets.QPushButton("🎙 语音"); self.mic_btn.setObjectName("mini"); self.mic_btn.clicked.connect(pet.toggle_mic)
        head.addWidget(self.mic_btn)
        lay.addLayout(head)
        self.log = QtWidgets.QTextBrowser(); self.log.setOpenExternalLinks(False)
        lay.addWidget(self.log, 1)
        row = QtWidgets.QHBoxLayout()
        self.input = QtWidgets.QLineEdit(); self.input.setPlaceholderText("说点什么吧，回车发送…")
        self.input.returnPressed.connect(self.send)
        self.send_btn = QtWidgets.QPushButton("发送"); self.send_btn.clicked.connect(self.send)
        row.addWidget(self.input, 1); row.addWidget(self.send_btn)
        lay.addLayout(row)
        hint = QtWidgets.QLabel("Enter 发送 · Esc 关闭"); hint.setStyleSheet("color:#9a8f82; font-size:11px;")
        lay.addWidget(hint)
        self.refresh()
        self.input.setFocus()

    def send(self):
        t = self.input.text().strip()
        if not t or self.pet.busy:
            return
        self.input.clear()
        self.pet.user_says(t, "text")
        self.refresh()

    def refresh(self):
        items = self.pet.transcript[-40:]
        if not items:
            html = '<div style="color:#9a8f82; font-size:12px; padding:8px;">心月狐正等着你开口呢。问问她今晚的月色，或者随便聊些什么。</div>'
        else:
            parts = []
            for it in items:
                txt = QtGui.QFont and html_escape(it["text"]) or ""
                if it["who"] == "user":
                    parts.append('<div style="margin:6px 0; text-align:right;"><span style="background:#8f1c26; color:#fff; padding:5px 9px; border-radius:8px; display:inline-block;">%s</span></div>' % txt)
                elif it["who"] == "bot":
                    parts.append('<div style="margin:6px 0;"><span style="color:#e2b76a; font-size:11px;">心月狐</span><br><span style="background:#3a2a1e; color:#f3e7d2; padding:5px 9px; border-radius:8px; display:inline-block;">%s</span></div>' % txt)
                else:
                    parts.append('<div style="margin:6px 0; color:#9a8f82; font-size:11px; text-align:center;">%s</div>' % txt)
            html = "".join(parts)
        self.log.setHtml("<html><body style='background:#120c14;'>%s</body></html>" % html)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        self.send_btn.setEnabled(not self.pet.busy)
        self.send_btn.setText("…" if self.pet.busy else "发送")

    def closeEvent(self, e):
        self.pet.on_chat_closed()
        e.accept()


def html_escape(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")


# ---------- 设置面板 ----------
class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.setWindowTitle("心月狐 · 设置")
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.resize(460, 760)
        self.setStyleSheet("""
            QDialog { background: #16101a; }
            QLabel { color: #d9d2c6; font-size: 12px; }
            QLabel#title { color: #f4dca6; font-size: 14px; padding: 6px 4px; }
            QGroupBox { border: 1px solid #3d2f1f; border-radius: 8px; margin-top: 10px; color: #e2b76a; font-size: 12px; padding-top: 6px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QLineEdit, QComboBox { background: #1d1420; color: #f0e9dc; border: 1px solid #5c4526; border-radius: 7px; padding: 5px 8px; font-size: 12px; }
            QComboBox QAbstractItemView { background: #1d1420; color: #f0e9dc; selection-background-color: #8f1c26; outline: 0; }
            QSlider::groove:horizontal { height: 4px; background: #4a3a2a; border-radius: 2px; }
            QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: #e2b76a; }
            QSlider::sub-page:horizontal { background: #b3212b; border-radius: 2px; }
            QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #b3212b, stop:1 #6d0f18); color: #fff; border: 1px solid #b89152; border-radius: 9px; padding: 6px 14px; font-size: 12px; }
            QPushButton#ghost { background: #2a1d26; color: #f4dca6; }
            QCheckBox { color: #d9d2c6; font-size: 12px; }
        """)
        lay = QtWidgets.QVBoxLayout(self); lay.setContentsMargins(12, 12, 12, 12); lay.setSpacing(8)
        title = QtWidgets.QLabel("☾ 心月狐 · 设置"); title.setObjectName("title"); lay.addWidget(title)
        # 快捷问答
        quick_row = QtWidgets.QHBoxLayout()
        for qtxt in ("你是谁？", "今天几号？", "你会什么？", "夸夸我"):
            b = QtWidgets.QPushButton(qtxt); b.setObjectName("ghost")
            b.clicked.connect(lambda checked=False, t=qtxt: (pet._show_pet(), pet.user_says(t, "quick")))
            quick_row.addWidget(b)
        lay.addLayout(quick_row)

        g1 = QtWidgets.QGroupBox("语音发声"); l1 = QtWidgets.QGridLayout(g1)
        self.tts = QtWidgets.QComboBox(); self.tts.addItems(["auto", "off"]); self.tts.setItemText(0, "自动（神经语音，失败降级）"); self.tts.setItemText(1, "关闭语音（安静模式）")
        self.tts.setCurrentText("off" if pet.cfg.get("ttsEngine") == "off" else "auto")
        l1.addWidget(QtWidgets.QLabel("语音回复"), 0, 0); l1.addWidget(self.tts, 0, 1)
        self.rate = QtWidgets.QSlider(Qt.Horizontal); self.rate.setRange(60, 160); self.rate.setValue(int(float(pet.cfg.get("ttsRate", 1)) * 100))
        l1.addWidget(QtWidgets.QLabel("语速"), 1, 0); l1.addWidget(self.rate, 1, 1)
        self.volume = QtWidgets.QSlider(Qt.Horizontal); self.volume.setRange(0, 100); self.volume.setValue(int(float(pet.cfg.get("ttsVolume", 0.9)) * 100))
        l1.addWidget(QtWidgets.QLabel("音量"), 2, 0); l1.addWidget(self.volume, 2, 1)
        self.lbl_rate = QtWidgets.QLabel("%d%%" % self.rate.value())
        self.rate.valueChanged.connect(lambda v: self.lbl_rate.setText("%d%%" % v))
        l1.addWidget(self.lbl_rate, 1, 2)
        self.lbl_volume = QtWidgets.QLabel("%d%%" % self.volume.value())
        self.volume.valueChanged.connect(lambda v: self.lbl_volume.setText("%d%%" % v))
        l1.addWidget(self.lbl_volume, 2, 2)
        self.test_btn = QtWidgets.QPushButton("▶ 试听一句"); self.test_btn.setObjectName("ghost"); self.test_btn.clicked.connect(pet.test_voice)
        l1.addWidget(self.test_btn, 3, 0, 1, 2)
        # 持续语音会话开关
        self.voice_session_btn = QtWidgets.QPushButton("🎙 开始语音会话（持续聆听）")
        self.voice_session_btn.setObjectName("ghost")
        self.voice_session_btn.clicked.connect(self._toggle_voice_session_btn)
        l1.addWidget(self.voice_session_btn, 4, 0, 1, 3)
        self.voice_session_hint = QtWidgets.QLabel("开启后自动循环：聆听 → 回答 → 播报 → 再聆听；再点一次结束。")
        self.voice_session_hint.setStyleSheet("color:#918779; font-size:11px;")
        self.voice_session_hint.setWordWrap(True)
        l1.addWidget(self.voice_session_hint, 5, 0, 1, 3)
        lay.addWidget(g1)

        g2 = QtWidgets.QGroupBox("DeepSeek API"); l2 = QtWidgets.QGridLayout(g2)
        self.key = QtWidgets.QLineEdit(); self.key.setEchoMode(QtWidgets.QLineEdit.Password)
        if pet.cfg.get("apiKey"):
            self.key.setPlaceholderText("已保存（尾号 %s），留空不修改" % pet.cfg["apiKey"][-4:])
        else:
            self.key.setPlaceholderText("sk-…")
        l2.addWidget(QtWidgets.QLabel("API Key"), 0, 0); l2.addWidget(self.key, 0, 1)
        self.state_lbl = QtWidgets.QLabel("已配置 ✓" if pet.cfg.get("apiKey") else "未配置")
        self.state_lbl.setStyleSheet("color:#f4dca6; font-size:11px;"); l2.addWidget(self.state_lbl, 1, 1)
        self.model = QtWidgets.QComboBox(); self.model.addItems(["deepseek-chat", "deepseek-reasoner"])
        self.model.setCurrentText(pet.cfg.get("model", "deepseek-chat"))
        l2.addWidget(QtWidgets.QLabel("模型"), 2, 0); l2.addWidget(self.model, 2, 1)
        self.base = QtWidgets.QLineEdit(pet.cfg.get("baseUrl", "https://api.deepseek.com"))
        l2.addWidget(QtWidgets.QLabel("接口地址"), 3, 0); l2.addWidget(self.base, 3, 1)
        lay.addWidget(g2)

        g3 = QtWidgets.QGroupBox("外观"); l3 = QtWidgets.QGridLayout(g3)
        self.filter = QtWidgets.QComboBox(); self.filter.addItems(["原画", "月华", "绯月", "雾蓝", "鎏金", "夜色"]); self.filter.setCurrentIndex(["none", "moon", "crimson", "mist", "gold", "night"].index(pet.cfg.get("filter", "moon")) if pet.cfg.get("filter", "moon") in ["none", "moon", "crimson", "mist", "gold", "night"] else 1)
        l3.addWidget(QtWidgets.QLabel("滤镜"), 0, 0); l3.addWidget(self.filter, 0, 1)
        self.top = QtWidgets.QCheckBox("置顶显示"); self.top.setChecked(bool(pet.cfg.get("alwaysOnTop", True)))
        l3.addWidget(self.top, 1, 0)
        lay.addWidget(g3)

        g4 = QtWidgets.QGroupBox("面部捕捉（看表情主动说话）"); l4 = QtWidgets.QGridLayout(g4)
        self.face_on = QtWidgets.QCheckBox("开启面部捕捉（使用摄像头）"); self.face_on.setChecked(bool(pet.cfg.get("faceEnabled")))
        l4.addWidget(self.face_on, 0, 0, 1, 2)
        self.face_speak = QtWidgets.QCheckBox("识别到表情时主动说话"); self.face_speak.setChecked(bool(pet.cfg.get("faceAutoSpeak", True)))
        l4.addWidget(self.face_speak, 1, 0, 1, 2)
        self.face_interval = QtWidgets.QSlider(Qt.Horizontal); self.face_interval.setRange(10, 120); self.face_interval.setValue(int(pet.cfg.get("faceInterval", 25)))
        l4.addWidget(QtWidgets.QLabel("发言冷却"), 2, 0); l4.addWidget(self.face_interval, 2, 1)
        self.lbl_face_interval = QtWidgets.QLabel("%d 秒" % self.face_interval.value())
        self.face_interval.valueChanged.connect(lambda v: self.lbl_face_interval.setText("%d 秒" % v))
        l4.addWidget(self.lbl_face_interval, 2, 2)
        self.face_test = QtWidgets.QPushButton("👁 看看我现在什么表情"); self.face_test.setObjectName("ghost")
        self.face_test.clicked.connect(pet.face_now_test)
        l4.addWidget(self.face_test, 3, 0, 1, 2)
        lay.addWidget(g4)

        g5 = QtWidgets.QGroupBox("情境感知（看屏幕/状态，主动给建议）"); l5 = QtWidgets.QGridLayout(g5)
        self.aware_on = QtWidgets.QCheckBox("开启情境感知"); self.aware_on.setChecked(bool(pet.cfg.get("awareEnabled")))
        l5.addWidget(self.aware_on, 0, 0, 1, 2)
        self.aware_screen = QtWidgets.QCheckBox("实时截屏（画面流，用于看懂当前屏幕）"); self.aware_screen.setChecked(bool(pet.cfg.get("awareScreen", True)))
        l5.addWidget(self.aware_screen, 1, 0, 1, 2)
        self.aware_change = QtWidgets.QCheckBox("画面变化大时立即触发建议"); self.aware_change.setChecked(bool(pet.cfg.get("awareChangeTrigger", True)))
        l5.addWidget(self.aware_change, 2, 0, 1, 2)
        self.aware_interval = QtWidgets.QSlider(Qt.Horizontal); self.aware_interval.setRange(20, 300); self.aware_interval.setValue(int(pet.cfg.get("awareInterval", 60)))
        l5.addWidget(QtWidgets.QLabel("评估间隔"), 3, 0); l5.addWidget(self.aware_interval, 3, 1)
        self.lbl_aware_interval = QtWidgets.QLabel("%d 秒" % self.aware_interval.value())
        self.aware_interval.valueChanged.connect(lambda v: self.lbl_aware_interval.setText("%d 秒" % v))
        l5.addWidget(self.lbl_aware_interval, 3, 2)
        self.aware_hint = QtWidgets.QLabel("开启后会持续读取屏幕画面、前台程序、键鼠活跃度、表情和声音状态；画面会以实时视频流的方式采集并发送给 DeepSeek 生成建议。可随时在此关闭。")
        self.aware_hint.setStyleSheet("color:#918779; font-size:11px;"); self.aware_hint.setWordWrap(True)
        l5.addWidget(self.aware_hint, 4, 0, 1, 3)
        self.aware_test = QtWidgets.QPushButton("📷 现在就看一眼（测试）"); self.aware_test.setObjectName("ghost")
        self.aware_test.clicked.connect(pet.aware_now_test)
        l5.addWidget(self.aware_test, 5, 0, 1, 2)
        lay.addWidget(g5)

        btns = QtWidgets.QHBoxLayout()
        save = QtWidgets.QPushButton("保存"); save.clicked.connect(self.save)
        close = QtWidgets.QPushButton("关闭"); close.setObjectName("ghost"); close.clicked.connect(self.close)
        btns.addStretch(1); btns.addWidget(close); btns.addWidget(save)
        lay.addLayout(btns)

    def save(self):
        patch = {
            "ttsEngine": self.tts.currentText(),
            "ttsRate": self.rate.value() / 100.0,
            "ttsVolume": self.volume.value() / 100.0,
            "model": self.model.currentText(),
            "baseUrl": self.base.text().strip() or "https://api.deepseek.com",
            "filter": ["none", "moon", "crimson", "mist", "gold", "night"][max(0, self.filter.currentIndex())],
            "alwaysOnTop": self.top.isChecked(),
            "faceEnabled": self.face_on.isChecked(),
            "faceAutoSpeak": self.face_speak.isChecked(),
            "faceInterval": self.face_interval.value(),
            "awareEnabled": self.aware_on.isChecked(),
            "awareScreen": self.aware_screen.isChecked(),
            "awareChangeTrigger": self.aware_change.isChecked(),
            "awareInterval": self.aware_interval.value(),
        }
        key = self.key.text().strip()
        if key:
            patch["apiKey"] = key
        self.pet.apply_settings(patch)
        self.pet.set_face_enabled(patch["faceEnabled"])
        self.pet.set_aware_enabled(patch["awareEnabled"])
        self.sync_aware_ui()

    def _toggle_voice_session_btn(self):
        self.pet.toggle_voice_session()
        self.sync_voice_session_ui()

    def sync_aware_ui(self):
        try:
            self.aware_on.setChecked(bool(self.pet.cfg.get("awareEnabled")))
        except Exception:
            pass

    def sync_voice_session_ui(self):
        on = self.pet.voice_session
        try:
            self.voice_session_btn.setText("⏹ 结束语音会话" if on else "🎙 开始语音会话（持续聆听）")
            self.voice_session_hint.setText("语音会话进行中：正在聆听/回答…（再点一次结束）" if on
                                            else "开启后自动循环：聆听 → 回答 → 播报 → 再聆听；再点一次结束。")
        except Exception:
            pass
        self.state_lbl.setText("已配置 ✓" if self.pet.cfg.get("apiKey") else "未配置")
        self.key.clear()
        if self.pet.cfg.get("apiKey"):
            self.key.setPlaceholderText("已保存（尾号 %s），留空不修改" % self.pet.cfg["apiKey"][-4:])
        self.pet._show_bubble("设置已保存。")

    def closeEvent(self, e):
        self.pet.settings_dialog = None
        e.accept()


# ---------- 全局快捷键（Windows RegisterHotKey） ----------
class HotkeyFilter(QtCore.QObject):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet

    def nativeEventFilter(self, event_type, message):
        try:
            if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
                import ctypes
                from ctypes import wintypes
                msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
                if msg.message == 0x0312 and msg.wParam == 1:
                    QTimer.singleShot(0, pet_open_settings, self.pet)
                    return True, 0
        except Exception:
            pass
        return False, 0


def pet_open_settings(pet):
    pet._show_pet()
    pet.open_settings()


def register_hotkey(hotkey="Alt+Shift+X"):
    try:
        import ctypes
        mods = 0
        key = None
        for part in hotkey.split("+"):
            p = part.strip().lower()
            if p == "alt": mods |= 0x0001
            elif p == "ctrl" or p == "control": mods |= 0x0002
            elif p == "shift": mods |= 0x0004
            elif p == "win": mods |= 0x0008
            elif len(p) == 1: key = ord(p.upper())
        if key and ctypes.windll.user32.RegisterHotKey(None, 1, mods | 0x4000, key):
            log("hotkey registered", hotkey)
            return True
    except Exception as e:
        log("hotkey register failed", e)
    return False


# ---------- 主入口 ----------
def main():
    # 无控制台（pythonw / .pyw）时 stdout 可能为 None，先兜底
    try:
        if sys.stdout is None or sys.stderr is None:
            devnull = open(os.devnull, "w", encoding="utf-8", errors="ignore")
            if sys.stdout is None:
                sys.stdout = devnull
            if sys.stderr is None:
                sys.stderr = devnull
    except Exception:
        pass
    # 记录启动环境（便于排查退出原因）
    log("python:", sys.executable, "pid:", os.getpid(), "argv:", sys.argv[:3], "env_debug:", repr(os.environ.get("PY_QT_DEBUG") or ""))
    # 无控制台启动时不打印 Qt 调试信息，避免无 stdout 环境崩溃
    os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")
    # 高 DPI
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("心月狐桌宠")
    app.setQuitOnLastWindowClosed(False)
    # 全局快捷键：用 Windows 原生热键（通过 ctypes 独立注册，MSG 循环里由 Qt 事件循环分发）
    # 单实例（窗口未出现在任务栏，用命名互斥量即可；XINYUE_ALLOW_MULTI=1 可绕过，供调试/测试）
    try:
        import ctypes
        _HANDLE = ctypes.windll.kernel32.CreateMutexW(None, False, "XinyueHuPetQtMutex")
        if ctypes.windll.kernel32.GetLastError() == 183 and not os.environ.get("XINYUE_ALLOW_MULTI"):  # ERROR_ALREADY_EXISTS
            QtWidgets.QMessageBox.information(None, "心月狐", "心月狐已经在桌面上啦～在右下角托盘里找她吧。")
            log("second instance detected; exiting")
            return 0
    except Exception:
        pass
    # 图标
    app.setWindowIcon(QIcon(os.path.join(ASSETS, "icon.ico")))

    pet = PetWindow()
    register_hotkey(pet.cfg.get("hotkey", "Alt+Shift+X"))
    pet.show()
    pet.raise_()
    # 让无边框窗口不做关闭即隐藏（Qt.Tool 窗口失活后默认可能被关闭），由托盘接管显示/隐藏
    try:
        pet.setAttribute(Qt.WA_QuitOnClose, False)
    except Exception:
        pass
    # 保持窗口长期存活：周期性确保可见、确保语音服务活着（除非用户主动隐藏/退出）
    pet._want_visible = True

    def _keep_alive():
        try:
            if getattr(pet, "_quitting", False):
                return
            if not pet.isVisible() and getattr(pet, "_want_visible", True):
                pet.show()
            if not pet.voice.tts_alive():
                pet.voice.start_tts()
            if not pet.voice.stt_alive():
                pet.voice.start_stt()
        except Exception:
            pass
    ka = QTimer(app); ka.timeout.connect(_keep_alive); ka.start(4000)
    log("app started; visible:", pet.isVisible(), "geometry:", pet.geometry())
    # 挂机小动作：长时间无交互时低概率自娱自乐
    def _idle_tick():
        try:
            if pet.isVisible() and not pet.busy and pet.state in ("idle",) and not pet.recording and not pet.chat_open and not pet.settings_open:
                if random.random() < 0.06:
                    pet.set_mood(random.choice(["happy", "playful", "sleepy", "shy", "thinking"]))
                    if random.random() < 0.45:
                        pet._show_bubble(random.choice(["唔……月光正好。", "发什么呆呢？", "要不要说说话？", "夜风有点凉呢。"]))
        except Exception:
            pass
    idle_timer = QTimer(app)
    idle_timer.timeout.connect(_idle_tick)
    idle_timer.start(30000)
    # 开发调试：PY_QT_DEBUG=秒数 时自动退出（仅在显式设置且为正数时生效）
    try:
        _dbg = float(os.environ.get("PY_QT_DEBUG") or 0)
    except Exception:
        _dbg = 0
    if _dbg > 0:
        QTimer.singleShot(int(_dbg * 1000), pet._quit)
    # 应用退出由托盘/右键菜单的「退出」控制：忽略外部关闭请求，仅在 _quitting 标志置位时真正退出
    class _Guard(QtCore.QObject):
        def eventFilter(self, obj, ev):
            try:
                if obj is pet and ev.type() == QtCore.QEvent.Close and not getattr(pet, "_quitting", False):
                    ev.ignore()
                    return True
            except Exception:
                pass
            return False
    guard = _Guard(pet)
    pet.installEventFilter(guard)
    for _setter, _val in ((app.setQuitOnLastWindowClosed, False),):
        _setter(_val)
    code = 0
    for _round in range(400):
        code = app.exec()
        log("app event loop exited with code", code, "visible:", pet.isVisible(), "quitting:", getattr(pet, "_quitting", False))
        if getattr(pet, "_quitting", False):
            break
        try:
            pet.show()
        except Exception:
            break
        try:
            pet.voice.start_tts(); pet.voice.start_stt()
        except Exception:
            pass
    pet.voice.stop_all()
    return code


if __name__ == "__main__":
    # 记录真实启动参数，便于排查（不输出到控制台，避免 .pyw 无窗口环境下崩溃）
    sys.exit(main())
