# -*- coding: utf-8 -*-
"""心月狐 · 桌宠 启动器（无控制台）。等价于双击根目录的「启动桌宠.bat」。"""
import os
import sys
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "qt_pet.py")

# 优先 pythonw（无黑窗）；找不到则退回 python
python = sys.executable
for c in (os.environ.get("XINYUE_PYTHON"), r"C:\Python314\pythonw.exe", r"C:\Python314\python.exe"):
    if c and os.path.exists(c):
        python = c
        break

env = dict(os.environ)
env["PYTHONIOENCODING"] = "utf-8"
env["PYTHONUTF8"] = "1"
# 保留用户可能设置的 XINYUE_QT_LIB / XINYUE_VOICE_DIR / XINYUE_PYTHON / DEEPSEEK_API_KEY

flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
subprocess.Popen([python, "-X", "utf8", SCRIPT], cwd=ROOT, env=env,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                 creationflags=flags, close_fds=True)
