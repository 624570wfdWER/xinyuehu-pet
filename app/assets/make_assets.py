# -*- coding: utf-8 -*-
"""心月狐 桌宠素材生成：从用户原始头像切出立绘、悬浮层、图标。"""
import os
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "xinyuehu-source.png")   # 用户原图 (JPEG 实为 .png 后缀)
im = Image.open(SRC).convert("RGBA")
W, H = im.size
print("source", im.size)

def rounded_alpha(img, radius, feather=10):
    """圆角裁切并轻微羽化边缘。"""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    if feather:
        mask = mask.filter(ImageFilter.GaussianBlur(feather))
    out = img.copy()
    out.putalpha(mask)
    return out

def fit(img, max_h, name):
    w, h = img.size
    nh = max_h
    nw = max(1, round(w * max_h / h))
    res = img.resize((nw, nh), Image.LANCZOS)
    res.save(os.path.join(HERE, name))
    print(name, res.size)
    return res

# 主立绘：完整原图（保留人物与构图），缩到 560 宽以降低内存占用
base = im.resize((560, round(560 * H / W)), Image.LANCZOS)
base.save(os.path.join(HERE, "xinyuehu-full.png"))
print("xinyuehu-full.png", base.size)

# 图标：取脸部（红瞳、浅笑、白金头饰），裁成正方形
head = im.crop((400, 380, 1060, 1040)).convert("RGB")
head = ImageEnhance.Contrast(head).enhance(1.03)
head = rounded_alpha(head.convert("RGBA"), radius=150, feather=0)
icon_sizes = [256, 128, 64, 48, 32, 16]
head.save(os.path.join(HERE, "xinyuehu-head.png"))
head.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "icon.png"))
head.save(os.path.join(HERE, "icon.ico"), format="ICO", sizes=[(s, s) for s in icon_sizes])
print("icon ok")

# 悬浮层：纯色纹章（月纹 + 狐耳剪影），用于气泡/徽标
badge = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
d = ImageDraw.Draw(badge)
d.ellipse([8, 8, 120, 120], fill=(20, 8, 12, 235), outline=(201, 162, 78, 255), width=3)
# 月牙
d.ellipse([34, 30, 98, 94], fill=(214, 170, 96, 255))
d.ellipse([50, 20, 110, 88], fill=(20, 8, 12, 235))
badge.save(os.path.join(HERE, "badge.png"))
print("assets done")
