# -*- coding: utf-8 -*-
"""
心月狐 · 桌宠 发布包构建脚本
==============================
一次性生成：
  dist/XinyuehuPet/          便携版（双击 XinyuehuPet.exe 直接用）
  dist/XinyuehuPet-Setup.exe 安装程序（默认装到 %LOCALAPPDATA%\\Programs\\XinyuehuPet）

用法（在仓库根目录执行）：
  python -X utf8 build_tool\\build.py

依赖（仅构建时需要）：
  Python 3.10+ x64、PyInstaller（pip install pyinstaller）
  源码运行所需运行时：app/pylib_qt（PySide6）、app/voice/pylib（edge-tts/sherpa-onnx/onnxruntime）、
  app/voice/models/sense-voice（SenseVoice 模型）——会一并打进包里。
"""
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
BUILD = os.path.join(ROOT, "build")
APP_NAME = "XinyuehuPet"
SETUP_NAME = "XinyuehuPet-Setup"


def find_tool(name, extra=()):
    for c in list(extra) + [os.environ.get(name.upper())]:
        if c and os.path.exists(c):
            return c
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def run(cmd, **kw):
    print(">>", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, **kw)


def check_sources():
    # 允许自己调用自己（从 build_tool 目录导入 make_installer_exe）
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    if os.path.join(ROOT, "build_tool") not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, "build_tool"))
    need = [
        ("app_qt/qt_pet.py", "主程序"),
        ("app_qt/awareness.py", "情境感知模块"),
        ("app/pylib_qt/PySide6/QtWidgets.pyd", "PySide6 运行时"),
        ("app/voice/tts_server.py", "TTS 服务脚本"),
        ("app/voice/stt_server.py", "STT 服务脚本"),
        ("app/voice/pylib/edge_tts", "edge-tts 依赖"),
        ("app/voice/models/sense-voice/model.int8.onnx", "SenseVoice 模型"),
        ("app/voice/pylib/cv2", "opencv-python（面部捕捉）"),
        ("app/voice/models/yunet/face_detection_yunet_2023mar.onnx", "YuNet 人脸检测模型"),
        ("app/voice/models/ferplus/emotion-ferplus-8.onnx", "FER+ 表情模型"),
        ("app/voice/pylib/win32", "pywin32（前台窗口检测）"),
    ]
    miss = [n for n, d in need if not os.path.exists(os.path.join(ROOT, n))]
    if miss:
        sys.exit("缺少构建源：\n  " + "\n  ".join(miss) + "\n请先按 README 安装本地运行时与模型。")
    for d in ("app/userdata", "app/logs"):
        p = os.path.join(ROOT, d)
        if os.path.isdir(p):
            print("注意：", d, "不会被打进发布包（构建前请确认已清理）")


def pyinstaller():
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", APP_NAME,
        "--distpath", DIST, "--workpath", os.path.join(BUILD, "pyinstaller"),
        "--specpath", BUILD,
        "--paths", os.path.join(ROOT, "app", "pylib_qt"),
        "--icon", os.path.join(ROOT, "app", "assets", "icon.ico"),
        "--add-data", os.path.join(ROOT, "app", "assets") + os.pathsep + os.path.join("app", "assets"),
        "--add-data", os.path.join(ROOT, "app", "voice", "tts_server.py") + os.pathsep + os.path.join("app", "voice"),
        "--add-data", os.path.join(ROOT, "app", "voice", "stt_server.py") + os.pathsep + os.path.join("app", "voice"),
        "--hidden-import", "PySide6.QtMultimedia",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        # 这些只在本机开发环境存在（如 torch/torchvision），绝不进包
        "--exclude-module", "torch", "--exclude-module", "torchvision", "--exclude-module", "torchaudio",
        "--exclude-module", "triton", "--exclude-module", "llvmlite", "--exclude-module", "numba",
        "--exclude-module", "transformers", "--exclude-module", "datasets", "--exclude-module", "sklearn",
        "--exclude-module", "playwright", "--exclude-module", "matplotlib", "--exclude-module", "scipy",
        "--exclude-module", "pandas", "--exclude-module", "IPython", "--exclude-module", "jupyter",
        "--exclude-module", "PyQt5", "--exclude-module", "PyQt6", "--exclude-module", "tkinter",
        # 摄像头/表情识别运行依赖（也可由 pip --target 安装）
        "--hidden-import", "cv2", "--hidden-import", "onnxruntime",
        # 情境感知：前台窗口检测 + 屏抓（Pillow）
        "--hidden-import", "win32gui", "--hidden-import", "win32process", "--hidden-import", "win32api",
        "--hidden-import", "pywintypes", "--hidden-import", "psutil",
        "--hidden-import", "PIL", "--hidden-import", "PIL.Image", "--hidden-import", "PIL.ImageGrab",
        "--add-data", os.path.join(ROOT, "app_qt", "awareness.py") + os.pathsep + "app_qt",
        os.path.join(ROOT, "app_qt", "qt_pet.py"),
    ]
    r = run(cmd, cwd=ROOT)
    if r.returncode != 0:
        sys.exit(r.returncode)


def copy_voice_runtime():
    """把语音依赖与 SenseVoice 模型复制进 _internal/app/voice/。"""
    internal = os.path.join(DIST, APP_NAME, "_internal")
    dst_voice = os.path.join(internal, "app", "voice")
    os.makedirs(dst_voice, exist_ok=True)
    for sub in ("pylib", "models"):
        src = os.path.join(ROOT, "app", "voice", sub)
        dst = os.path.join(dst_voice, sub)
        if not os.path.isdir(src):
            print("跳过（源不存在）:", src); continue
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        print("已复制:", os.path.relpath(dst, ROOT), flush=True)


def trim_unused_qt():
    """去掉 Qt 的翻译、无用插件，减小体积。"""
    internal = os.path.join(DIST, APP_NAME, "_internal")
    for rel in ("PySide6/translations", "PySide6/plugins/sqldrivers", "PySide6/plugins/networkinformation"):
        p = os.path.join(internal, rel)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
            print("已精简:", rel, flush=True)


def main():
    check_sources()
    t0 = time.time()
    for d in (DIST, BUILD):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
    os.makedirs(BUILD, exist_ok=True)
    pyinstaller()
    copy_voice_runtime()
    trim_unused_qt()
    # 生成单文件安装器（便携版 zip + PyInstaller 安装程序）
    import make_installer_exe
    make_installer_exe.main()
    total = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(DIST) for f in fs)
    print("build done in %.0fs; dist size %.0f MB" % (time.time() - t0, total / 1048576), flush=True)


if __name__ == "__main__":
    main()
