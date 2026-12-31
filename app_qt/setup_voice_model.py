# -*- coding: utf-8 -*-
"""
下载 SenseVoice 语音识别模型（约 230MB），用于桌宠的本地听写（麦克风语音转文字）。

用法：
    python app_qt/setup_voice_model.py [--mirror hf-mirror|huggingface]

模型会下载到 app/voice/models/sense-voice/。已存在且大小正确时自动跳过。
如果网络访问 hf-mirror.com 较慢，可加 --mirror huggingface 改用官方源。
"""
import os
import sys
import time

BASE_MIRRORS = {
    "hf-mirror": "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/",
    "huggingface": "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/",
}
FILES = [("model.int8.onnx", 239233841), ("tokens.txt", 315894)]


def download(url, dst, size, retries=8):
    for attempt in range(retries):
        have = os.path.getsize(dst) if os.path.exists(dst) else 0
        if have >= size:
            print("  %s 已存在（%d 字节）" % (os.path.basename(dst), have))
            return True
        try:
            import urllib.request
            req = urllib.request.Request(url)
            if have:
                req.add_header("Range", "bytes=%d-" % have)
            with urllib.request.urlopen(req, timeout=(20, 120)) as r:
                if r.status != 200 and r.status != 206:
                    raise RuntimeError("HTTP %d" % r.status)
                if r.status == 200:
                    have = 0
                mode = "ab" if have else "wb"
                with open(dst, mode) as f:
                    total = have
                    last = time.time()
                    while True:
                        chunk = r.read(512 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        total += len(chunk)
                        if time.time() - last > 2:
                            last = time.time()
                            print("  %s %d / %d KB" % (os.path.basename(dst), total // 1024, size // 1024), flush=True)
            if os.path.getsize(dst) >= size:
                print("  %s 下载完成" % os.path.basename(dst))
                return True
        except Exception as e:
            print("  第 %d 次尝试失败：%s" % (attempt + 1, type(e).__name__), str(e)[:100], flush=True)
            time.sleep(2)
    return False


def main():
    mirror = "hf-mirror"
    if "--mirror" in sys.argv:
        mirror = sys.argv[sys.argv.index("--mirror") + 1]
    base = BASE_MIRRORS.get(mirror, BASE_MIRRORS["hf-mirror"])
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dst_dir = os.path.join(root, "app", "voice", "models", "sense-voice")
    os.makedirs(dst_dir, exist_ok=True)
    print("下载 SenseVoice 模型到：%s" % dst_dir)
    print("镜像：%s" % base)
    ok = True
    for name, size in FILES:
        ok = download(base + name, os.path.join(dst_dir, name), size) and ok
    if ok:
        print("完成！现在可以启动桌宠并使用麦克风。")
        return 0
    print("有文件未能下载完整，请重试（支持断点续传）。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
