# -*- coding: utf-8 -*-
"""
心月狐 语音端点（本地 HTTP，127.0.0.1）
=========================================
只监听回环地址，供桌宠主程序调用：
  GET  /health             -> 能力列表（edge-tts / system sapi）
  POST /tts  {text, style, force_engine?}
        -> 音频字节（audio/mpeg 或 audio/wav），HTTP header X-TTS-Engine 标记引擎

语音链：优先 edge-tts（微软 Neural 音色，可调语速/音高），失败自动降级到
Windows 自带 SAPI 语音（离线可用），保证“总会出声”。
"""
import asyncio
import io
import json
import os
import re
import ssl
import sys
import threading
import time
import traceback
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
# 语音依赖（edge-tts、sherpa-onnx、onnxruntime）不随仓库分发：
# 请 pip install 到本目录的 pylib\，或用环境变量 XINYUE_VOICE_PYLIB 指向安装位置
_PYLIB = os.environ.get("XINYUE_VOICE_PYLIB") or os.path.join(HERE, "pylib")
if os.path.isdir(_PYLIB) and _PYLIB not in sys.path:
    sys.path.insert(0, _PYLIB)

VOICE = os.environ.get("XINYUE_TTS_VOICE") or "zh-CN-XiaoyiNeural"
HOST = "127.0.0.1"
PORT = int(os.environ.get("XINYUE_TTS_PORT", "17322"))

# 语速 / 音高相对基准的偏移，按角色情绪做微调（edge-tts 的 rate/pitch 用百分比与 Hz）
# 晓伊（Xiaoyi）比晓晓更年轻灵动，配心月狐的慵懒狡黠；整体压低语速、音高略提，带一点耳语感。
STYLES = {
    "normal":   {"rate": "-8%",  "pitch": "+4Hz"},
    "happy":    {"rate": "+2%",  "pitch": "+12Hz"},
    "playful":  {"rate": "+4%",  "pitch": "+8Hz"},
    "shy":      {"rate": "-12%", "pitch": "+2Hz"},
    "sad":      {"rate": "-14%", "pitch": "-8Hz"},
    "sleepy":   {"rate": "-18%", "pitch": "-4Hz"},
    "angry":    {"rate": "-2%",  "pitch": "-3Hz"},
    "cold":     {"rate": "-10%", "pitch": "-1Hz"},
    "thinking": {"rate": "-10%", "pitch": "+0Hz"},
}


def log(*a):
    print("[tts]", *a, flush=True)


def make_ssl_ctx():
    """独立 SSL context，避免某些环境缺证书库导致 edge_tts 失败。"""
    ctx = ssl.create_default_context()
    try:
        import certifi  # type: ignore
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    return ctx


def ssml_clean(text: str, max_len: int = 600) -> str:
    text = re.sub(r"[#<>\[\]{}|`~^*_\\]+", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


async def edge_synth(text: str, style: str) -> bytes:
    import edge_tts
    st = STYLES.get(style, STYLES["normal"])
    kwargs = dict(voice=VOICE, rate=st["rate"], pitch=st["pitch"])
    # 不同版本签名略有差异，逐一兼容
    comm = edge_tts.Communicate(text, voice=VOICE, rate=st["rate"], pitch=st["pitch"])
    chunks = []
    async for item in comm.stream():
        if item.get("type") == "audio":
            chunks.append(item["data"])
    if not chunks:
        raise RuntimeError("edge-tts 未返回音频")
    return b"".join(chunks)


def sapi_synth(text: str, style: str) -> bytes:
    """Windows SAPI（离线兜底）：生成 WAV 字节。用 PowerShell 调 SpVoice 写临时文件。"""
    import subprocess, tempfile
    tmp = os.path.join(tempfile.gettempdir(), f"xinyue_sapi_{os.getpid()}_{int(time.time()*1000)}.wav")
    rate = {"happy": 2, "playful": 2, "sad": -2, "sleepy": -3, "shy": -1}.get(style, 0)
    ps = f"""
try {{
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $voiceNames = @($synth.GetInstalledVoices() | ForEach-Object {{ $_.VoiceInfo.Name }})
    $pick = ($voiceNames | Where-Object {{ $_ -match 'Huihui|Yaoyao|Kangkang|Xiaoxiao' }} | Select-Object -First 1)
    if ($pick) {{ $synth.SelectVoice($pick) }}
    $synth.Rate = {rate}
    $synth.SetOutputToWaveFile('{tmp}')
    $synth.Speak([Console]::In.ReadToEnd())
    $synth.Dispose()
}} catch {{
    $voice = New-Object -ComObject SAPI.SpVoice
    $out = New-Object -ComObject SAPI.SpFileStream
    $out.Open('{tmp}', 3, $false)
    $voice.AudioOutputStream = $out
    $voice.Rate = {rate}
    $voice.Speak([Console]::In.ReadToEnd()) | Out-Null
    $out.Close()
}}
"""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        input=text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
    )
    if proc.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 100:
        raise RuntimeError("SAPI 合成失败: " + proc.stderr.decode("utf-8", "ignore")[:200])
    data = open(tmp, "rb").read()
    try:
        os.remove(tmp)
    except OSError:
        pass
    return data


_tts_lock = asyncio.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "XinyueVoice/1.0"

    def log_message(self, fmt, *args):  # 静音默认访问日志
        pass

    def _send(self, code: int, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            self._json(200, {"ok": True, "service": "xinyue-voice", "port": PORT, "voice": VOICE,
                             "styles": list(STYLES.keys()), "pid": os.getpid()})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] != "/tts":
            self._json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(min(length, 64 * 1024)) if length else b"{}"
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            self._json(400, {"error": f"bad request: {e}"})
            return

        text = ssml_clean(payload.get("text", ""))
        style = payload.get("style") or "normal"
        force = payload.get("force_engine")
        if not text:
            self._json(400, {"error": "empty text"})
            return

        # 1) edge-tts（在线 neural）
        if force != "sapi":
            for attempt in range(2):
                try:
                    started = time.time()
                    audio = asyncio.run(edge_synth(text, style))
                    log(f"edge ok style={style} chars={len(text)} bytes={len(audio)} {time.time()-started:.1f}s")
                    self._send(200, audio, "audio/mpeg", {"X-TTS-Engine": "edge-tts", "X-TTS-Voice": VOICE})
                    return
                except Exception as e:
                    log(f"edge fail attempt={attempt} {type(e).__name__}: {e}")
                    time.sleep(0.6)

        # 2) SAPI 离线兜底
        try:
            started = time.time()
            wav = sapi_synth(text, style)
            log(f"sapi ok style={style} bytes={len(wav)} {time.time()-started:.1f}s")
            self._send(200, wav, "audio/wav", {"X-TTS-Engine": "sapi"})
            return
        except Exception as e:
            log("sapi fail:", e)
            self._json(503, {"error": "tts unavailable", "detail": str(e)[:200]})


def main():
    # 启动时自检一次 edge 连通性（不阻塞服务）
    def warm():
        try:
            audio = asyncio.run(edge_synth("月华如练。", "normal"))
            log("warmup edge ok", len(audio))
        except Exception as e:
            log("warmup edge fail (will fallback to sapi):", type(e).__name__, str(e)[:160])
    threading.Thread(target=warm, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log(f"listening http://{HOST}:{PORT} pid={os.getpid()} python={sys.version.split()[0]}")
    srv.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        traceback.print_exc()
        sys.exit(1)
