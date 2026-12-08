# -*- coding: utf-8 -*-
"""生成 NF Studio 配套图标：深色圆角底 + 纸张 + 印章圆环 + NF 字标。

与旧图标的关系：沿用「纸张 + 红色印章」的语义，但换成 NF Studio 的深灰底
（对应界面主色 INK #2C3138），红色只作点缀，这样在浅色和深色任务栏上都立得住。
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.dirname(os.path.abspath(__file__))
S = 1024          # 先画大图再降采样，边缘才干净

INK = (44, 49, 56, 255)      # 主色，与界面 T.INK 一致
INK_D = (30, 34, 40, 255)    # 底渐变深端
PAPER = (245, 247, 250, 255)
RED = (214, 58, 52, 255)     # 印章红


def rr(d, box, r, fill):
    d.rounded_rectangle(box, radius=r, fill=fill)


def draw_base() -> Image.Image:
    """深色圆角底 + 竖向渐变（上浅下深，逐行插值，不能有硬接缝）。"""
    grad = Image.new("RGB", (1, S))
    for y in range(S):
        t = y / max(1, S - 1)
        grad.putpixel((0, y), tuple(
            int(INK[i] + (INK_D[i] - INK[i]) * t) for i in range(3)))
    base = grad.resize((S, S), Image.BILINEAR).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    pad = int(S * 0.045)
    md.rounded_rectangle((pad, pad, S - pad, S - pad), radius=int(S * 0.22), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(base, (0, 0), mask)
    return img


def draw_page(d) -> None:
    """纸张：右下角折角，给印章留出位置。"""
    x0, y0 = int(S * 0.205), int(S * 0.155)
    x1, y1 = int(S * 0.735), int(S * 0.80)
    fold = int(S * 0.14)
    # 主体（右下角切掉一块）
    d.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)],
              fill=PAPER)
    # 折角
    d.polygon([(x1 - fold, y0), (x1, y0 + fold), (x1 - fold, y0 + fold)],
              fill=(206, 213, 224, 255))
    # 纸上的文字行（三条，长度递减）
    lx = x0 + int(S * 0.055)
    ly = y0 + int(S * 0.115)
    lh = int(S * 0.030)
    gap = int(S * 0.068)
    for i, wf in enumerate((0.29, 0.25, 0.185)):
        d.rounded_rectangle((lx, ly + i * gap, lx + int(S * wf), ly + i * gap + lh),
                            radius=lh // 2, fill=(176, 186, 200, 255))


def draw_seal(d) -> None:
    """印章：红色圆环 + 内圈细环 + 中间星，压在纸张右下角。"""
    cx, cy = int(S * 0.706), int(S * 0.638)
    R = int(S * 0.138)
    ring = max(3, int(S * 0.026))
    # 白色描边让印章从纸上"浮"出来
    d.ellipse((cx - R - ring, cy - R - ring, cx + R + ring, cy + R + ring),
              fill=PAPER)
    d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=RED)
    d.ellipse((cx - R + ring, cy - R + ring, cx + R - ring, cy + R - ring),
              fill=PAPER)
    d.ellipse((cx - R + ring + 3, cy - R + ring + 3,
               cx + R - ring - 3, cy + R - ring - 3), outline=RED,
              width=max(2, int(S * 0.010)))
    # 五角星
    import math
    star = []
    r_out = int(R * 0.56)
    r_in = int(r_out * 0.42)
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = r_out if i % 2 == 0 else r_in
        star.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    d.polygon(star, fill=RED)


def draw_badge(d) -> None:
    """左下角 NF 字标：深色圆角块压住纸张左边缘，一眼认出是 NF 家。"""
    x0, y0 = int(S * 0.150), int(S * 0.755)
    x1, y1 = int(S * 0.330), int(S * 0.900)
    rr(d, (x0, y0, x1, y1), int(S * 0.05), INK)
    try:
        f = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", int(S * 0.115))
    except Exception:
        f = ImageFont.load_default()
    txt = "NF"
    bb = d.textbbox((0, 0), txt, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    d.text(((x0 + x1 - tw) / 2 - bb[0], (y0 + y1 - th) / 2 - bb[1]), txt,
           font=f, fill=PAPER)


def build() -> str:
    img = draw_base()
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    draw_page(d)
    draw_seal(d)
    draw_badge(d)
    img = Image.alpha_composite(img, layer)

    ico = os.path.join(OUT, "NF Studio 图标.ico")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(ico, format="ICO", sizes=sizes)
    img.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "NF Studio 图标.png"))
    return ico


if __name__ == "__main__":
    p = build()
    print("ICO", p, "%.1f KB" % (os.path.getsize(p) / 1024))
