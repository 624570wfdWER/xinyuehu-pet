# -*- coding: utf-8 -*-
"""生成 README 预览图：把桌宠渲染结果（透明）合成到桌面风格渐变背景上。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "app", "assets", "preview.png")
QT = os.environ.get("XINYUE_QT_LIB") or os.path.join(ROOT, "app", "pylib_qt")
if QT not in sys.path:
    sys.path.insert(0, QT)


def main():
    from PySide6 import QtCore, QtGui, QtWidgets
    app = QtWidgets.QApplication(sys.argv)
    pm = QtGui.QPixmap(os.path.join(ROOT, "app", "assets", "pet_preview_raw.png"))
    if pm.isNull():
        print("缺少 pet_preview_raw.png")
        return 1
    w, h = 640, 960
    canvas = QtGui.QPixmap(w, h)
    p = QtGui.QPainter(canvas)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    g = QtGui.QLinearGradient(0, 0, w, h)
    g.setColorAt(0.0, QtGui.QColor("#1b1020"))
    g.setColorAt(0.45, QtGui.QColor("#2a141d"))
    g.setColorAt(1.0, QtGui.QColor("#120b14"))
    p.fillRect(0, 0, w, h, g)
    # 背景装饰
    glow = QtGui.QRadialGradient(w * 0.5, h * 0.45, w * 0.55)
    glow.setColorAt(0.0, QtGui.QColor(255, 226, 170, 52))
    glow.setColorAt(1.0, QtGui.QColor(255, 226, 170, 0))
    p.setPen(QtCore.Qt.NoPen); p.setBrush(glow)
    p.drawEllipse(QtCore.QPointF(w * 0.5, h * 0.45), w * 0.62, h * 0.6)
    # 月轮
    pen = QtGui.QPen(QtGui.QColor(226, 183, 106, 70)); pen.setWidthF(1.3)
    p.setPen(pen); p.setBrush(QtCore.Qt.NoBrush)
    p.drawEllipse(QtCore.QPointF(w * 0.5, h * 0.46), w * 0.40, w * 0.40)
    pen.setStyle(QtCore.Qt.DashLine); p.setPen(pen)
    p.drawEllipse(QtCore.QPointF(w * 0.5, h * 0.46), w * 0.455, w * 0.455)
    # 桌宠（按窗口宽高比缩放，铺满画布宽度）
    k = min(w / pm.width(), (h - 40) / pm.height())
    scaled = pm.scaled(int(pm.width() * k), int(pm.height() * k), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
    p.drawPixmap(int((w - scaled.width()) / 2), int((h - scaled.height()) / 2) + 16, scaled)
    # 标题
    f = QtGui.QFont("Microsoft YaHei UI", 10); p.setFont(f)
    p.setPen(QtGui.QColor(244, 220, 166))
    p.drawText(QtCore.QRect(0, 14, w, 24), QtCore.Qt.AlignHCenter, "鸣潮 · 心月狐桌面宠物")
    p.end()
    canvas.save(OUT)
    print("saved", OUT, canvas.size())
    return 0


if __name__ == "__main__":
    sys.exit(main())
