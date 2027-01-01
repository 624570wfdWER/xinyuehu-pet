# -*- coding: utf-8 -*-
"""
生成「安装程序」XinyuehuPet-Setup.exe
===================================
安装器 = 轻量 PyInstaller onedir 程序（不依赖 onefile 临时解压目录），
          读取同目录的 XinyuehuPet-portable.zip 解压安装到 %LOCALAPPDATA%\\Programs\\XinyuehuPet。

产物（都在 dist\\）：
  XinyuehuPet\\                便携版目录（可直接运行 XinyuehuPet.exe）
  XinyuehuPet-portable.zip     便携版压缩包
  XinyuehuPet-Setup.exe        安装程序（双击，下一步→安装→完成）
  XinyuehuPet-Setup\\          安装程序依赖目录（与 .exe 同目录，必须一起分发）
  XinyuehuPet-Setup-.zip       建议分发用：把 Setup 目录打成 zip（见 README）
"""
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
BUILD = os.path.join(ROOT, "build")
PAYLOAD = os.path.join(DIST, "XinyuehuPet")
ZIP_NAME = "XinyuehuPet-portable.zip"
ZIP_PATH = os.path.join(DIST, ZIP_NAME)
SETUP_DIR = os.path.join(DIST, "XinyuehuPet-Setup")
SETUP_EXE = os.path.join(DIST, "XinyuehuPet-Setup.exe")

INSTALLER_PY = r'''# -*- coding: utf-8 -*-
"""心月狐 · 桌宠 安装程序（轻量）。读取同目录的 XinyuehuPet-portable.zip 并安装。"""
import os, sys, zipfile, shutil, subprocess, time, threading
# 预创建数据目录：个别环境下父进程建目录会改变权限，先由本进程确保存在
for _base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
    if _base:
        for _sub in ("XinyuehuPet", "XinyuehuPet\\userdata", "XinyuehuPet\\logs"):
            try:
                os.makedirs(os.path.join(_base, _sub), exist_ok=True)
            except Exception:
                pass
from PySide6 import QtCore, QtWidgets

APP_NAME = "心月狐桌宠"
APP_EXE = "XinyuehuPet.exe"
INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Programs", "XinyuehuPet")
START_MENU = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Microsoft", "Windows", "Start Menu", "Programs", "心月狐桌宠")
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "XinyuehuPet")
ZIP_NAME = "XinyuehuPet-portable.zip"


def exe_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def find_payload():
    cands = [
        os.path.join(exe_dir(), ZIP_NAME),
        os.path.join(exe_dir(), "..", ZIP_NAME),
        os.path.join(exe_dir(), "dist", ZIP_NAME),
    ]
    for c in cands:
        if os.path.exists(c):
            return os.path.abspath(c)
    return None


def make_shortcut(lnk, target, workdir, icon):
    ps = ('$s=(New-Object -ComObject WScript.Shell).CreateShortcut("%s");'
          '$s.TargetPath="%s";$s.WorkingDirectory="%s";$s.IconLocation="%s";$s.Description="%s";$s.Save()'
          % (lnk, target, workdir, icon, APP_NAME))
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   creationflags=0x08000000, capture_output=True, timeout=30)


def _merge_tree(src, dst, progress, start_pct=72, span_pct=16):
    """把 src 内容合并复制进 dst：
    - 保留 dst 中与本程序无关的文件/文件夹，不整目录删除
    - 同名文件覆盖（先清只读位；被占用时重试，失败明确报出文件）
    - _internal/ 下新版不再存在的旧文件会在复制完成后清理（保留用户文件）
    """
    files = []
    for root, dirs, names in os.walk(src):
        for n in names:
            files.append(os.path.join(root, n))
    total = max(1, len(files))
    done = 0
    for fpath in files:
        rel = os.path.relpath(fpath, src)
        target = os.path.join(dst, rel)
        tdir = os.path.dirname(target)
        try:
            os.makedirs(tdir, exist_ok=True)
        except FileExistsError:
            raise RuntimeError("无法创建目录（同名文件已存在）：%s" % tdir)
        if os.path.isdir(target):
            raise RuntimeError("目标路径是文件夹，无法写入文件：%s" % target)
        for attempt in range(4):
            try:
                if os.path.exists(target):
                    os.chmod(target, 0o666)
                shutil.copy2(fpath, target)
                break
            except PermissionError:
                # 被占用/只读：稍等重试（可能刚被 taskkill 结束的进程尚未释放）
                time.sleep(0.8)
            except FileNotFoundError:
                os.makedirs(tdir, exist_ok=True)
                time.sleep(0.3)
            except OSError as e:
                if attempt == 3:
                    raise RuntimeError("写入失败：%s（%s）" % (rel, e))
                time.sleep(0.5)
        else:
            raise RuntimeError("文件被占用，无法覆盖：%s（请先退出心月狐后重试）" % rel)
        done += 1
        if done % 5 == 0 or done == total:
            pct = start_pct + span_pct * done / total
            progress(pct, "写入文件 %d%%（%d/%d）" % (int(100 * done / total), done, total))
    # 清理 _internal 下旧版本残留（仅限新包中不存在的路径）
    src_files = set(os.path.join(os.path.abspath(dst), os.path.relpath(f, src)) for f in files)
    internal = os.path.join(dst, "_internal")
    removed = 0
    if os.path.isdir(internal):
        for root, dirs, names in os.walk(internal, topdown=False):
            for n in names:
                p = os.path.join(root, n)
                if os.path.abspath(p) not in src_files:
                    try:
                        os.chmod(p, 0o666); os.remove(p); removed += 1
                    except Exception:
                        pass
            for d in dirs:
                p = os.path.join(root, d)
                try:
                    if not os.listdir(p):
                        os.rmdir(p)
                except Exception:
                    pass
    return removed


def do_install(zip_path, install_dir, progress, finish):
    try:
        progress(5, "正在解压安装包...")
        tmp = os.path.join(os.environ.get("TEMP") or os.path.expanduser("~"), "xinyuehu_install_%s" % os.getpid())
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            names = z.namelist()
            for i, n in enumerate(names):
                z.extract(n, tmp)
                if i % 20 == 0:
                    progress(5 + 65 * i / max(1, len(names)), "解压中 %d%%" % int(100 * i / max(1, len(names))))
        src = tmp
        if not os.path.exists(os.path.join(tmp, APP_EXE)):
            alt = [d for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d)) and os.path.exists(os.path.join(tmp, d, APP_EXE))]
            if alt:
                src = os.path.join(tmp, alt[0])
            else:
                raise RuntimeError("安装包内容不完整")
        progress(72, "写入安装目录...")
        subprocess.run(["taskkill", "/im", APP_EXE, "/f"], creationflags=0x08000000, capture_output=True, timeout=20)
        time.sleep(0.8)
        os.makedirs(install_dir, exist_ok=True)
        _merge_tree(src, install_dir, progress)
        progress(90, "创建快捷方式...")
        os.makedirs(START_MENU, exist_ok=True)
        os.makedirs(DATA_DIR, exist_ok=True)
        exe = os.path.join(install_dir, APP_EXE)
        icon = os.path.join(install_dir, "_internal", "app", "assets", "icon.ico")
        try:
            make_shortcut(os.path.join(START_MENU, APP_NAME + ".lnk"), exe, install_dir, icon)
            desktop = os.path.join(os.path.expanduser("~"), "Desktop")
            if os.path.isdir(desktop):
                make_shortcut(os.path.join(desktop, APP_NAME + ".lnk"), exe, install_dir, icon)
        except Exception:
            pass
        try:
            # 记住安装位置，供卸载脚本定位自己
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(os.path.join(DATA_DIR, "install_location.txt"), "w", encoding="utf-8") as f:
                f.write(install_dir)
        except Exception:
            pass
        try:
            with open(os.path.join(install_dir, "uninstall.bat"), "w", encoding="utf-8") as f:
                f.write('@echo off\r\nchcp 65001 >nul\r\necho 正在卸载心月狐桌宠（保留设置）...\r\n'
                        'taskkill /im %s /f >nul 2>nul\r\ntimeout /t 1 /nobreak >nul\r\n'
                        'cd /d "%%~dp0"\r\nrd /s /q "%%~dp0"\r\n'
                        'del "%%APPDATA%%\\Microsoft\\Windows\\Start Menu\\Programs\\心月狐桌宠\\心月狐桌宠.lnk" >nul 2>nul\r\n'
                        'del "%%USERPROFILE%%\\Desktop\\心月狐桌宠.lnk" >nul 2>nul\r\n'
                        'echo 卸载完成（设置保留在 %%APPDATA%%\\XinyuehuPet）。\r\npause\r\n' % APP_EXE)
        except Exception:
            pass
        progress(97, "清理临时文件...")
        shutil.rmtree(tmp, ignore_errors=True)
        progress(100, "安装完成，正在启动心月狐...")
        finish(exe)
    except Exception as e:
        finish(None, str(e))


def _default_install_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Programs", "XinyuehuPet")


class Win(QtWidgets.QWidget):
    def __init__(self, zip_path):
        super().__init__()
        self.zip_path = zip_path
        self.install_dir = _default_install_dir()
        self.setWindowTitle("心月狐桌宠 · 安装")
        self.setFixedSize(480, 360)
        self.setStyleSheet("QWidget{background:#16101a;color:#f0e9dc;font-size:13px;}"
                           "QProgressBar{border:1px solid #8a6a3a;border-radius:6px;background:#241a22;height:18px;text-align:center;}"
                           "QProgressBar::chunk{background:#b3212b;}"
                           "QPushButton{background:#b3212b;color:#fff;border:1px solid #b89152;border-radius:8px;padding:7px 22px;font-size:13px;}"
                           "QPushButton:disabled{background:#3a2a2e;color:#8a7a70;}"
                           "QPushButton#ghost{background:#2a1d26;color:#f4dca6;border:1px solid #6b4a2a;padding:6px 12px;}"
                           "QLineEdit{background:#1d1420;color:#f0e9dc;border:1px solid #6b4a2a;border-radius:7px;padding:6px 8px;font-size:12px;}"
                           "QLineEdit:disabled{color:#8a7a70;}")
        lay = QtWidgets.QVBoxLayout(self); lay.setContentsMargins(26, 22, 26, 20); lay.setSpacing(10)
        title = QtWidgets.QLabel("☾ 心月狐桌宠"); title.setStyleSheet("font-size:20px;color:#f4dca6;font-weight:bold;")
        lay.addWidget(title)
        desc = QtWidgets.QLabel("含运行时、语音依赖与本地语音模型，约 700MB。")
        desc.setStyleSheet("color:#bfb5a5;font-size:11.5px;")
        lay.addWidget(desc)
        lay.addWidget(QtWidgets.QLabel("安装位置："))
        row = QtWidgets.QHBoxLayout()
        self.path_edit = QtWidgets.QLineEdit(self.install_dir)
        self.path_edit.textChanged.connect(self._on_path_changed)
        row.addWidget(self.path_edit, 1)
        self.browse_btn = QtWidgets.QPushButton("更改…"); self.browse_btn.setObjectName("ghost")
        self.browse_btn.clicked.connect(self.browse)
        row.addWidget(self.browse_btn)
        lay.addLayout(row)
        self.hint = QtWidgets.QLabel("可修改路径，或点「更改…」选择文件夹；已有旧版本会被覆盖。")
        self.hint.setStyleSheet("color:#918779;font-size:11px;"); self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        self.bar = QtWidgets.QProgressBar(); self.bar.setRange(0, 100); self.bar.setValue(0)
        lay.addWidget(self.bar)
        self.status = QtWidgets.QLabel("准备就绪"); self.status.setStyleSheet("color:#e2b76a;")
        lay.addWidget(self.status)
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)
        self.btn = QtWidgets.QPushButton("开始安装"); self.btn.clicked.connect(self.start)
        btn_row.addWidget(self.btn)
        lay.addLayout(btn_row)

    def _on_path_changed(self, text):
        t = (text or "").strip().strip('"')
        if t:
            self.install_dir = os.path.abspath(os.path.expandvars(os.path.expanduser(t)))

    def browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "选择安装位置", self.install_dir if os.path.isdir(self.install_dir) else os.path.dirname(self.install_dir))
        if d:
            d = os.path.abspath(d)
            # 若用户选中了父目录（桌面/下载/文档/Programs），自动追加应用名
            if os.path.basename(d).lower() in ("desktop", "下载", "downloads", "documents", "文档", "programs"):
                d = os.path.join(d, APP_NAME)
            self.path_edit.setText(d)
            self.install_dir = d
            sep = os.sep
            if os.path.exists(os.path.join(d, "uninstall.bat")) and not os.path.exists(os.path.join(d, APP_EXE)):
                self.hint.setText("⚠ 这个文件夹看起来是上一次的安装目录，但里面没有主程序。继续安装会覆盖其中的同名文件。")
                self.hint.setStyleSheet("color:#e08a5a;font-size:11px;")
            elif os.path.exists(os.path.join(d, APP_EXE)):
                self.hint.setText("检测到已安装的心月狐，将覆盖更新（保留你的设置与记录）。")
                self.hint.setStyleSheet("color:#e2b76a;font-size:11px;")
            else:
                self.hint.setText("可修改路径，或点「更改…」选择文件夹；已有旧版本会被覆盖。")
                self.hint.setStyleSheet("color:#918779;font-size:11px;")

    def start(self):
        self._on_path_changed(self.path_edit.text())
        if not self.install_dir:
            self.status.setText("请填写安装位置。"); return
        if not os.path.isabs(self.install_dir) or len(self.install_dir) < 4:
            self.status.setText("请填写完整的安装路径。"); return
        try:
            os.makedirs(self.install_dir, exist_ok=True)
            probe = os.path.join(self.install_dir, ".write_test")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
        except Exception as e:
            self.status.setText("该目录不可写：" + str(e) + "（请换一个路径或先退出占用该文件夹的程序）")
            return
        # 开始前确认没有正在运行的心月狐占用文件
        try:
            subprocess.run(["taskkill", "/im", APP_EXE, "/f"], creationflags=0x08000000,
                           capture_output=True, timeout=20)
        except Exception:
            pass
        self.path_edit.setEnabled(False); self.browse_btn.setEnabled(False)
        self.btn.setEnabled(False); self.btn.setText("安装中...")
        threading.Thread(target=do_install, args=(self.zip_path, self.install_dir, self.progress, self.finish), daemon=True).start()

    def progress(self, pct, msg):
        QtCore.QMetaObject.invokeMethod(self, "set_p", QtCore.Qt.QueuedConnection,
                                        QtCore.Q_ARG(int, int(pct)), QtCore.Q_ARG(str, msg))

    @QtCore.Slot(int, str)
    def set_p(self, pct, msg):
        self.bar.setValue(int(pct)); self.status.setText(msg)

    def finish(self, exe, err=None):
        QtCore.QMetaObject.invokeMethod(self, "done_ui", QtCore.Qt.QueuedConnection,
                                        QtCore.Q_ARG(str, exe or ""), QtCore.Q_ARG(str, err or ""))

    @QtCore.Slot(str, str)
    def done_ui(self, exe, err):
        if err:
            self.status.setText("安装失败：" + err)
            self.btn.setText("重试"); self.btn.setEnabled(True)
            self.path_edit.setEnabled(True); self.browse_btn.setEnabled(True)
            return
        self.bar.setValue(100)
        self.status.setText("安装完成，正在启动心月狐...")
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=0x08000000)
        except Exception:
            try:
                os.startfile(exe)
            except Exception:
                pass
        QtCore.QTimer.singleShot(1200, QtWidgets.QApplication.quit)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("心月狐桌宠 安装程序")
    zp = find_payload()
    if not zp:
        QtWidgets.QMessageBox.critical(None, "心月狐桌宠 · 安装", "未找到安装数据文件（%s）。\n请把 XinyuehuPet-portable.zip 放在安装程序同一目录下再运行。" % ZIP_NAME)
        return 1
    w = Win(zp); w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
'''


def build_payload_zip():
    print("zipping portable app...", flush=True)
    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(PAYLOAD):
            for f in files:
                p = os.path.join(root, f)
                arc = os.path.join("XinyuehuPet", os.path.relpath(p, PAYLOAD))
                z.write(p, arc)
    print("payload zip:", ZIP_PATH, round(os.path.getsize(ZIP_PATH) / 1048576, 1), "MB", flush=True)


def build_setup():
    # 生成 onedir 安装器；主程序 exe 与 _internal 放在 dist\XinyuehuPet-Setup\ 内
    # 再在 dist\ 根放一个同名 exe 不方便，所以直接把整个 onedir 内容放到 dist\XinyuehuPet-Setup\，
    # 并把目录里 exe 名字保持 XinyuehuPet-Setup.exe
    src_dir = os.path.join(BUILD, "setup_src")
    shutil.rmtree(src_dir, ignore_errors=True)
    os.makedirs(src_dir, exist_ok=True)
    open(os.path.join(src_dir, "setup_app.py"), "w", encoding="utf-8").write(INSTALLER_PY)
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "app", "pylib_qt") + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
           "--name", "XinyuehuPet-Setup",
           "--distpath", os.path.join(DIST, "_setup_out"), "--workpath", os.path.join(BUILD, "setup_build"),
           "--specpath", BUILD,
           "--paths", os.path.join(ROOT, "app", "pylib_qt"),
           "--icon", os.path.join(ROOT, "app", "assets", "icon.ico"),
           "--hidden-import", "PySide6.QtCore",
           "--hidden-import", "PySide6.QtGui",
           "--hidden-import", "PySide6.QtWidgets",
           "--exclude-module", "PySide6.QtWebEngineCore",
           os.path.join(src_dir, "setup_app.py")]
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        sys.exit(r.returncode)
    produced = os.path.join(DIST, "_setup_out", "XinyuehuPet-Setup")
    if os.path.isdir(SETUP_DIR):
        shutil.rmtree(SETUP_DIR, ignore_errors=True)
    shutil.move(produced, SETUP_DIR)
    shutil.rmtree(os.path.join(DIST, "_setup_out"), ignore_errors=True)
    # 把 zip 也放一份进安装器目录，方便单独拷贝
    shutil.copy2(ZIP_PATH, os.path.join(SETUP_DIR, ZIP_NAME))
    print("setup dir:", SETUP_DIR, round(sum(os.path.getsize(os.path.join(a, f)) for a, _, fs in os.walk(SETUP_DIR) for f in fs) / 1048576, 1), "MB", flush=True)


def build_setup_zip():
    """把安装器目录打成 zip，便于上传 Git 发布且方便下载。"""
    out = os.path.join(DIST, "XinyuehuPet-Setup.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(SETUP_DIR):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.join("XinyuehuPet-Setup", os.path.relpath(p, SETUP_DIR)))
    print("setup zip:", out, round(os.path.getsize(out) / 1048576, 1), "MB", flush=True)


def main():
    if not os.path.exists(os.path.join(PAYLOAD, "XinyuehuPet.exe")):
        sys.exit("先运行 build_tool\\build.py 生成 dist\\XinyuehuPet")
    for old in list(os.listdir(DIST)):
        if old.startswith("XinyuehuPet-Setup"):
            p = os.path.join(DIST, old)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
        if old == ZIP_NAME:
            os.remove(os.path.join(DIST, old))
    build_payload_zip()
    build_setup()
    build_setup_zip()


if __name__ == "__main__":
    main()
