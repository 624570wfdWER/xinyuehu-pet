# -*- coding: utf-8 -*-
"""情境感知（Context Awareness）
=================================
持续采集 → 判断 → 让心月狐主动说一句。

采集内容（全部可关闭，默认关闭；用户可在设置里自主开启）：
  * 屏幕：实时视频流（每帧 grab 主屏 → 缩到 ~480 宽 → 感知哈希/亮度/色彩/运动/文字区块特征）
  * 声音：持续语音时已有转写文本；另做环境声级统计（不看内容）
  * 表情/动作：复用 FaceCapture（人脸框、表情）；额外做「大幅动作/离开画面」检测
  * 键鼠活跃度：GetLastInputInfo 的空闲时长；活跃/静止
  * 前台窗口：窗口标题 + 进程名（如 "Steam" / "Wuthering Waves"）

判断（trigger）：
  * 每 interval 秒定期评估一次
  * 画面变化大 / 表情突变 / 声音突然变大 → 立即评估
  * 当前场景持续 N 分钟 → 给相应建议（如长时间打游戏提醒休息）

隐私：默认全部关闭；开启后画面与描述会发给 DeepSeek 生成建议。
"""
import ctypes
import hashlib
import math
import os
import threading
import time

# ---------- 采集器 ----------


class ScreenProbe:
    """实时屏幕采集（视频流）：不落盘，只提取特征与可选的压缩帧。"""

    def __init__(self):
        self.last_frame = None
        self.last_hash = None
        self.prev_sig = None
        self.avg_brightness = 0.0
        self.motion = 0.0
        self.frame_count = 0
        self.last_error = ""
        self._w = 480

    def grab(self, screen=None):
        try:
            from PySide6 import QtWidgets, QtGui
            if screen is None:
                screen = QtWidgets.QApplication.primaryScreen()
            if screen is None:
                return None
            pm = screen.grabWindow(0)
            if pm.isNull():
                return None
            img = pm.toImage()
            w, h = img.width(), img.height()
            if w <= 0 or h <= 0:
                return None
            tw = self._w
            th = max(1, int(h * tw / w))
            img = img.scaled(tw, th)
            # 抓成 QImage → 简单特征（纯 Python，避免依赖 numpy）
            self.last_frame = (img.width(), img.height())
            self.frame_count += 1
            return img
        except Exception as e:
            self.last_error = str(e)
            return None

    def features(self, img):
        """从 QImage 提取：感知哈希（64bit）、平均亮度、运动量、主色。"""
        try:
            w, h = img.width(), img.height()
            gw, gh = 9, 8
            small = img.scaled(gw, gh)
            vals = []
            for y in range(gh):
                for x in range(gw):
                    c = small.pixelColor(x, y)
                    vals.append(0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue())
            # 感知哈希：相邻比较
            bits = 0
            for y in range(gh):
                for x in range(gw - 1):
                    bits = (bits << 1) | (1 if vals[y * gw + x] > vals[y * gw + x + 1] else 0)
            bright = sum(vals) / max(1, len(vals))
            # 中心区域主色
            cx = img.pixelColor(w // 2, h // 3)
            return {
                "phash": bits,
                "brightness": round(bright, 1),
                "color": (cx.red(), cx.green(), cx.blue()),
                "w": w, "h": h,
            }
        except Exception as e:
            self.last_error = str(e)
            return None

    @staticmethod
    def hamming(a, b):
        if a is None or b is None:
            return 64
        x = a ^ b
        n = 0
        while x:
            n += x & 1
            x >>= 1
        return n

    def measure(self, img):
        f = self.features(img)
        if not f:
            return None
        prev_hash = self.last_hash
        prev_sig = self.prev_sig
        if prev_hash is not None:
            d = self.hamming(f["phash"], prev_hash)
            self.motion = round(min(1.0, d / 32.0), 2)
        f["motion"] = self.motion
        f["changed"] = (prev_hash is None) or (self.hamming(f["phash"], prev_hash) > 8)
        self.last_hash = f["phash"]
        self.prev_sig = f
        self.avg_brightness = f["brightness"]
        return f


class ActivityProbe:
    """键盘/鼠标活跃度：用 Windows GetLastInputInfo 的空闲时长近似（不记录按键内容）。"""

    def __init__(self):
        self.idle_seconds = 0.0
        self.active = True
        self.last_change_ts = 0.0
        self._last_idle = None

    def sample(self):
        try:
            from ctypes import wintypes

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

            li = LASTINPUTINFO()
            li.cbSize = ctypes.sizeof(li)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
                return None
            idle = (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0
            prev = self._last_idle
            self._last_idle = idle
            self.idle_seconds = idle
            was_active = self.active
            self.active = idle < 5.0
            if prev is not None and abs(idle - prev) > 1.0 and self.active and not was_active:
                self.last_change_ts = time.time()
            return {"idle": round(idle, 1), "active": self.active}
        except Exception:
            return None


class WindowProbe:
    """前台窗口标题 + 进程名。"""

    def __init__(self):
        self.title = ""
        self.process = ""
        self.last_change = 0.0

    def _ensure_paths(self):
        """打包后 pywin32 在 voice/pylib 下，需要把 win32 子目录加进 sys.path。"""
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        root = os.path.dirname(here)
        cand = os.path.join(root, "app", "voice", "pylib")
        if not os.path.isdir(cand):
            cand = os.path.join(root, "voice", "pylib")
        for p in (cand, os.path.join(cand, "win32"), os.path.join(cand, "win32", "lib")):
            if os.path.isdir(p) and p not in sys.path:
                sys.path.append(p)

    def sample(self):
        try:
            self._ensure_paths()
            import win32gui
            import win32process
            import psutil
            hwnd = win32gui.GetForegroundWindow()
            title = win32gui.GetWindowText(hwnd) or ""
            proc = ""
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc = psutil.Process(pid).name()
            except Exception:
                pass
            if title != self.title or proc != self.process:
                self.last_change = time.time()
            self.title = title[:120]
            self.process = proc
            return {"title": self.title, "process": self.process}
        except Exception:
            return None


class VoiceLevelProbe:
    """环境声级统计：只看音量不看内容（说话文本由语音会话提供）。"""

    def __init__(self):
        self.level = 0.0
        self.peak = 0.0
        self.quiet_since = time.time()
        self.loud = False

    def sample(self, recording_level=None):
        """recording_level 由主程序在录音时传入（RMS）。"""
        lv = float(recording_level or 0.0)
        self.level = lv
        self.peak = max(self.peak * 0.98, lv)
        self.loud = lv > 1800.0
        return {"level": round(lv, 1), "loud": self.loud}


class ContextSnapshot:
    """一次「情境快照」：把各探针的读数合成 AI 需要的文本描述。"""

    def __init__(self):
        self.ts = time.time()
        self.face = ""
        self.face_score = 0.0
        self.face_motion = ""
        self.screen = None
        self.window = None
        self.activity = None
        self.voice = None
        self.last_speech = ""
        self.scene_minutes = 0.0
        self.scene_key = ""

    def describe(self):
        """生成给 DeepSeek 的简洁中文描述。"""
        parts = []
        if self.window and (self.window.get("title") or self.window.get("process")):
            parts.append("前台窗口：%s（进程 %s）" % (self.window.get("title") or "?", self.window.get("process") or "?"))
        if self.activity:
            parts.append("键鼠：%s，空闲 %.0f 秒" % ("活跃" if self.activity.get("active") else "已闲置",
                                                   self.activity.get("idle", 0)))
        if self.screen:
            s = self.screen
            parts.append("屏幕：亮度 %.0f，主色 RGB%s，画面变化 %.0f%%" % (
                s.get("brightness", 0), s.get("color", (0, 0, 0)),
                (s.get("motion", 0) or 0) * 100))
        if self.face:
            parts.append("表情：%s（置信 %.2f）%s" % (self.face, self.face_score,
                                                ("，" + self.face_motion) if self.face_motion else ""))
        if self.voice:
            parts.append("声音：%s" % ("有说话/发声" if self.voice.get("loud") else "安静"))
        if self.last_speech:
            parts.append("刚才说过：%s" % self.last_speech[:60])
        if self.scene_minutes >= 1:
            parts.append("当前场景已持续 %.0f 分钟" % self.scene_minutes)
        return "；".join(parts) if parts else ""


class ScreenFeatureExtractor:
    """从 QImage 提取「可读的屏幕描述」：亮度分区、文字区块（对高对比小点阵的粗略检测）。"""

    @staticmethod
    def describe(img):
        try:
            w, h = img.width(), img.height()
            if w <= 0 or h <= 0:
                return {}
            gw, gh = 12, 8
            small = img.scaled(gw, gh)
            cells = []
            brights = []
            for y in range(gh):
                for x in range(gw):
                    c = small.pixelColor(x, y)
                    b = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
                    brights.append(b)
                    cells.append((c.red(), c.green(), c.blue()))
            avg = sum(brights) / max(1, len(brights))
            # 亮暗分布（判断是否在玩明亮游戏/看暗色界面）
            dark = sum(1 for b in brights if b < 50) / max(1, len(brights))
            light = sum(1 for b in brights if b > 180) / max(1, len(brights))
            # 颜色丰富度（游戏画面通常色彩丰富）
            rs = [c[0] for c in cells]; gs = [c[1] for c in cells]; bs = [c[2] for c in cells]
            spread = (max(rs) - min(rs) + max(gs) - min(gs) + max(bs) - min(bs)) / 3.0
            # 上下左右亮度对比 → 是否有 HUD / 对话框
            top = sum(brights[:gw]) / gw
            bottom = sum(brights[-gw:]) / gw
            return {
                "avg": round(avg, 1),
                "dark_ratio": round(dark, 2),
                "light_ratio": round(light, 2),
                "color_spread": round(spread, 1),
                "top_bottom_diff": round(top - bottom, 1),
            }
        except Exception:
            return {}

    @staticmethod
    def to_png_bytes(img, max_w=960):
        """把 QImage 压成一张小 PNG（给 DeepSeek 看画面用，走 data URL）。"""
        try:
            from PySide6 import QtCore
            small = img
            if img.width() > max_w:
                small = img.scaledToWidth(max_w)
            buf = QtCore.QBuffer()
            buf.open(QtCore.QIODevice.WriteOnly)
            small.save(buf, "PNG")
            return bytes(buf.data())
        except Exception:
            return None


class Awareness:
    """情境感知调度器：定期+变化触发，产出「当前情境快照」并回调 on_advice。"""

    def __init__(self, on_advice=None, on_state=None):
        self.on_advice = on_advice      # (snapshot, reason) -> 让主程序主动说话
        self.on_state = on_state        # (state_dict) -> 给 UI 显示状态
        self.screen = ScreenProbe()
        self.activity = ActivityProbe()
        self.window = WindowProbe()
        self.voice = VoiceLevelProbe()
        self.enabled = False
        self.interval = 60.0
        self.change_trigger = True
        self.screen_enabled = True      # 是否抓屏（关闭后只看窗口/活跃度/表情）
        self.only_suggest = False       # True=只建议不主动发言（保留）
        self.face_label = ""
        self.face_score = 0.0
        self.face_motion = ""
        self.last_speech = ""
        self.last_advice_ts = 0.0
        self.last_trigger_reason = ""
        self.scene_key = ""
        self.scene_since = time.time()
        self.snapshot = ContextSnapshot()
        self._tick_timer = None
        self._last_img = None
        self._last_change_ts = 0.0
        self._busy = False
        self.started = False

    # ---------- 生命周期 ----------
    def start(self, timer):
        """timer: 外部 QTimer（GUI 线程），每 1000ms 调 self.tick。"""
        self.enabled = True
        self._tick_timer = timer
        self.started = True
        self.scene_since = time.time()
        self.scene_key = ""
        self.last_advice_ts = time.time() - self.interval  # 允许第一次尽早评估

    def stop(self):
        self.enabled = False
        self.started = False
        if self._tick_timer is not None:
            try:
                self._tick_timer.stop()
            except Exception:
                pass

    # ---------- 每 tick 的采集 ----------
    def tick(self, now=None):
        now = now or time.time()
        if not self.enabled:
            return None
        try:
            self.window.sample()
            self.activity.sample()
            if self.screen_enabled:
                img = self.screen.grab()
                if img is not None:
                    feats = self.screen.measure(img)
                    self._last_img = img
                    if feats and feats.get("changed"):
                        self._last_change_ts = now
        except Exception:
            pass
        snap = self.snapshot
        snap.ts = now
        snap.window = {"title": self.window.title, "process": self.window.process}
        snap.activity = {"idle": self.activity.idle_seconds, "active": self.activity.active}
        snap.screen = self.screen.prev_sig
        snap.face = self.face_label
        snap.face_score = self.face_score
        snap.face_motion = self.face_motion
        snap.voice = self.voice.sample()
        snap.last_speech = self.last_speech
        # 场景持续时长
        key = (self.window.process or "") + "|" + (self.window.title or "")[:40]
        if key != self.scene_key:
            self.scene_key = key
            self.scene_since = now
        snap.scene_key = key
        snap.scene_minutes = (now - self.scene_since) / 60.0

        # 触发判断
        reason = None
        if now - self.last_advice_ts >= self.interval:
            reason = "interval"
        if self.change_trigger and self._last_change_ts > self.last_advice_ts and now - self.last_advice_ts >= 6:
            reason = "change"
        if reason and not self._busy:
            self.last_advice_ts = now
            self.last_trigger_reason = reason
            self._busy = True
            if self.on_advice:
                try:
                    self.on_advice(snap, reason)
                except Exception:
                    self._busy = False
            else:
                self._busy = False
        if self.on_state:
            self.on_state(self.state())
        return snap

    def advice_done(self):
        self._busy = False

    def state(self):
        return {
            "enabled": self.enabled,
            "scene": self.window.title or self.window.process or "",
            "idle": round(self.activity.idle_seconds, 1),
            "brightness": self.screen.avg_brightness,
            "face": self.face_label,
            "minutes": round(self.snapshot.scene_minutes, 1),
        }

    # ---------- 给 AI 的提示 ----------
    def prompt(self, snap, reason="interval"):
        desc = snap.describe()
        extra = ""
        if reason == "change":
            extra = "（画面刚刚有明显变化）"
        return (
            "（情境提示：你在帮对方看顾桌面。%s%s。请以心月狐的身份，"
            "根据当前情境给一句很短、自然、不打扰的关心或建议；不超过 25 个字；"
            "不要解释你在看屏幕或摄像头，不要提及「被监控」之类的话。）"
        ) % (desc, extra)

