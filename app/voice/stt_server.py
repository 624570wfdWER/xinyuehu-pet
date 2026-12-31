# -*- coding: utf-8 -*-
"""
心月狐 听写端点（本地 HTTP，127.0.0.1:17323）
=============================================
模型：SenseVoice-Small (int8, sherpa-onnx) —— 中文/英文/日文/韩文/粤语，本地离线识别
输入：POST /transcribe  { wavBase64: "<16k PCM16 单声道 WAV 的 base64>" }
输出：{ ok, text, duration }
"""
import base64
import io
import json
import os
import sys
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
# 语音依赖（sherpa-onnx、onnxruntime）与 SenseVoice 模型不随仓库分发：
# 用 XINYUE_VOICE_PYLIB / XINYUE_STT_MODEL_DIR 指向本地安装位置
_PYLIB = os.environ.get("XINYUE_VOICE_PYLIB") or os.path.join(HERE, "pylib")
if os.path.isdir(_PYLIB) and _PYLIB not in sys.path:
    sys.path.insert(0, _PYLIB)
# 先让 Windows 从我们自带的 onnxruntime 目录解析 DLL，避免加载到系统里的旧版 1.17
_DLL_DIR = os.path.join(_PYLIB, "onnxruntime", "capi")
if os.path.isdir(_DLL_DIR):
    try:
        os.add_dll_directory(_DLL_DIR)
    except Exception:
        pass

def _decode_wav(wav_bytes):
    """解码 16k PCM16 单声道 WAV -> float32 list"""
    import array
    wf = wave.open(io.BytesIO(wav_bytes), "rb")
    sr = wf.getframerate(); nch = wf.getnchannels(); sw = wf.getsampwidth(); n = wf.getnframes()
    raw = wf.readframes(n); wf.close()
    if sw != 2:
        raise ValueError("only 16-bit PCM supported")
    a = array.array("h"); a.frombytes(raw)
    if nch > 1:
        a = array.array("h", [sum(a[i:i+nch]) // nch for i in range(0, len(a), nch)])
    scale = 1.0 / 32768.0
    return [v * scale for v in a], sr, n / float(sr)

HOST = "127.0.0.1"
PORT = int(os.environ.get("XINYUE_STT_PORT", "17323"))


def _find_model_dir():
    """模型查找顺序：环境变量 → 本目录 → %APPDATA%、%LOCALAPPDATA% 下的用户数据目录。"""
    cands = []
    env = os.environ.get("XINYUE_STT_MODEL_DIR")
    if env:
        cands.append(env)
    cands.append(os.path.join(HERE, "models", "sense-voice"))
    for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands.append(os.path.join(base, "XinyuehuPet", "models", "sense-voice"))
    for d in cands:
        if os.path.exists(os.path.join(d, "model.int8.onnx")) and os.path.exists(os.path.join(d, "tokens.txt")):
            return d
    return cands[0] if cands else os.path.join(HERE, "models", "sense-voice")


MODEL_DIR = _find_model_dir()
MODEL_ONNX = os.path.join(MODEL_DIR, "model.int8.onnx")
TOKENS = os.path.join(MODEL_DIR, "tokens.txt")


def log(*a):
    print("[stt]", *a, flush=True)


class RecognizerHolder:
    rec = None
    error = None
    loading = False


def load_model():
    if RecognizerHolder.rec is not None or RecognizerHolder.loading:
        return
    RecognizerHolder.loading = True
    try:
        import onnxruntime  # noqa: F401  （先加载新版 onnxruntime，满足 sherpa 的 API 版本要求）
        import sherpa_onnx
        for p in (MODEL_ONNX, TOKENS):
            if not os.path.exists(p):
                raise FileNotFoundError(p)
        t0 = time.time()
        RecognizerHolder.rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=MODEL_ONNX, tokens=TOKENS, num_threads=4, language="auto", use_itn=True,
        )
        log(f"sense-voice ready in {time.time()-t0:.1f}s")
    except Exception as e:
        RecognizerHolder.error = f"{type(e).__name__}: {e}"
        log("load failed:", RecognizerHolder.error)
    finally:
        RecognizerHolder.loading = False


class Handler(BaseHTTPRequestHandler):
    server_version = "XinyueSTT/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            self._json(200, {
                "ok": True, "service": "xinyue-stt", "port": PORT,
                "model": "SenseVoice int8", "loaded": RecognizerHolder.rec is not None,
                "loading": RecognizerHolder.loading, "error": RecognizerHolder.error,
                "pid": os.getpid(),
            })
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] != "/transcribe":
            self._json(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
            payload = json.loads(self.rfile.read(min(n, 32 * 1024 * 1024)).decode("utf-8") or "{}")
            wav_b64 = payload.get("wavBase64") or ""
            wav_bytes = base64.b64decode(wav_b64)
        except Exception as e:
            self._json(400, {"ok": False, "error": f"bad request: {e}"})
            return
        try:
            wf = wave.open(io.BytesIO(wav_bytes), "rb")
            sr = wf.getframerate()
            nframes = wf.getnframes()
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            wf.close()
            if nframes <= int(sr * 0.25):
                self._json(200, {"ok": True, "text": "", "tooShort": True})
                return
        except Exception as e:
            self._json(400, {"ok": False, "error": f"invalid wav: {e}"})
            return

        # 懒加载（首次请求时加载，避免拖慢主进程启动）
        if RecognizerHolder.rec is None and RecognizerHolder.error is None:
            load_model()
            # 给加载线程一点时间
            for _ in range(40):
                if RecognizerHolder.rec is not None or RecognizerHolder.error:
                    break
                time.sleep(0.25)
        if RecognizerHolder.rec is None:
            self._json(503, {"ok": False, "error": "听写模型未就绪: " + str(RecognizerHolder.error or "加载中")})
            return
        try:
            t0 = time.time()
            samples, sr2, dur = _decode_wav(wav_bytes)
            stream = RecognizerHolder.rec.create_stream()
            stream.accept_waveform(sr2, samples)
            RecognizerHolder.rec.decode_stream(stream)
            text = (stream.result.text or "").strip()
            log(f"transcribe {dur:.1f}s -> {text!r} in {time.time()-t0:.2f}s")
            self._json(200, {"ok": True, "text": text, "duration": round(dur, 2)})
        except Exception as e:
            log("transcribe error:", type(e).__name__, e)
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})


def main():
    load_model()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log(f"listening http://{HOST}:{PORT} pid={os.getpid()} loaded={RecognizerHolder.rec is not None} error={RecognizerHolder.error}")
    print("STT_READY" if RecognizerHolder.rec is not None else "STT_NOT_READY", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
