# -*- coding: utf-8 -*-
"""
NF Graphic · 基础层
设计令牌 / 矢量图标 / 控件套件 / 业务引擎桥
所有业务算法复用 nf_engine（由 NF Graphic v8 源码复制而来），本文件只负责界面。
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys

from PIL import Image
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
    QVBoxLayout, QWidget,
)
# ---------------------------------------------------------------- 引擎装载
_ENGINE = None


def engine():
    """按路径装载业务引擎模块（打包后为 _internal 内的 nf_engine.py）。"""
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [
        os.path.join(here, "nf_engine.py"),
        os.path.join(getattr(sys, "_MEIPASS", here), "nf_engine.py"),
    ]
    path = next((p for p in cands if os.path.isfile(p)), None)
    if path is None:
        raise RuntimeError("找不到业务引擎 nf_engine.py")
    spec = importlib.util.spec_from_file_location("nf_engine", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["nf_engine"] = mod
    spec.loader.exec_module(mod)
    # 开发期：模型放在工程根目录时也能被找到（发布后模型随包在 _internal）
    try:
        root = os.path.abspath(os.path.join(here, os.pardir))
        _orig = mod._idp_model_dirs

        def _dirs():
            ds = list(_orig())
            for d in (root, os.path.join(root, "models")):
                if os.path.isdir(d) and d not in ds:
                    ds.append(d)
            return ds

        mod._idp_model_dirs = _dirs
    except Exception:
        pass
    _ENGINE = mod
    return mod


# ---------------------------------------------------------------- 设计令牌
class T:
    """浅色白灰黑设计令牌（与 Ardot 设计稿一致）。"""

    RAIL = "#FFFFFF"
    RAIL_BORDER = "#E1E6EC"
    APP_BG = "#E9EDF2"
    SURFACE = "#FFFFFF"
    SURFACE_2 = "#F7F9FB"
    SURFACE_3 = "#F3F5F8"
    SURFACE_4 = "#EEF1F5"

    BORDER = "#E1E6EC"
    BORDER_2 = "#D8DEE6"
    BORDER_STRONG = "#C6CFD9"

    TEXT = "#1F2329"
    TEXT_2 = "#2E343C"     # 与 INK 刻意错开 1 档，换肤时按色值反查才不会串
    TEXT_SUB = "#5F6874"
    TEXT_HINT = "#8B949F"
    TEXT_FAINT = "#A8B2BD"

    INK = "#2C3138"        # 主按钮 / 选中态（主题色）
    INK_HOVER = "#3A424C"
    INK_PRESS = "#23282E"
    INK_FG = "#FFFFFF"

    CANVAS = "#E9EDF2"
    CANVAS_EMPTY = "#DFE5EC"
    PAPER = "#FFFFFF"
    PAPER_SHADOW = "rgba(24, 34, 48, 0.16)"

    OK = "#2E7D57"
    WARN = "#A8701B"
    DANGER = "#B4453C"

    R_CTRL = 6
    R_CARD = 8
    R_RAIL = 8

    RAIL_W = 56
    BAR_H = 64
    STATUS_H = 36
    INSPECT_W = 384
    CTRL_H = 27
    # 画布下方翻页条 / 检查器底部导出区统一高度：
    # 两者都钉在窗口底边，只有等高，横贯窗口的那条分隔线才对得平。
    FOOT_H = 56
    HEAD_H = 44


FONT_UI = "Microsoft YaHei UI"
FONT_NUM = "Consolas"


def f(size: int, weight: int = 400, family: str = FONT_UI) -> QFont:
    ft = QFont(family)
    ft.setPixelSize(size)
    ft.setWeight(QFont.Weight(weight))
    return ft


def c(hex_color: str, alpha: float = 1.0) -> QColor:
    col = QColor(hex_color)
    if alpha < 1.0:
        col.setAlphaF(alpha)
    return col


# ---------------------------------------------------------------- 主题 / 换肤
def _rgb(h: str):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(r: float, g: float, b: float) -> str:
    def q(v):
        return max(0, min(255, int(round(v))))
    return "#%02X%02X%02X" % (q(r), q(g), q(b))


def _mix(a: str, b: str, k: float) -> str:
    """把 b 按比例 k(0~1) 混进 a —— 用于把主题色淡淡渗进中性底。"""
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    return _hex(ar + (br - ar) * k, ag + (bg - ag) * k, ab + (bb - ab) * k)


def _lum(h: str) -> float:
    def f(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _contrast(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# 参与换肤的令牌（RAIL_FG 之外的几何量、状态色不随主题走）
_TOKENS = (
    "RAIL", "RAIL_BORDER", "APP_BG", "SURFACE", "SURFACE_2", "SURFACE_3", "SURFACE_4",
    "BORDER", "BORDER_2", "BORDER_STRONG", "TEXT", "TEXT_2", "TEXT_SUB", "TEXT_HINT",
    "TEXT_FAINT", "INK", "INK_HOVER", "INK_PRESS", "INK_FG", "CANVAS", "CANVAS_EMPTY",
    "PAPER",
)

# 中性底：冷灰（带一点蓝调，设计稿原色）/ 标准（纯中性灰）
_COOL = {k: getattr(T, k) for k in _TOKENS}
_STD = dict(
    _COOL,
    APP_BG="#F0F1F2", CANVAS="#F0F1F2", CANVAS_EMPTY="#E6E7E8",
    RAIL_BORDER="#E4E5E6", BORDER="#E4E5E6", BORDER_2="#DCDDDE",
    BORDER_STRONG="#C9CACA", SURFACE_2="#F8F8F8", SURFACE_3="#F4F4F4",
    SURFACE_4="#EFEFEF", TEXT="#1E1E1E", TEXT_2="#2E2E2E", TEXT_SUB="#616161",
    TEXT_HINT="#8C8C8C", TEXT_FAINT="#ABABAB",
    INK="#1C1C1C", INK_HOVER="#333333", INK_PRESS="#111111",
)


def _brand(base: dict, accent: str) -> dict:
    """品牌色主题：主色铺到按钮/选中态，中性底轻轻带一点同色。"""
    p = dict(base)
    light = _lum(accent) > 0.42
    p["INK"] = accent
    p["INK_HOVER"] = _mix(accent, "#000000" if light else "#FFFFFF", 0.12)
    p["INK_PRESS"] = _mix(accent, "#000000", 0.20)
    # 浅色主色（苏宁黄）白字看不清，改深棕字
    p["INK_FG"] = "#FFFFFF" if _contrast(accent, "#FFFFFF") >= 2.4 else "#33240A"
    p["APP_BG"] = _mix(base["APP_BG"], accent, 0.035)
    p["CANVAS"] = p["APP_BG"]
    p["CANVAS_EMPTY"] = _mix(base["CANVAS_EMPTY"], accent, 0.05)
    p["RAIL_BORDER"] = _mix(base["RAIL_BORDER"], accent, 0.09)
    p["BORDER"] = p["RAIL_BORDER"]
    p["BORDER_2"] = _mix(base["BORDER_2"], accent, 0.08)
    p["BORDER_STRONG"] = _mix(base["BORDER_STRONG"], accent, 0.09)
    p["SURFACE_2"] = _mix(base["SURFACE_2"], accent, 0.03)
    p["SURFACE_3"] = _mix(base["SURFACE_3"], accent, 0.03)
    p["SURFACE_4"] = _mix(base["SURFACE_4"], accent, 0.05)
    p["TEXT_2"] = _mix(base["TEXT_2"], accent, 0.05)
    return p


THEMES = [
    {"id": "cool", "name": "浅色·冷灰", "accent": _COOL["INK"], "palette": dict(_COOL)},
    {"id": "std", "name": "浅色·标准", "accent": _STD["INK"], "palette": dict(_STD)},
    {"id": "jd", "name": "京东红", "accent": "#E1251B", "palette": _brand(_COOL, "#E1251B")},
    {"id": "bili", "name": "哔哩哔哩粉", "accent": "#FB7299", "palette": _brand(_COOL, "#FB7299")},
    {"id": "taobao", "name": "淘宝橙", "accent": "#FF5000", "palette": _brand(_COOL, "#FF5000")},
    {"id": "tmall", "name": "天猫红", "accent": "#FF0036", "palette": _brand(_COOL, "#FF0036")},
    {"id": "suning", "name": "苏宁黄", "accent": "#FFA000", "palette": _brand(_COOL, "#FFA000")},
    {"id": "zhihu", "name": "知乎蓝", "accent": "#0084FF", "palette": _brand(_COOL, "#0084FF")},
]

_THEME_IDX = 0


class _ThemeBus(QObject):
    """换肤广播：控件听到就 update()，页面听到就处理自己烘焙的位图。"""

    changed = Signal(int)


theme_bus = _ThemeBus()


def theme_index() -> int:
    return _THEME_IDX


def theme() -> dict:
    return THEMES[_THEME_IDX]


def theme_names():
    return [t["name"] for t in THEMES]


def theme_name(i: int = None) -> str:
    return THEMES[_THEME_IDX if i is None else i]["name"]


_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}")


def _patch_map(old: dict, new: dict) -> dict:
    """旧色值 → 新色值。同一个旧色值被两个令牌指向不同新色值时就放弃替换
    （例如 #FFFFFF 既是卡片底色又是白字：苏宁黄要把白字改深棕，
      但卡片底色必须保持纯白，此时整条 #FFFFFF 都不动）。"""
    targets = {}
    for k, ov in old.items():
        if not ov:
            continue
        o = ov.upper()
        targets.setdefault(o, set()).add((new.get(k) or ov).upper())
    m = {}
    for o, ns in targets.items():
        if len(ns) == 1:
            n = next(iter(ns))
            if n != o:
                m[o] = n
    return m


def _repaint_styles(m: dict):
    """把已落地在 setStyleSheet 里的色值按映射就地改写。"""
    if not m:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
        except Exception:
            continue
        if not ss or "#" not in ss:
            continue
        ns = _HEX_RE.sub(lambda mt: m.get(mt.group(0).upper(), mt.group(0)), ss)
        if ns != ss:
            w.setStyleSheet(ns)


def apply_theme(idx: int, repaint: bool = True):
    """切换主题：改令牌 → 重写已落地样式 → 广播（各控件自绘部分随即 update）。"""
    global _THEME_IDX
    _THEME_IDX = int(idx) % len(THEMES)
    pal = THEMES[_THEME_IDX]["palette"]
    old = {k: getattr(T, k) for k in _TOKENS}
    for k in _TOKENS:
        if k in pal:
            setattr(T, k, pal[k])
    if repaint:
        _repaint_styles(_patch_map(old, pal))
        app = QApplication.instance()
        if app is not None:
            for w in app.allWidgets():
                w.update()
        theme_bus.changed.emit(_THEME_IDX)
    return _THEME_IDX


def next_theme() -> int:
    return apply_theme(_THEME_IDX + 1)


# ---------------------------------------------------------------- 主题记忆
def ui_config_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "NF Graphic")
    old = os.path.join(base, "NF Studio")
    # 从 NF Studio 改名为 NF Graphic：把旧目录里的设置搬过来，用户主题选择不丢
    if not os.path.isdir(d) and os.path.isdir(old):
        try:
            os.makedirs(d, exist_ok=True)
            src = os.path.join(old, "ui.json")
            if os.path.isfile(src):
                import shutil
                shutil.copy2(src, os.path.join(d, "ui.json"))
        except Exception:
            pass
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        return os.path.join(os.path.expanduser("~"), "nfstudio-ui.json")
    return os.path.join(d, "ui.json")


DEFAULT_THEME_ID = "cool"   # 出厂主题：浅色·冷灰


def load_theme_id() -> str:
    try:
        with open(ui_config_path(), "r", encoding="utf-8") as fh:
            return json.load(fh).get("theme", DEFAULT_THEME_ID)
    except Exception:
        return DEFAULT_THEME_ID

def save_theme_id(tid: str):
    try:
        p = ui_config_path()
        data = {}
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception:
                data = {}
        data["theme"] = tid
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass


def theme_index_of(tid: str) -> int:
    for i, t in enumerate(THEMES):
        if t["id"] == tid:
            return i
    return 0


def reset_ui_config():
    """「重置软件」用：删除界面记忆文件，下次启动回到出厂主题与默认设置。"""
    try:
        p = ui_config_path()
        if os.path.isfile(p):
            os.remove(p)
    except Exception:
        pass



# ---------------------------------------------------------------- 图像转换
def pil_to_pix(img: Image.Image) -> QPixmap:
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


def pix_rounded(pix: QPixmap, radius: int) -> QPixmap:
    if pix.isNull():
        return pix
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pix.width(), pix.height()), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pix)
    p.end()
    return out


# ---------------------------------------------------------------- 矢量图标
def draw_icon(p: QPainter, name: str, box: QRectF, color: QColor, width: float = 1.6):
    """20px 网格、1.6px 描边、圆头圆角线性图标。"""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    x, y, w, h = box.x(), box.y(), box.width(), box.height()
    sx, sy = w / 20.0, h / 20.0

    def X(v):
        return x + v * sx

    def Y(v):
        return y + v * sy

    if name == "stamp":
        p.drawRoundedRect(QRectF(X(3), Y(11), 14 * sx, 6 * sy), 1.6 * sx, 1.6 * sy)
        p.drawEllipse(QRectF(X(7.4), Y(6.2), 5.2 * sx, 5.2 * sy))
        p.drawLine(QPointF(X(10), Y(3)), QPointF(X(10), Y(6.2)))
        p.drawLine(QPointF(X(6.4), Y(17)), QPointF(X(6.4), Y(19)))
        p.drawLine(QPointF(X(13.6), Y(17)), QPointF(X(13.6), Y(19)))
    elif name == "saddle":
        p.drawRoundedRect(QRectF(X(2.5), Y(4), 15 * sx, 12 * sy), 1.6 * sx, 1.6 * sy)
        p.drawLine(QPointF(X(10), Y(4)), QPointF(X(10), Y(16)))
        p.drawLine(QPointF(X(5.5), Y(7.4)), QPointF(X(8), Y(7.4)))
        p.drawLine(QPointF(X(12), Y(7.4)), QPointF(X(14.5), Y(7.4)))
        p.drawLine(QPointF(X(5.5), Y(10.4)), QPointF(X(8), Y(10.4)))
        p.drawLine(QPointF(X(12), Y(10.4)), QPointF(X(14.5), Y(10.4)))
    elif name == "split":
        p.drawRoundedRect(QRectF(X(2.5), Y(2.5), 15 * sx, 15 * sy), 1.6 * sx, 1.6 * sy)
        pen2 = QPen(color, width * 0.9)
        pen2.setStyle(Qt.PenStyle.DashLine)
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.drawLine(QPointF(X(10), Y(3.2)), QPointF(X(10), Y(16.8)))
        p.setPen(pen)
        p.drawLine(QPointF(X(5.2), Y(6.6)), QPointF(X(7.6), Y(6.6)))
        p.drawLine(QPointF(X(12.4), Y(6.6)), QPointF(X(14.8), Y(6.6)))
        p.drawLine(QPointF(X(12.4), Y(10)), QPointF(X(14.8), Y(10)))
        p.drawLine(QPointF(X(5.2), Y(10)), QPointF(X(7.6), Y(10)))
    elif name == "seal":
        p.drawEllipse(QRectF(X(2.6), Y(2.6), 14.8 * sx, 14.8 * sy))
        p.drawEllipse(QRectF(X(7.2), Y(7.2), 5.6 * sx, 5.6 * sy))
    elif name == "qr":
        for cx0, cy0 in ((3, 3), (12, 3), (3, 12)):
            p.drawRoundedRect(QRectF(X(cx0), Y(cy0), 5 * sx, 5 * sy), 1.0 * sx, 1.0 * sy)
            p.drawPoint(QPointF(X(cx0 + 2.5), Y(cy0 + 2.5)))
        p.drawLine(QPointF(X(12.4), Y(12.4)), QPointF(X(17), Y(12.4)))
        p.drawLine(QPointF(X(12.4), Y(15)), QPointF(X(12.4), Y(17)))
        p.drawLine(QPointF(X(15), Y(14.4)), QPointF(X(17), Y(14.4)))
        p.drawLine(QPointF(X(17), Y(14.4)), QPointF(X(17), Y(17)))
    elif name == "idcard":
        p.drawRoundedRect(QRectF(X(2.4), Y(4.6), 15.2 * sx, 10.8 * sy), 1.8 * sx, 1.8 * sy)
        p.drawEllipse(QRectF(X(5.2), Y(8.2), 3.6 * sx, 3.6 * sy))
        p.drawLine(QPointF(X(11), Y(8.6)), QPointF(X(15), Y(8.6)))
        p.drawLine(QPointF(X(11), Y(11.4)), QPointF(X(15), Y(11.4)))
    elif name == "portrait":
        p.drawRoundedRect(QRectF(X(3.2), Y(2.6), 13.6 * sx, 14.8 * sy), 2.0 * sx, 2.0 * sy)
        p.drawEllipse(QRectF(X(7.6), Y(6), 4.8 * sx, 4.8 * sy))
        path = QPainterPath()
        path.moveTo(QPointF(X(5.4), Y(16)))
        path.cubicTo(QPointF(X(6.2), Y(12.2)), QPointF(X(8.2), Y(11.4)), QPointF(X(10), Y(11.4)))
        path.cubicTo(QPointF(X(11.8), Y(11.4)), QPointF(X(13.8), Y(12.2)), QPointF(X(14.6), Y(16)))
        p.drawPath(path)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(QPointF(X(2.6), Y(6.2)))
        path.lineTo(QPointF(X(7.8), Y(6.2)))
        path.lineTo(QPointF(X(9.2), Y(4.4)))
        path.lineTo(QPointF(X(17.4), Y(4.4)))
        path.lineTo(QPointF(X(17.4), Y(16)))
        path.lineTo(QPointF(X(2.6), Y(16)))
        path.closeSubpath()
        p.drawPath(path)
    elif name == "export":
        p.drawLine(QPointF(X(10), Y(13)), QPointF(X(10), Y(3.4)))
        p.drawLine(QPointF(X(6.6), Y(6.6)), QPointF(X(10), Y(3.2)))
        p.drawLine(QPointF(X(13.4), Y(6.6)), QPointF(X(10), Y(3.2)))
        p.drawLine(QPointF(X(3.4), Y(12.4)), QPointF(X(3.4), Y(16.6)))
        p.drawLine(QPointF(X(3.4), Y(16.6)), QPointF(X(16.6), Y(16.6)))
        p.drawLine(QPointF(X(16.6), Y(16.6)), QPointF(X(16.6), Y(12.4)))
    elif name == "plus":
        p.drawLine(QPointF(X(10), Y(4.6)), QPointF(X(10), Y(15.4)))
        p.drawLine(QPointF(X(4.6), Y(10)), QPointF(X(15.4), Y(10)))
    elif name == "minus":
        p.drawLine(QPointF(X(4.6), Y(10)), QPointF(X(15.4), Y(10)))
    elif name == "close":
        p.drawLine(QPointF(X(5.4), Y(5.4)), QPointF(X(14.6), Y(14.6)))
        p.drawLine(QPointF(X(14.6), Y(5.4)), QPointF(X(5.4), Y(14.6)))
    elif name == "chevron_left":
        p.drawLine(QPointF(X(12.4), Y(4.8)), QPointF(X(7.4), Y(10)))
        p.drawLine(QPointF(X(7.4), Y(10)), QPointF(X(12.4), Y(15.2)))
    elif name == "chevron_down":
        p.drawLine(QPointF(X(5.2), Y(7.6)), QPointF(X(10), Y(12.4)))
        p.drawLine(QPointF(X(10), Y(12.4)), QPointF(X(14.8), Y(7.6)))
    elif name == "chevron_up":
        p.drawLine(QPointF(X(5.2), Y(12.4)), QPointF(X(10), Y(7.6)))
        p.drawLine(QPointF(X(10), Y(7.6)), QPointF(X(14.8), Y(12.4)))
    elif name == "chevron_right":
        p.drawLine(QPointF(X(7.6), Y(4.8)), QPointF(X(12.6), Y(10)))
        p.drawLine(QPointF(X(12.6), Y(10)), QPointF(X(7.6), Y(15.2)))
    elif name == "first":
        p.drawLine(QPointF(X(5), Y(4.8)), QPointF(X(5), Y(15.2)))
        p.drawLine(QPointF(X(14.4), Y(4.8)), QPointF(X(9.2), Y(10)))
        p.drawLine(QPointF(X(9.2), Y(10)), QPointF(X(14.4), Y(15.2)))
    elif name == "last":
        p.drawLine(QPointF(X(15), Y(4.8)), QPointF(X(15), Y(15.2)))
        p.drawLine(QPointF(X(5.6), Y(4.8)), QPointF(X(10.8), Y(10)))
        p.drawLine(QPointF(X(10.8), Y(10)), QPointF(X(5.6), Y(15.2)))
    elif name == "image":
        p.drawRoundedRect(QRectF(X(2.8), Y(3.6), 14.4 * sx, 12.8 * sy), 1.8 * sx, 1.8 * sy)
        p.drawEllipse(QRectF(X(6.2), Y(6.6), 2.6 * sx, 2.6 * sy))
        path = QPainterPath()
        path.moveTo(QPointF(X(4.4), Y(15.4)))
        path.lineTo(QPointF(X(9.4), Y(10.6)))
        path.lineTo(QPointF(X(13), Y(13.8)))
        path.lineTo(QPointF(X(15.2), Y(11.8)))
        p.drawPath(path)
    elif name == "play":
        # 实心三角：用于「开始处理」这类执行动作，区别于导出的箭头
        path = QPainterPath()
        path.moveTo(QPointF(X(7.0), Y(4.6)))
        path.lineTo(QPointF(X(16.0), Y(10.0)))
        path.lineTo(QPointF(X(7.0), Y(15.4)))
        path.closeSubpath()
        p.fillPath(path, QBrush(color))
    elif name == "theme":
        # 主题：半明半暗的圆，一眼看出「换肤」
        p.drawEllipse(QRectF(X(3.2), Y(3.2), 13.6 * sx, 13.6 * sy))
        path = QPainterPath()
        path.moveTo(QPointF(X(10), Y(3.2)))
        path.arcTo(QRectF(X(3.2), Y(3.2), 13.6 * sx, 13.6 * sy), 90, -180)
        path.closeSubpath()
        p.fillPath(path, QBrush(color))
    elif name == "help":
        # 圆圈问号：功能介绍
        p.drawEllipse(QRectF(X(2.8), Y(2.8), 14.4 * sx, 14.4 * sy))
        path = QPainterPath()
        path.moveTo(QPointF(X(7.9), Y(8.1)))
        path.arcTo(QRectF(X(7.3), Y(5.4), 5.4 * sx, 5.4 * sy), 165, -250)
        p.drawPath(path)
        p.drawPoint(QPointF(X(10), Y(13.9)))
    elif name == "update":
        # 圆圈 + 中心向下箭头：19px 下最清楚的「下载/更新」语义
        p.drawEllipse(QRectF(X(2.6), Y(2.6), 14.8 * sx, 14.8 * sy))
        p.drawLine(QPointF(X(10), Y(6.4)), QPointF(X(10), Y(13.2)))
        p.drawLine(QPointF(X(7.4), Y(10.6)), QPointF(X(10), Y(13.2)))
        p.drawLine(QPointF(X(12.6), Y(10.6)), QPointF(X(10), Y(13.2)))
    elif name == "reset":
        # 环形箭头：重置软件
        path = QPainterPath()
        path.arcMoveTo(QRectF(X(3.2), Y(3.2), 13.6 * sx, 13.6 * sy), 70)
        path.arcTo(QRectF(X(3.2), Y(3.2), 13.6 * sx, 13.6 * sy), 70, -290)
        p.drawPath(path)
        p.drawLine(QPointF(X(13.2), Y(3.0)), QPointF(X(14.1), Y(6.6)))
        p.drawLine(QPointF(X(14.1), Y(6.6)), QPointF(X(10.6), Y(6.0)))
    p.restore()


def icon_pix(name: str, size: int, color: str, width: float = 1.6) -> QPixmap:
    dpr = 2.0
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    draw_icon(p, name, QRectF(0, 0, size, size), c(color), width)
    p.end()
    return pix


# ---------------------------------------------------------------- 控件套件
def style_box(widget, decl: str, name: str = ""):
    """把样式限定到控件自身。

    Qt 的坑：给容器 setStyleSheet("...border-left:1px...") 时，没有选择器的
    声明会下发给所有子控件，于是每个 QLabel 都长出一条竖线、文字被顶偏。
    这里自动加 objectName 选择器，把声明锁在容器本身。
    """
    nm = name or widget.objectName()
    if not nm:
        nm = "sb_%x" % id(widget)
        widget.setObjectName(nm)
    if "background" in decl:
        # 普通 QWidget 默认不绘制样式表背景，必须显式打开
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.setStyleSheet("#%s{%s}" % (nm, decl))
    return widget


class Card(QFrame):
    """白色圆角分组卡：标题行 + 内容区。"""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setStyleSheet(
            "QFrame#Card{background:%s;border:1px solid %s;border-radius:%dpx;}"
            % (T.SURFACE, T.BORDER, T.R_CARD)
        )
        self._v = QVBoxLayout(self)
        self._v.setContentsMargins(12, 9, 12, 10)
        self._v.setSpacing(7)
        self.title_label = None
        if title:
            self.title_label = QLabel(title)
            self.title_label.setFont(f(13, 600))
            self.title_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
            self._v.addWidget(self.title_label)
            line = QFrame()
            line.setFixedHeight(1)
            line.setStyleSheet("background:%s;border:none;" % T.BORDER)
            self._v.addWidget(line)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(5)
        self._v.addLayout(self.body)

    def add(self, w, stretch: int = 0):
        """往卡片正文追加控件。stretch>0 时该控件吃掉卡片剩余高度。"""
        self.body.addWidget(w, stretch)
        return w



class Section(QFrame):
    """可折叠分区卡：折叠箭头 + 标题 + 右侧摘要。"""

    def __init__(self, title: str, summary: str = "", expanded: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("Section")
        self.setStyleSheet(
            "QFrame#Section{background:%s;border:1px solid %s;border-radius:%dpx;}"
            % (T.SURFACE, T.BORDER, T.R_CARD)
        )
        self._expanded = expanded
        self._hover = False
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 0, 12, 0)
        v.setSpacing(0)

        self.head = QWidget()
        self.head.setStyleSheet("background:transparent;")
        self.head.setFixedHeight(38)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self.head)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.chev = QLabel()
        self.chev.setFixedSize(12, 12)
        self.chev.setStyleSheet("background:transparent;")
        self.chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        h.addWidget(self.chev)
        self.title_label = QLabel(title)
        self.title_label.setFont(f(13, 600))
        self.title_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        # 标题可压缩：窄宽度下省略号，别把整栏 minimumSizeHint 顶宽（会产生横向滚动条）
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                       QSizePolicy.Policy.Preferred)
        self.title_label.setMinimumWidth(0)
        h.addWidget(self.title_label)
        h.addStretch(1)
        self.summary_label = QLabel(summary)
        self.summary_label.setFont(f(11))
        self.summary_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        self.summary_label.setMinimumWidth(0)
        self.summary_label.setMaximumWidth(96)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                         QSizePolicy.Policy.Preferred)
        self.summary_label.setAlignment(
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self.summary_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        h.addWidget(self.summary_label)
        v.addWidget(self.head)

        self._body_wrap = QWidget()
        self._body_wrap.setStyleSheet("background:transparent;")
        self.body = QVBoxLayout(self._body_wrap)
        self.body.setContentsMargins(0, 0, 0, 10)
        self.body.setSpacing(5)
        v.addWidget(self._body_wrap)
        self._body_wrap.setVisible(expanded)
        self._paint_chev()

    def _paint_chev(self):
        self.chev.setPixmap(icon_pix(
            "chevron_right" if not self._expanded else "chevron_down",
            12, T.TEXT_HINT, 1.6))

    def set_summary(self, text: str):
        # 摘要可能是一句说明（如「盖章范围仅受普通盖章影响」），
        # 最小宽 64 会让它被压出省略号，这里按实际文字宽度自适应。
        self.summary_label.setText(text)
        try:
            fm = QFontMetrics(self.summary_label.font())
            self.summary_label.setMinimumWidth(max(64, fm.horizontalAdvance(text or "") + 4))
        except Exception:
            pass

    def add_header(self, w, gap: int = 10):
        """把控件挂到折叠标题行右侧（摘要之前），折叠后仍然可见可点。"""
        h = self.head.layout()
        h.insertSpacing(h.count() - 1, gap)
        h.insertWidget(h.count() - 1, w)
        return w

    def set_expanded(self, on: bool):
        if self._expanded == on:
            return
        self._expanded = on
        self._body_wrap.setVisible(on)
        self._paint_chev()

    def mouseReleaseEvent(self, e):
        if self.head.rect().contains(self.head.mapFrom(self, e.position().toPoint())):
            self.set_expanded(not self._expanded)

    def add(self, w, stretch: int = 0):
        """往卡片正文追加控件。stretch>0 时该控件吃掉卡片剩余高度。"""
        self.body.addWidget(w, stretch)
        return w


class Row(QWidget):
    """一行：左标签 + 右控件。"""

    def __init__(self, label: str, widget: QWidget, label_w: int = 66, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background:transparent;")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        lb = QLabel(label)
        lb.setFont(f(12))
        lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        lb.setFixedWidth(label_w)
        lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        h.addWidget(lb)
        h.addWidget(widget, 1)
        self.label = lb
        self.field = widget


def btn_row(*buttons, label: str = "", spacing: int = 6) -> Row:
    """按钮行：空标签占位 + 若干等宽按钮，与参数行同一列对齐。"""
    box = QWidget()
    box.setStyleSheet("background:transparent;")
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for b in buttons:
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if not isinstance(b, (FlatButton,)):
            # 勾选项在等宽按钮行里只能吃自然宽，靠左贴齐，不能被拉成一条空框
            b.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        h.addWidget(b, 1 if isinstance(b, (FlatButton,)) else 0)
    return Row(label, box)


def btn_row_full(*buttons, spacing: int = 8, equal: bool = True) -> QWidget:
    """铺满卡片整行宽度的按钮组（不留左侧标签占位）。

    与 btn_row 的区别：btn_row 返回 Row（左侧 66px 空标签），放进卡片后
    按钮只占右边一截；这个工具返回纯容器，按钮均分整行宽度。

    equal=True（默认）时强制等宽：先清掉各按钮的最小宽度约束再平均分配。
    FlatButton 构造时会 setMinimumWidth(字宽 + 图标余量)，两个字数不同的
    按钮最小宽度不等，stretch 无法把它们拉成一样宽（表现为「没均分满行」）。
    """
    box = QWidget()
    box.setStyleSheet("background:transparent;")
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for b in buttons:
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if equal:
            # 解除最小/最大宽度限制，交给 stretch 均分
            b.setMinimumWidth(0)
            b.setMaximumWidth(16777215)
        h.addWidget(b, 1)
    return box


class Hint(QLabel):
    def __init__(self, text: str, parent=None, align: str = "left"):
        super().__init__(text, parent)
        self.setFont(f(11))
        self.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        self.setWordWrap(True)
        # 卡片内空间紧张时 QVBoxLayout 会把 Hint 压到 11px（文字只剩半行）。
        # 给它一个最小高度下限，宁可让上层列表矮一点，也不让说明文字被裁掉。
        self.setMinimumHeight(QFontMetrics(self.font()).height() + 2)
        # align="center"：副标题式注释，居中在对应控件下方
        # align="right"：靠右贴边（如印章规格卡底部说明）
        if align == "center":
            self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        elif align == "right":
            # 垂直居中：放进标题行时与标题在同一基线上，不会贴顶
            self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class SectionTitle(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setFont(f(13, 600))
        self.setStyleSheet("color:%s;background:transparent;" % T.TEXT)


class ElideLabel(QLabel):
    """宽度固定时自动省略号收尾，避免长文件名把布局挤歪。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = text or ""
        super().setText("")
        self._apply()

    def setText(self, t: str):
        self._full = t or ""
        self._apply()

    def clear(self):
        self.setText("")

    def full_text(self) -> str:
        return self._full

    def _apply(self):
        if not hasattr(self, "_full"):
            return
        w = self.width() if self.width() > 8 else 320
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, w - 2)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply()


class StatusHint:
    """页脚提示语的代理：文案写到窗口底部状态栏，不再单独占一行。

    保留 QLabel 的 setText/clear 调用习惯，页面原有代码无需改动。
    """

    def __init__(self, status=None, text: str = ""):
        self._status = status
        self._text = text or ""
        self._push()

    def _push(self):
        if self._status is not None and hasattr(self._status, "set_hint"):
            self._status.set_hint(self._text)

    def setText(self, t: str):
        self._text = t or ""
        self._push()

    def clear(self):
        self.setText("")

    def text(self) -> str:
        return self._text

    def setVisible(self, on: bool):
        if on:
            self._push()
        else:
            self.setText("")

    def show(self):
        self._push()

    def hide(self):
        self._text = ""
        self._push()


class NavStrip(QWidget):
    """画布下方翻页条：左右等宽留白 + 严格居中的翻页组。

    左右两栏固定等宽，中栏因此必然落在条的几何中心；中栏内若还有侧挂控件
    （如「跳至 N」），用 balance() 在其左侧补同宽占位即可继续居中。
    """

    def __init__(self, side_w: int = 170, parent=None):
        super().__init__(parent)
        self._side_w = side_w
        self.setFixedHeight(T.FOOT_H)
        style_box(self, "background:%s;border-top:1px solid %s;" % (T.SURFACE, T.BORDER))
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 0, 16, 0)
        h.setSpacing(6)

        self._left = QWidget()
        self._left.setFixedWidth(side_w)
        self._left.setStyleSheet("background:transparent;")
        self._lh = QHBoxLayout(self._left)
        self._lh.setContentsMargins(0, 0, 0, 0)
        self._lh.setSpacing(6)
        self._lh.addStretch(1)
        h.addWidget(self._left)

        h.addStretch(1)
        self._center = QWidget()
        self._center.setStyleSheet("background:transparent;")
        self._ch = QHBoxLayout(self._center)
        self._ch.setContentsMargins(0, 0, 0, 0)
        self._ch.setSpacing(6)
        h.addWidget(self._center)
        h.addStretch(1)

        self._right = QWidget()
        self._right.setFixedWidth(side_w)
        self._right.setStyleSheet("background:transparent;")
        self._rh = QHBoxLayout(self._right)
        self._rh.setContentsMargins(0, 0, 0, 0)
        self._rh.setSpacing(6)
        h.addWidget(self._right)

        self.note = ElideLabel("")
        self.note.setFont(f(11))
        self.note.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.note.setFixedWidth(side_w)
        self._rh.addWidget(self.note)

    # ---- 组内控件
    def center(self, w):
        self._ch.addWidget(w)
        return w

    def balance(self, side):
        """组内右侧有附加控件时，在组首补一个等宽占位，保持按钮组居中。"""
        pad = QWidget()
        pad.setStyleSheet("background:transparent;")
        pad.setFixedWidth(max(0, side.sizeHint().width()))
        self._ch.insertWidget(0, pad)
        return pad

    def set_note(self, t: str):
        self.note.setText(t)
        return self.note

    def left(self, w):
        """左栏控件（靠中栏一侧对齐）。"""
        self._lh.addWidget(w)
        self._lh.addStretch(1)
        return w

    def right(self, w):
        self._rh.insertWidget(self._rh.count() - 1, w)
        return w


class FlatButton(QWidget):
    """28px 高扁平按钮：primary 深底白字，常规白底描边。"""

    clicked = Signal()

    def __init__(self, text: str, primary: bool = False, icon: str = "",
                 danger: bool = False, height: int = T.CTRL_H, fill: bool = False,
                 parent=None):
        super().__init__(parent)
        self._text = text
        self._icon = icon
        self._primary = primary
        self._danger = danger
        self._fill = bool(fill)
        self._hover = False
        self._press = False
        self._enabled = True
        h = height
        fm = QFontMetrics(f(12))
        w = fm.horizontalAdvance(text) + (34 if icon else 22)
        self.setFixedHeight(h)
        self.setMinimumWidth(max(56, w))
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding if fill else QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_enabled(self, on: bool):
        self._enabled = bool(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ForbiddenCursor)
        self.update()

    def setText(self, t: str):
        """按钮文案可切换：未就绪时显示提示语，就绪后显示动作名。"""
        if self._text == t:
            return
        self._text = t
        fm = QFontMetrics(f(12))
        self.setMinimumWidth(max(56, fm.horizontalAdvance(t) + (34 if self._icon else 22)))
        self.update()

    def set_icon(self, name: str):
        self._icon = name or ""
        self.update()

    def text(self) -> str:
        return self._text

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._press = False
        self.update()

    def mousePressEvent(self, e):
        if not self._enabled:
            return
        self._press = True
        self.update()

    def mouseReleaseEvent(self, e):
        if not self._enabled:
            return
        was = self._press
        self._press = False
        self.update()
        if was and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if not self._enabled:
            bg, fg, bd = T.SURFACE_3, T.TEXT_FAINT, T.BORDER
        elif self._primary:
            bg = T.INK_PRESS if self._press else (T.INK_HOVER if self._hover else T.INK)
            fg, bd = T.INK_FG, bg
        elif self._danger:
            bg = "#FBEFEE" if self._hover else T.SURFACE
            fg, bd = T.DANGER, "#E7C6C2"
        else:
            bg = T.SURFACE_3 if (self._press or self._hover) else T.SURFACE
            fg, bd = T.TEXT_2, T.BORDER_2
        p.setPen(QPen(c(bd), 1))
        p.setBrush(c(bg))
        p.drawRoundedRect(r, T.R_CTRL, T.R_CTRL)
        fm = QFontMetrics(f(12, 500))
        tw = fm.horizontalAdvance(self._text)
        iw = 14 if self._icon else 0
        total = tw + (iw + 6 if iw else 0)
        x0 = (self.width() - total) / 2.0
        p.setPen(c(fg))
        p.setFont(f(12, 500))
        if iw:
            draw_icon(p, self._icon, QRectF(x0, (self.height() - 14) / 2, 14, 14), c(fg), 1.5)
            p.drawText(QRectF(x0 + iw + 6, 0, tw + 2, self.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._text)
        else:
            # 纯文字按钮：整框居中，避免手算偏移
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self._text)
        p.end()


class IconButton(QWidget):
    """方形图标按钮（24px）。"""

    clicked = Signal()

    def __init__(self, icon: str, size: int = 24, tip: str = "", shape: str = "square",
                 parent=None):
        super().__init__(parent)
        self._icon = icon
        self._tip = tip
        self._shape = shape        # square：小圆角（工具条）；rail：导航轨里的方形圆角按钮
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c(T.SURFACE_3))
            r = T.R_RAIL if self._shape == "rail" else 5
            p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), r, r)
        # 导航轨版图标与 RailItem 同尺寸（19px），视觉重量才一致
        if self._shape == "rail":
            s = 19
            off = (self.width() - s) / 2
        else:
            s = self.width() - 8
            off = 4
        draw_icon(p, self._icon, QRectF(off, off, s, s),
                  c(T.TEXT_2 if self._hover else T.TEXT_SUB), 1.5)
        p.end()


class Segment(QWidget):
    """分段控件（tab 型）：选中项深底白字。"""

    changed = Signal(int)

    def __init__(self, options, current: int = 0, height: int = 28, parent=None):
        super().__init__(parent)
        self._opts = list(options)
        self._cur = current
        self._hover = -1
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def index(self) -> int:
        return self._cur

    def set_index(self, i: int):
        if 0 <= i < len(self._opts) and i != self._cur:
            self._cur = i
            self.update()
            self.changed.emit(i)

    def set_options(self, options):
        self._opts = list(options)
        self._cur = min(self._cur, max(0, len(self._opts) - 1))
        self.update()

    def _rects(self):
        n = max(1, len(self._opts))
        w = (self.width() - 2) / n
        return [QRectF(1 + i * w, 1, w, self.height() - 2) for i in range(n)]

    def mouseMoveEvent(self, e):
        idx = -1
        for i, r in enumerate(self._rects()):
            if r.contains(e.position()):
                idx = i
                break
        if idx != self._hover:
            self._hover = idx
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        for i, r in enumerate(self._rects()):
            if r.contains(e.position()):
                self.set_index(i)
                return

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c(T.SURFACE_4))
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), T.R_CTRL, T.R_CTRL)
        for i, r in enumerate(self._rects()):
            if i == self._cur:
                p.setBrush(c(T.INK))
                p.drawRoundedRect(r.adjusted(0, 0, 0, 0), T.R_CTRL - 1, T.R_CTRL - 1)
                fg = T.INK_FG
            else:
                if i == self._hover:
                    p.setBrush(c("#FFFFFF", 0.7))
                    p.drawRoundedRect(r, T.R_CTRL - 1, T.R_CTRL - 1)
                fg = T.TEXT_SUB
            p.setPen(c(fg))
            p.setFont(f(12, 500 if i == self._cur else 400))
            p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), self._opts[i])
        p.end()


class TextField(QLineEdit):
    """单行输入框：文字水平居中；文本超宽时自动改为左对齐，避免两端被裁。"""

    def __init__(self, placeholder: str = "", text: str = "", readonly: bool = False,
                 align: str = "center", parent=None):
        super().__init__(text, parent)
        self.setFont(f(12))
        self.setFixedHeight(T.CTRL_H)
        self.setPlaceholderText(placeholder)
        self.setReadOnly(readonly)
        self._align_mode = align          # center / left
        self._pad = 8
        self.setStyleSheet(
            "QLineEdit{background:%s;border:1px solid %s;border-radius:%dpx;"
            "padding:0 %dpx;color:%s;selection-background-color:%s;selection-color:#fff;}"
            "QLineEdit:hover{border-color:%s;}"
            "QLineEdit:focus{border-color:%s;background:#FFFFFF;}"
            % (T.SURFACE, T.BORDER_2, T.R_CTRL, self._pad, T.TEXT, T.INK,
               T.BORDER_STRONG, T.INK)
        )
        self.textChanged.connect(self._sync_align)
        self._sync_align()

    def _sync_align(self):
        if self._align_mode == "left":
            self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            return
        avail = self.width() - self._pad * 2
        tw = QFontMetrics(self.font()).horizontalAdvance(self.text())
        if avail > 0 and tw > avail:
            self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        else:
            self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_align()

    def set_text(self, t: str):
        self.setText(t or "")
        self._sync_align()


class NumField(TextField):
    def __init__(self, text: str = "", suffix: str = "", parent=None):
        super().__init__("", text, parent=parent)
        self.setFont(f(12, 400, FONT_NUM))
        self._suffix = suffix
        if suffix:
            self.setStyleSheet(
                self.styleSheet().replace("padding:0 8px", "padding:0 26px 0 8px")
            )

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._suffix:
            p = QPainter(self)
            p.setPen(c(T.TEXT_HINT))
            p.setFont(f(11))
            p.drawText(QRectF(0, 0, self.width() - 8, self.height()),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       self._suffix)
            p.end()

    def value(self, default: float = 0.0) -> float:
        try:
            return float(self.text().strip())
        except ValueError:
            return default


class SliderField(QWidget):
    """自绘滑杆：细轨 + 圆钮，右侧跟一个数值框，风格与 NumField 统一。

    用途：连续强度调节（如「加深」0–100）。拖动时实时回调 changed(float)。
    """

    changed = Signal(float)

    def __init__(self, lo: float = 0, hi: float = 100, value: float = 0,
                 suffix: str = "", parent=None):
        super().__init__(parent)
        self._lo, self._hi = float(lo), float(hi)
        self._v = max(self._lo, min(self._hi, float(value)))
        self._suffix = suffix
        self._drag = False
        self._hover = False
        # 未启用时（如没勾选「加深黑红蓝」）：不改灰、仍可点，
        # 但点击不调值，改为弹一句提示，告诉用户先去勾开关。
        self._enabled_by_switch = True
        self._lock_tip = ""
        self.setFixedHeight(T.CTRL_H)
        self.setMinimumWidth(120)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        # 右侧数值：直接复用 NumField 的观感
        self.value_box = NumField(self._fmt(self._v), suffix)
        self.value_box.setFixedWidth(62)
        self.value_box.editingFinished.connect(self._on_box_edit)
        # 子控件必须显式显示并先摆好位置：只在 resizeEvent 里 move 的话，
        # 若控件先被 addWidget 再 resize，会出现"数值框不显示"。
        self.value_box.setParent(self)
        self.value_box.show()
        self.value_box.move(self.width() - 62 if self.width() > 62 else 8, 0)

    # ---------- 数值
    def _fmt(self, v: float) -> str:
        return ("%.0f" % v) if abs(v - round(v)) < 1e-6 else ("%.1f" % v)

    def set_switch_enabled(self, on: bool, tip: str = ""):
        """由外部开关控制是否可拖。关掉时点击滑杆弹提示。"""
        self._enabled_by_switch = bool(on)
        self._lock_tip = tip
        self.setCursor(Qt.CursorShape.PointingHandCursor if on
                       else Qt.CursorShape.ForbiddenCursor)
        self.value_box.setReadOnly(not on)
        self.update()

    def _tips(self):
        """弹提示：优先用自定义文字。"""
        if not self._lock_tip:
            return
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self.window(), "提示", self._lock_tip)

    def value(self) -> float:
        return self._v

    def set_value(self, v: float, emit: bool = True):
        v = max(self._lo, min(self._hi, float(v)))
        if abs(v - self._v) < 1e-9:
            return
        self._v = v
        self.value_box.setText(self._fmt(v))
        self.update()
        if emit:
            self.changed.emit(v)

    def _on_box_edit(self):
        try:
            v = float(self.value_box.text().strip())
        except ValueError:
            self.value_box.setText(self._fmt(self._v))
            return
        self.set_value(v)

    # ---------- 几何
    def _track_rect(self) -> QRectF:
        # 右侧给数值框留位；轨道两端各留 7px 给圆钮
        w = self.width() - 62 - 10
        return QRectF(7, self.height() / 2.0 - 2, max(10, w - 14), 4)

    def _ratio(self) -> float:
        span = self._hi - self._lo
        return 0.0 if span <= 0 else (self._v - self._lo) / span

    # ---------- 交互
    def _set_from_x(self, x: float):
        r = self._track_rect()
        t = 0.0 if r.width() <= 0 else (x - r.left()) / r.width()
        t = max(0.0, min(1.0, t))
        self.set_value(self._lo + t * (self._hi - self._lo))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if not self._enabled_by_switch:
                self._tips()
                e.accept()
                return
            self._drag = True
            self._set_from_x(e.position().x())
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag:
            self._set_from_x(e.position().x())
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.value_box.move(self.width() - 62, (self.height() - T.CTRL_H) // 2)

    # ---------- 绘制
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self._track_rect()
        on = self._enabled_by_switch
        # 轨道
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c(T.SURFACE_4))
        p.drawRoundedRect(r, 2, 2)
        # 已选段
        t = self._ratio()
        if t > 0:
            fill = QRectF(r.left(), r.top(), r.width() * t, r.height())
            p.setBrush(c(T.INK) if on else c(T.BORDER_STRONG))
            p.drawRoundedRect(fill, 2, 2)
        # 圆钮
        cx = r.left() + r.width() * t
        rad = 6.0 if (on and (self._hover or self._drag)) else 5.0
        p.setBrush(c(T.PAPER))
        p.setPen(QPen(c(T.INK) if on else c(T.BORDER_STRONG), 1.6))
        p.drawEllipse(QPointF(cx, r.center().y()), rad, rad)
        p.end()


class ComboField(QComboBox):
    """下拉框：原生文字隐藏，文字由自绘统一水平居中。"""

    def __init__(self, items, current: int = 0, parent=None):
        super().__init__(parent)
        self.addItems(list(items))
        self.setCurrentIndex(current)
        self.setFont(f(12))
        self.setFixedHeight(T.CTRL_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QComboBox{background:%s;border:1px solid %s;border-radius:%dpx;"
            "padding:0 24px 0 8px;color:transparent;}"
            "QComboBox:hover{border-color:%s;}"
            "QComboBox:focus{border-color:%s;}"
            "QComboBox::drop-down{border:none;width:20px;}"
            "QComboBox::down-arrow{image:none;}"
            "QComboBox QAbstractItemView{background:#fff;border:1px solid %s;"
            "border-radius:6px;padding:4px;outline:none;color:%s;"
            "selection-background-color:%s;selection-color:#fff;}"
            % (T.SURFACE_2, T.BORDER_2, T.R_CTRL, T.BORDER_STRONG,
               T.INK, T.BORDER_2, T.TEXT, T.INK)
        )

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 文字：短文本水平居中，超宽时左对齐避免两端被裁
        txt = self.currentText()
        r = QRectF(8, 0, self.width() - 16, self.height())
        fm = QFontMetrics(self.font())
        if fm.horizontalAdvance(txt) > r.width() - 4:
            r = QRectF(8, 0, self.width() - 32, self.height())
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        else:
            align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        p.setPen(c(T.TEXT))
        p.setFont(self.font())
        p.drawText(r, int(align), txt)
        # 右侧折角箭头
        r = QRectF(self.width() - 22, self.height() / 2 - 3, 8, 8)
        path = QPainterPath()
        path.moveTo(r.left(), r.top())
        path.lineTo(r.center().x(), r.bottom())
        path.lineTo(r.right(), r.top())
        pen = QPen(c(T.TEXT_SUB), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class CheckRow(QWidget):
    """自定义勾选项：16px 圆角小方框 + 文字。"""

    toggled = Signal(bool)

    def __init__(self, text: str, checked: bool = False, parent=None):
        super().__init__(parent)
        self._text = text
        self._on = checked
        self._hover = False
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        fm = QFontMetrics(f(12))
        self.setMinimumWidth(24 + fm.horizontalAdvance(text))

    def isChecked(self) -> bool:
        return self._on

    def setChecked(self, on: bool):
        if self._on != bool(on):
            self._on = bool(on)
            self.update()
            self.toggled.emit(self._on)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.position().toPoint()):
            self.setChecked(not self._on)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = QRectF(1, (self.height() - 16) / 2, 16, 16)
        if self._on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c(T.INK))
            p.drawRoundedRect(box, 4, 4)
            pen = QPen(c("#FFFFFF"), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath()
            path.moveTo(box.left() + 4, box.top() + 8.2)
            path.lineTo(box.left() + 6.8, box.top() + 11)
            path.lineTo(box.left() + 12, box.top() + 5.2)
            p.drawPath(path)
        else:
            p.setPen(QPen(c(T.BORDER_STRONG if self._hover else T.BORDER_2), 1))
            p.setBrush(c(T.SURFACE))
            p.drawRoundedRect(box, 4, 4)
        p.setPen(c(T.TEXT_2))
        p.setFont(f(12))
        p.drawText(QRectF(24, 0, self.width() - 24, self.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._text)
        p.end()


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet("background:%s;border:none;" % T.BORDER)


class ScrollBar(QWidget):
    """自绘细滚动条（8px 轨道 + 圆角滑块）：与设计稿的浅色界面一致。

    只在内容超出可视区时显示；拖动滑块或点击轨道都能滚动。
    zoomed：用滚轮缩放时缩略条会跟着变短，给人「还能往下拖」的提示。
    """

    moved = Signal(float)     # 0..1

    THICK = 8

    def __init__(self, vertical: bool = True, parent=None):
        super().__init__(parent)
        self._vert = vertical
        self._pos = 0.0        # 0..1
        self._page = 1.0       # 可视占比 0..1
        self._hover = False
        self._drag = None
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if vertical:
            self.setFixedWidth(self.THICK + 4)
        else:
            self.setFixedHeight(self.THICK + 4)

    # ---------- 状态
    def set_state(self, pos: float, page: float):
        pos = max(0.0, min(1.0, float(pos)))
        page = max(0.0, min(1.0, float(page)))
        if abs(pos - self._pos) < 1e-4 and abs(page - self._page) < 1e-4:
            return
        self._pos, self._page = pos, page
        self.update()

    def needed(self) -> bool:
        return self._page < 0.999

    # ---------- 几何
    def _track(self) -> QRectF:
        if self._vert:
            return QRectF(self.width() / 2.0 - self.THICK / 2.0, 2,
                          self.THICK, max(1, self.height() - 4))
        return QRectF(2, self.height() / 2.0 - self.THICK / 2.0,
                      max(1, self.width() - 4), self.THICK)

    def _thumb(self) -> QRectF:
        t = self._track()
        if self._vert:
            h = max(28.0, t.height() * min(1.0, self._page))
            y = t.top() + (t.height() - h) * self._pos
            return QRectF(t.left(), y, t.width(), h)
        w = max(28.0, t.width() * min(1.0, self._page))
        x = t.left() + (t.width() - w) * self._pos
        return QRectF(x, t.top(), w, t.height())

    # ---------- 交互
    def _pos_from(self, p: QPointF) -> float:
        t = self._track()
        if self._vert:
            span = max(1.0, t.height() - self._thumb().height())
            return max(0.0, min(1.0, (p.y() - t.top() - self._thumb().height() / 2) / span))
        span = max(1.0, t.width() - self._thumb().width())
        return max(0.0, min(1.0, (p.x() - t.left() - self._thumb().width() / 2) / span))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._thumb().adjusted(-2, -2, 2, 2).contains(e.position()):
            self._drag = e.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            # 点轨道：直接跳过去
            self._pos = self._pos_from(e.position())
            self.update()
            self.moved.emit(self._pos)

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        t = self._track()
        th = self._thumb()
        span = (t.height() - th.height()) if self._vert else (t.width() - th.width())
        d = (e.position().y() - self._drag.y()) if self._vert \
            else (e.position().x() - self._drag.x())
        step = d / max(1.0, span)
        self._drag = e.position()
        self._pos = max(0.0, min(1.0, self._pos + step))
        self.update()
        self.moved.emit(self._pos)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self._pos = max(0.0, min(1.0, self._pos - (d / 120.0) * 0.06))
            self.update()
            self.moved.emit(self._pos)
            e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._track()
        th = self._thumb()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c(T.SURFACE_3))
        p.drawRoundedRect(t, self.THICK / 2, self.THICK / 2)
        p.setBrush(c(T.TEXT_FAINT if self._hover else T.BORDER_STRONG))
        p.drawRoundedRect(th, self.THICK / 2, self.THICK / 2)
        p.end()


class CanvasView(QWidget):
    """预览画布：浅灰底 + 居中纸张（圆角/阴影）+ 可选双联标题。

    交互：有图后可拖动平移、滚轮缩放（以鼠标为锚点）、双击回正；
    放大到超出可视区时右侧/底部出现滚动条，上下左右被裁掉的部分都能拖出来。
    支持把文件拖进画布。
    """

    files_dropped = Signal(list)
    zoom_changed = Signal(int)
    # 空态（还没有内容）时单击画布 → 请求导入：
    # 让「预览窗口本身就是导入入口」，不必先去找按钮。
    import_requested = Signal()
    # 单击翻页：-1 = 点了左半边（上一页），+1 = 右半边（下一页）。
    # 只在 fit 状态（未放大）下触发；放大后左右键用于拖动画布，避免误翻。
    page_stepped = Signal(int)
    # 人物调整（证件照预览）：拖动/滚轮调整人像位移与缩放
    # 参数：dx_px, dy_px（相对起点的像素位移）, phase（"move"/"end"）
    person_dragged = Signal(float, float, str)
    # 滚轮缩放人像：delta（+1/-1），fine（是否按住了 Ctrl）
    person_zoomed = Signal(int, bool)

    def __init__(self, caption: str = "", parent=None):
        super().__init__(parent)
        self._pix: QPixmap | None = None
        self._caption = caption
        self._placeholder = "等待导入文件"
        self._placeholder_hint = ""
        # 空态直接显示一张底色纸张（证件照预览用：还没导入就先看到底色效果）
        self._white_empty = None      # None / (宽, 高) 的纸张比例
        self._white_fill = (255, 255, 255)   # 纸张填充色（跟随当前底色）
        self._white_tip = ""                 # 纸张下方的一句提示
        # 空态可点击：鼠标按下/悬停的状态，用于给「点击导入」明确的视觉反馈
        self._press_empty = None
        self._hover_empty = False
        # 中线虚线：骑马钉拼版预览里标出装订中线，也作为单击翻页的分界
        self._midline = False
        # 人物调整模式：画布固定不动，拖动=移动人像，滚轮=缩放人像
        self._adjust_mode = False
        self._crosshair = False       # 画十字虚线框（中心吸附参考）
        self._drag_from = None
        self._hint_text = ""
        self._click_zone = False
        self._press_zone = None
        self._zoom_fit = True
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self._min_zoom, self._max_zoom = 0.25, 8.0
        self._press = None
        self._pan0 = QPointF(0, 0)
        self._drag_over = False
        self.setMinimumSize(120, 120)
        self.setAutoFillBackground(False)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        # 空态即可点击导入：默认就是手型
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # 自绘滚动条：只在纸张超出可视区时出现
        self.vbar = ScrollBar(True, self)
        self.hbar = ScrollBar(False, self)
        self.vbar.moved.connect(lambda v: self._scroll_to(v, None))
        self.hbar.moved.connect(lambda v: self._scroll_to(None, v))
        self.vbar.hide()
        self.hbar.hide()

    def set_image(self, pix: QPixmap | None):
        if pix is None or not pix.isNull():
            self.reset_view(silent=True)
        self._pix = pix
        has = pix is not None and not pix.isNull()
        self.setCursor(Qt.CursorShape.OpenHandCursor if has
                       else Qt.CursorShape.PointingHandCursor)
        self._update_bars()
        self.update()

    def set_caption(self, t: str):
        self._caption = t
        self.update()

    def set_white_empty(self, ratio: tuple = (25, 35)):
        """空态画一张底色纸张（按 ratio 比例），不显示「点击导入」虚线卡。"""
        self._white_empty = ratio
        self.update()

    def set_white_fill(self, rgb, tip: str = None):
        """设置空态纸张的底色与下方提示（换底/换规格时同步，先看到效果）。"""
        self._white_fill = tuple(int(x) for x in rgb[:3])
        if tip is not None:
            self._white_tip = tip
        self.update()

    def set_placeholder(self, t: str, hint: str = ""):
        """空态文案：t 为主行，hint 为下面一行小字（默认提示点击导入）。"""
        self._placeholder = t
        self._placeholder_hint = hint
        self.update()

    def set_adjust_mode(self, on: bool, crosshair: bool = True):
        """开启「调整人像」：左键拖动=移动人像，滚轮=缩放人像，并可画十字虚线。"""
        self._adjust_mode = bool(on)
        self._crosshair = bool(on and crosshair)
        self.setCursor(Qt.CursorShape.OpenHandCursor if on
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_hint_text(self, text: str):
        """预览左上角的实时状态（位移/缩放）。"""
        if self._hint_text != text:
            self._hint_text = text or ""
            self.update()

    def set_midline(self, on: bool):
        """显示/隐藏纸张中间的竖向虚线（骑马钉装订线）。"""
        if self._midline != bool(on):
            self._midline = bool(on)
            self.update()

    def set_click_zones(self, on: bool):
        """开启后单击左右半边触发 page_stepped(-1/+1)。"""
        self._click_zone = bool(on)
        if not on:
            self._press_zone = None

    # ---------- 视口与滚动条
    def _view_margins(self):
        """可视区内边距：右侧/底部常留 12px 给滚动条轨道，上/左也留 12px，
        这样纸张无论缩放到哪一档都不会贴着画布边缘、更不会被滚动条压住。"""
        return 12, 12

    def _layout_bars(self):
        """滚动条贴住画布右/下边缘并内缩 4px：像 macOS 的悬浮细条，不通栏抢视线。"""
        vw, vh = self.width(), self.height()
        inset = 4
        self.vbar.setGeometry(vw - 12 - inset, inset, 12,
                              vh - 2 * inset - (12 if self.hbar.isVisible() else 0))
        self.hbar.setGeometry(inset, vh - 12 - inset,
                              vw - 2 * inset - (12 if self.vbar.isVisible() else 0), 12)

    def _content_size(self):
        """放大后的纸张尺寸（不含边距），以及可视区尺寸。"""
        if self._pix is None or self._pix.isNull():
            return 0.0, 0.0, 0.0, 0.0
        pad_x, pad_top, pad_bot = 20, 30, 20
        mr, mb = self._view_margins()
        aw = self.width() - pad_x * 2 - mr
        ah = self.height() - pad_top - pad_bot - mb
        pw, ph = self._pix.width(), self._pix.height()
        if pw <= 0 or ph <= 0:
            return 0.0, 0.0, 0.0, 0.0
        s = min(aw / pw, ah / ph) * self._zoom
        return pw * s, ph * s, aw, ah

    def _update_bars(self):
        w, h, aw, ah = self._content_size()
        has = w > 0
        need_v = has and h > ah + 0.5
        need_h = has and w > aw + 0.5
        if self.vbar.isVisible() != need_v:
            self.vbar.setVisible(need_v)
        if self.hbar.isVisible() != need_h:
            self.hbar.setVisible(need_h)
        if need_v:
            self.vbar.set_state(0.5 - self._pan.y() / max(1.0, h - ah) if h > ah else 0.0,
                                ah / h if h else 1.0)
        if need_h:
            self.hbar.set_state(0.5 - self._pan.x() / max(1.0, w - aw) if w > aw else 0.0,
                                aw / w if w else 1.0)
        self._clamp_pan()
        self._layout_bars()

    def _sync_bars(self):
        """只更新滑块位置与比例（拖动平移时用，不重算可见性以免布局抖动）。"""
        w, h, aw, ah = self._content_size()
        if w <= 0:
            return
        if self.vbar.isVisible() and h > ah:
            self.vbar.set_state(0.5 - self._pan.y() / (h - ah), ah / h)
        if self.hbar.isVisible() and w > aw:
            self.hbar.set_state(0.5 - self._pan.x() / (w - aw), aw / w)

    def _scroll_to(self, vpos, hpos):
        w, h, aw, ah = self._content_size()
        if vpos is not None and h > ah:
            self._pan.setY((0.5 - vpos) * (h - ah))
        if hpos is not None and w > aw:
            self._pan.setX((0.5 - hpos) * (w - aw))
        self._clamp_pan()
        self.update()

    def _clamp_pan(self):
        """纸张不能被拖离视口：最多拖到边缘对齐，保证每块内容都够得着。"""
        w, h, aw, ah = self._content_size()
        if w <= 0:
            self._pan = QPointF(0, 0)
            return
        lim_x = max(0.0, (w - aw) / 2.0)
        lim_y = max(0.0, (h - ah) / 2.0)
        self._pan = QPointF(max(-lim_x, min(lim_x, self._pan.x())),
                            max(-lim_y, min(lim_y, self._pan.y())))

    # ---------- 缩放 / 平移
    def reset_view(self, silent: bool = False):
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        if not silent:
            self.zoom_changed.emit(100)
        self._update_bars()
        self.update()

    def set_zoom(self, z: float, anchor: QPointF = None):
        has = self._pix is not None and not self._pix.isNull()
        if not has:
            return
        z = max(self._min_zoom, min(self._max_zoom, float(z)))
        if abs(z - self._zoom) < 1e-6:
            return
        old = self._zoom
        self._zoom = z
        # 以锚点（默认视口中心）为中心缩放：鼠标指着的那块内容不跑
        if anchor is not None and old > 0:
            k = z / old
            cx = self.width() / 2.0
            cy = self.height() / 2.0
            self._pan = QPointF(
                anchor.x() - cx - (anchor.x() - cx - self._pan.x()) * k,
                anchor.y() - cy - (anchor.y() - cy - self._pan.y()) * k)
        self.zoom_changed.emit(int(round(z * 100)))
        self._update_bars()
        self.update()

    def wheelEvent(self, e):
        if self._adjust_mode:
            # 调整人像：滚轮缩放人像（Ctrl 精调），不缩放画布
            d = e.angleDelta().y()
            if d:
                self.person_zoomed.emit(1 if d > 0 else -1,
                                        bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
                e.accept()
            return
        if self._pix is None or self._pix.isNull():
            return
        d = e.angleDelta().y()
        if d:
            self.set_zoom(self._zoom * (1.12 if d > 0 else 1 / 1.12), e.position())
            e.accept()

    def _empty_rect(self) -> QRectF:
        """空态可点击区域：居中的虚线卡片，鼠标点这里就是导入。"""
        w = min(360.0, max(200.0, self.width() * 0.62))
        h = 118.0
        return QRectF((self.width() - w) / 2.0,
                      (self.height() - h) / 2.0, w, h)

    def mousePressEvent(self, e):
        if self._adjust_mode:
            if e.button() == Qt.MouseButton.LeftButton:
                self._drag_from = e.position()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                e.accept()
            return
        if self._pix is None or self._pix.isNull():
            if e.button() == Qt.MouseButton.LeftButton:
                self._press_empty = e.position()
                self.update()
                e.accept()
            return
        if self._pix is not None and not self._pix.isNull() \
                and e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position()
            self._pan0 = QPointF(self._pan)
            # 记下按在左半还是右半（以画布中线为界），松手没拖动就翻页
            self._press_zone = -1 if e.position().x() < self.width() / 2.0 else 1
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()

    def mouseMoveEvent(self, e):
        if self._adjust_mode:
            if self._drag_from is not None:
                d = e.position() - self._drag_from
                self.person_dragged.emit(d.x(), d.y(), "move")
                e.accept()
            return
        if self._pix is None or self._pix.isNull():
            # 空态：整块画布都可点，进入/离开时给一点高亮反馈
            on = self._empty_rect().contains(e.position())
            if on != self._hover_empty:
                self._hover_empty = on
                self.update()
            return
        if self._press is not None:
            d = e.position() - self._press
            self._pan = QPointF(self._pan0.x() + d.x(), self._pan0.y() + d.y())
            self._clamp_pan()
            self._sync_bars()
            self.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._adjust_mode:
            if self._drag_from is not None:
                d = e.position() - self._drag_from
                self._drag_from = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                self.person_dragged.emit(d.x(), d.y(), "end")
                e.accept()
            return
        if self._press_empty is not None:
            moved = e.position() - self._press_empty
            was_click = abs(moved.x()) < 4 and abs(moved.y()) < 4
            self._press_empty = None
            self.update()
            if was_click and (self._pix is None or self._pix.isNull()):
                self.import_requested.emit()
            e.accept()
            return
        if self._press is not None:
            moved = (e.position() - self._press)
            was_click = abs(moved.x()) < 4 and abs(moved.y()) < 4
            self._press = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            # 只有「单击」且当前是适配状态才翻页：放大后左右键用于拖动画布
            if (was_click and self._click_zone and self._press_zone is not None
                    and self._zoom <= 1.001):
                self.page_stepped.emit(self._press_zone)
            self._press_zone = None
            e.accept()

    def leaveEvent(self, e):
        if self._hover_empty:
            self._hover_empty = False
            self.update()
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._pix is not None and not self._pix.isNull():
            self.reset_view()
            e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_bars()

    # ---------- 拖入文件
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._drag_over = True
            self.update()
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._drag_over = False
        self.update()

    def dropEvent(self, e):
        self._drag_over = False
        self.update()
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.files_dropped.emit(paths)

    def _target_rect(self) -> QRectF:
        if self._pix is None:
            return QRectF()
        pad_x, pad_top, pad_bot = 20, 30, 20
        mr, mb = self._view_margins()
        aw = self.width() - pad_x * 2 - mr
        ah = self.height() - pad_top - pad_bot - mb
        pw, ph = self._pix.width(), self._pix.height()
        if pw <= 0 or ph <= 0:
            return QRectF()
        s = min(aw / pw, ah / ph) * self._zoom
        w, h = pw * s, ph * s
        x = pad_x + (aw - w) / 2 + self._pan.x()
        y = pad_top + (ah - h) / 2 + self._pan.y()
        return QRectF(x, y, w, h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), c(T.CANVAS))
        if self._caption:
            p.setPen(c(T.TEXT_HINT))
            p.setFont(f(11))
            p.drawText(QRectF(0, 4, self.width(), 20),
                       int(Qt.AlignmentFlag.AlignCenter), self._caption)
        if self._drag_over:
            pen = QPen(c(T.INK), 1.5, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(c("#0F1720", 0.03))
            p.drawRoundedRect(QRectF(8, 8, self.width() - 16, self.height() - 16), 10, 10)
            p.setPen(c(T.INK))
            p.setFont(f(12, 500))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "松开即可导入")
        if self._pix is None and self._white_empty:
            # 白底空态：直接画一张白底照片，让人先看到底色效果
            rw, rh = self._white_empty
            pad_x, pad_top, pad_bot = 20, 30, 20
            mr, mb = self._view_margins()
            aw = self.width() - pad_x * 2 - mr
            ah = self.height() - pad_top - pad_bot - mb
            k = min(aw / float(rw), ah / float(rh)) * 0.92
            w, h = rw * k, rh * k
            r = QRectF(pad_x + (aw - w) / 2, pad_top + (ah - h) / 2, w, h)
            for i, a in enumerate((0.05, 0.07, 0.09)):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c("#0F1720", a))
                sp = 3 + i * 3
                p.drawRoundedRect(r.adjusted(-sp, -sp + 4, sp, sp + 4),
                                  8 + i, 8 + i)
            from PySide6.QtGui import QColor as _QC
            p.setPen(QPen(c(T.BORDER), 1))
            fr, fg_, fb = self._white_fill
            p.setBrush(_QC(fr, fg_, fb))
            p.drawRect(r)
            if self._white_tip:
                p.setPen(c(T.TEXT_FAINT))
                p.setFont(f(11))
                p.drawText(QRectF(0, r.bottom() + 10, self.width(), 18),
                           int(Qt.AlignmentFlag.AlignCenter), self._white_tip)
            p.end()
            return
        if self._pix is None:
            # 空态即可点击导入：虚线卡片 + 图标 + 主文案 + 提示行
            r = self._empty_rect()
            hot = self._hover_empty or self._press_empty is not None
            p.setPen(QPen(c(T.INK if hot else T.BORDER_STRONG),
                          1.4 if hot else 1.0, Qt.PenStyle.DashLine))
            p.setBrush(c(T.PAPER if hot else T.SURFACE, 0.55 if hot else 0.35))
            p.drawRoundedRect(r, 10, 10)
            ic = QRectF(r.center().x() - 13, r.top() + 18, 26, 26)
            draw_icon(p, "plus", ic, c(T.TEXT_SUB if hot else T.TEXT_FAINT), 1.8)
            p.setPen(c(T.TEXT_2 if hot else T.TEXT_SUB))
            p.setFont(f(13, 500))
            p.drawText(QRectF(r.left(), ic.bottom() + 8, r.width(), 22),
                       int(Qt.AlignmentFlag.AlignCenter), self._placeholder)
            p.setPen(c(T.TEXT_FAINT))
            p.setFont(f(11.5))
            p.drawText(QRectF(r.left(), ic.bottom() + 32, r.width(), 20),
                       int(Qt.AlignmentFlag.AlignCenter),
                       self._placeholder_hint or "点击此处导入")
            p.end()
            return
        r = self._target_rect()
        # 纸张阴影
        for i, a in enumerate((0.05, 0.07, 0.09)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c("#0F1720", a))
            sp = 3 + i * 3
            p.drawRoundedRect(r.adjusted(-sp, -sp + 4, sp, sp + 4), 8 + i, 8 + i)
        p.setPen(QPen(c(T.BORDER), 1))
        p.setBrush(c(T.PAPER))
        p.drawRect(r)
        p.setClipRect(r)
        p.drawPixmap(r.toRect(), self._pix)
        p.setClipping(False)
        # 调整人像模式：十字虚线框（中心吸附参考）+ 左上角实时位移/缩放
        if self._adjust_mode and self._crosshair:
            cx, cy = r.center().x(), r.center().y()
            pen = QPen(c(T.INK), 1.0, Qt.PenStyle.DashLine)
            pen.setDashPattern([3, 4])
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), cy), QPointF(r.right(), cy))
            p.drawLine(QPointF(cx, r.top()), QPointF(cx, r.bottom()))
            # 中心小十字加粗一点，便于看清吸附点
            p.setPen(QPen(c(T.INK), 1.6))
            p.drawLine(QPointF(cx - 7, cy), QPointF(cx + 7, cy))
            p.drawLine(QPointF(cx, cy - 7), QPointF(cx, cy + 7))
        if self._adjust_mode and self._hint_text:
            p.setPen(c(T.TEXT_SUB))
            p.setFont(f(11))
            p.drawText(QRectF(r.left() + 8, r.top() + 6, r.width() - 16, 18),
                       int(Qt.AlignmentFlag.AlignLeft), self._hint_text)
        # 装订中线：只在纸张范围内画，用短划虚线，不遮挡内容
        if self._midline:
            pen = QPen(c(T.TEXT_FAINT), 1, Qt.PenStyle.DashLine)
            pen.setDashPattern([6, 5])
            p.setPen(pen)
            x = r.center().x()
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.end()


class TwoUpCanvas(QWidget):
    """双联画布：左「原图」右「效果」，用于抠图页。支持把图片拖进来。

    滚轮缩放（以鼠标为锚点）、左键拖动平移、双击回正；
    放大后超出可视区时出现滚动条，上下被裁掉的部分都能拖出来。
    """

    files_dropped = Signal(list)
    zoom_changed = Signal(int)
    # 左联（原图）还是空的时，单击它就是要导入图片
    import_requested = Signal()

    def __init__(self, left_title: str = "原图", right_title: str = "效果", parent=None):
        super().__init__(parent)
        self._left: QPixmap | None = None
        self._right: QPixmap | None = None
        self._lt = left_title
        self._rt = right_title
        self._placeholder = "点击此处导入图片"
        self._drag_over = False
        self.setAcceptDrops(True)
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self._press = None
        self._press_empty = None
        self._hover_left = False
        self._pan0 = QPointF(0, 0)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vbar = ScrollBar(True, self)
        self.hbar = ScrollBar(False, self)
        self.vbar.moved.connect(lambda v: self._scroll_to(v, None))
        self.hbar.moved.connect(lambda v: self._scroll_to(None, v))
        self.vbar.hide()
        self.hbar.hide()

    # ---------- 缩放 / 平移
    def reset_view(self):
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self.zoom_changed.emit(100)
        self._update_bars()
        self.update()

    def set_zoom(self, z: float, anchor: QPointF = None):
        z = max(0.25, min(8.0, float(z)))
        if abs(z - self._zoom) < 1e-6:
            return
        old = self._zoom
        self._zoom = z
        if anchor is not None and old > 0:
            k = z / old
            cx, cy = self.width() / 2.0, self.height() / 2.0
            self._pan = QPointF(
                anchor.x() - cx - (anchor.x() - cx - self._pan.x()) * k,
                anchor.y() - cy - (anchor.y() - cy - self._pan.y()) * k)
        self.zoom_changed.emit(int(round(z * 100)))
        self._update_bars()
        self.update()

    def _view_margins(self):
        return (12 if self.vbar.isVisible() else 0), (12 if self.hbar.isVisible() else 0)

    def _content_size(self):
        """两联并排时的内容尺寸（含间距/标题栏），以及可视区尺寸。"""
        mr, mb = self._view_margins()
        vw = self.width() - mr
        vh = self.height() - mb
        return vw * self._zoom, vh * self._zoom, vw, vh

    def _clamp_pan(self):
        w, h, aw, ah = self._content_size()
        lim_x = max(0.0, (w - aw) / 2.0)
        lim_y = max(0.0, (h - ah) / 2.0)
        self._pan = QPointF(max(-lim_x, min(lim_x, self._pan.x())),
                            max(-lim_y, min(lim_y, self._pan.y())))

    def _layout_bars(self):
        vw, vh = self.width(), self.height()
        self.vbar.setGeometry(vw - 12, 0, 12, vh - (12 if self.hbar.isVisible() else 0))
        self.hbar.setGeometry(0, vh - 12, vw - (12 if self.vbar.isVisible() else 0), 12)

    def _update_bars(self):
        w, h, aw, ah = self._content_size()
        need_v = h > ah + 0.5
        need_h = w > aw + 0.5
        if self.vbar.isVisible() != need_v:
            self.vbar.setVisible(need_v)
        if self.hbar.isVisible() != need_h:
            self.hbar.setVisible(need_h)
        self._clamp_pan()
        self._sync_bars()
        self._layout_bars()

    def _sync_bars(self):
        w, h, aw, ah = self._content_size()
        if self.vbar.isVisible() and h > ah:
            self.vbar.set_state(0.5 - self._pan.y() / (h - ah), min(1.0, ah / h))
        if self.hbar.isVisible() and w > aw:
            self.hbar.set_state(0.5 - self._pan.x() / (w - aw), min(1.0, aw / w))

    def _scroll_to(self, vpos, hpos):
        w, h, aw, ah = self._content_size()
        if vpos is not None and h > ah:
            self._pan.setY((0.5 - vpos) * (h - ah))
        if hpos is not None and w > aw:
            self._pan.setX((0.5 - hpos) * (w - aw))
        self._clamp_pan()
        self._sync_bars()
        self.update()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.set_zoom(self._zoom * (1.12 if d > 0 else 1 / 1.12), e.position())
            e.accept()

    def _left_area(self) -> QRectF:
        """左联（原图）区域，与绘制时的几何保持一致（含缩放/平移）。"""
        pad, gap = 20, 16
        mr, mb = self._view_margins()
        vw, vh = self.width() - mr, self.height() - mb
        w = (vw - pad * 2 - gap) / 2
        base = QRectF(pad, 30, w, vh - 60)
        z = self._zoom
        cx, cy = vw / 2.0, vh / 2.0
        return QRectF(cx + (base.x() - cx) * z + self._pan.x(),
                      cy + (base.y() - cy) * z + self._pan.y(),
                      base.width() * z, base.height() * z)

    def _left_empty(self) -> bool:
        return self._left is None or self._left.isNull()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            # 左联（原图窗口）任何时候单击都是导入图片 —— 不再要求它为空。
            # 记下按下点，松开时若没移动超过 4px 才算单击，那 4px 以上算拖动平移。
            if self._left_area().contains(e.position()):
                self._press_empty = e.position()
                e.accept()
                return
            self._press = e.position()
            self._pan0 = QPointF(self._pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()

    def mouseMoveEvent(self, e):
        if self._press is None:
            on = self._left_area().contains(e.position())
            cur = (Qt.CursorShape.PointingHandCursor if on
                   else Qt.CursorShape.ArrowCursor)
            if self.cursor().shape() != cur:
                self.setCursor(cur)
            if on != self._hover_left:
                self._hover_left = on
                self.update()
            return
        if self._press is not None:
            d = e.position() - self._press
            self._pan = QPointF(self._pan0.x() + d.x(), self._pan0.y() + d.y())
            self._clamp_pan()
            self._sync_bars()
            self.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._adjust_mode:
            if self._drag_from is not None:
                d = e.position() - self._drag_from
                self._drag_from = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                self.person_dragged.emit(d.x(), d.y(), "end")
                e.accept()
            return
        if self._press_empty is not None:
            moved = e.position() - self._press_empty
            was_click = abs(moved.x()) < 4 and abs(moved.y()) < 4
            self._press_empty = None
            if was_click:
                self.import_requested.emit()
            e.accept()
            return
        if self._press is not None:
            moved = (e.position() - self._press)
            self._press = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            e.accept()

    def mouseDoubleClickEvent(self, e):
        self.reset_view()
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_bars()

    def leaveEvent(self, e):
        if self._hover_left:
            self._hover_left = False
            self.update()
        super().leaveEvent(e)

    # ---------- 拖入文件
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._drag_over = True
            self.update()
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._drag_over = False
        self.update()

    def dropEvent(self, e):
        self._drag_over = False
        self.update()
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.files_dropped.emit(paths)

    def set_images(self, left: QPixmap | None, right: QPixmap | None):
        self._left = left
        self._right = right
        # 左联空着 → 手型（点它导入）；有图 → 抓手（可拖动平移）
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._left_empty()
                       else Qt.CursorShape.OpenHandCursor)
        self._update_bars()
        self.update()

    def set_titles(self, left: str, right: str):
        self._lt, self._rt = left, right
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._drag_over:
            p.fillRect(self.rect(), c(T.CANVAS))
            p.setPen(QPen(c(T.INK), 1.5, Qt.PenStyle.DashLine))
            p.setBrush(c("#0F1720", 0.03))
            p.drawRoundedRect(QRectF(8, 8, self.width() - 16, self.height() - 16), 10, 10)
            p.setPen(c(T.INK))
            p.setFont(f(12, 500))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "松开即可导入")
            p.end()
            return
        p.fillRect(self.rect(), c(T.CANVAS))
        n = 2
        gap = 16
        pad = 20
        mr, mb = self._view_margins()
        vw, vh = self.width() - mr, self.height() - mb
        w = (vw - pad * 2 - gap) / n
        base = [QRectF(pad, 30, w, vh - 30 - 30),
                QRectF(pad + w + gap, 30, w, vh - 30 - 30)]
        # 缩放 + 平移：以两联整体中心为基准放大，再叠加拖动的位移
        z = self._zoom
        cx, cy = vw / 2.0, vh / 2.0     # 以两联整体中心为缩放基准

        def zoomed(a: QRectF) -> QRectF:
            return QRectF(cx + (a.x() - cx) * z + self._pan.x(),
                          cy + (a.y() - cy) * z + self._pan.y(),
                          a.width() * z, a.height() * z)

        areas = [zoomed(a) for a in base]
        # 纸张圆角与边框不随缩放变粗，按同一系数换算
        rad, pen_w = 8.0 * z, max(1.0, 1.0 * min(z, 2.0))
        for i, (area, pix, title) in enumerate(
            ((areas[0], self._left, self._lt), (areas[1], self._right, self._rt))
        ):
            p.setPen(c(T.TEXT_SUB))
            p.setFont(f(11, 500))
            p.drawText(QRectF(area.x(), 6, area.width(), 20),
                       int(Qt.AlignmentFlag.AlignCenter), title)
            # 纸张
            p.setPen(QPen(c(T.BORDER), pen_w))
            p.setBrush(c(T.PAPER))
            p.drawRoundedRect(area, rad, rad)
            if pix is None or pix.isNull():
                if i == 0:
                    # 左联空态：虚线卡片 + 加号 + 「点击此处导入图片」
                    cw, ch = min(230.0, area.width() - 24), 96.0
                    card = QRectF(area.center().x() - cw / 2,
                                  area.center().y() - ch / 2, cw, ch)
                    hot = self._press_empty is not None or self._hover_left
                    p.setPen(QPen(c(T.INK if hot else T.BORDER_STRONG),
                                  1.3, Qt.PenStyle.DashLine))
                    p.setBrush(c(T.SURFACE, 0.5))
                    p.drawRoundedRect(card, 9, 9)
                    ic = QRectF(card.center().x() - 11, card.top() + 14, 22, 22)
                    draw_icon(p, "plus", ic, c(T.TEXT_SUB if hot else T.TEXT_FAINT), 1.8)
                    p.setPen(c(T.TEXT_2 if hot else T.TEXT_SUB))
                    p.setFont(f(12, 500))
                    p.drawText(QRectF(card.left(), ic.bottom() + 6, card.width(), 20),
                               int(Qt.AlignmentFlag.AlignCenter), self._placeholder)
                else:
                    p.setPen(c(T.TEXT_FAINT))
                    p.setFont(f(12))
                    p.drawText(area, int(Qt.AlignmentFlag.AlignCenter),
                               self._rt or "效果预览")
                continue
            aw = area.width() - 24 * z
            ah = area.height() - 24 * z
            s = min(aw / pix.width(), ah / pix.height(), z)
            iw, ih = pix.width() * s, pix.height() * s
            tr = QRectF(area.center().x() - iw / 2, area.center().y() - ih / 2, iw, ih)
            p.setClipRect(QRectF(0, 0, vw, vh))
            p.setClipRect(area.adjusted(4, 4, -4, -4), Qt.ClipOperation.IntersectClip)
            p.drawPixmap(tr.toRect(), pix)
            p.setClipping(False)
        p.end()


class PageHeader(QWidget):
    """页面顶部标题条：模块名 + 副标题 + 右侧操作区。"""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setFixedHeight(48)
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 16, 0)
        h.setSpacing(10)
        t = QLabel(title)
        t.setFont(f(16, 600))
        t.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
        h.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setFont(f(12))
            s.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
            h.addWidget(s)
        h.addStretch(1)
        self.actions = h

    def add_action(self, w: QWidget):
        self.actions.addWidget(w)
        return w


# ---------------------------------------------------------------- 进度与色块
class MiniProgress(QWidget):
    """状态条里的细长进度条：无文字，只有轨道与填充。"""

    def __init__(self, width: int = 300, height: int = 6, parent=None):
        super().__init__(parent)
        self.setFixedSize(width, height)
        self._v = 0
        self._m = 100

    def set_range(self, maximum: int):
        self._m = max(1, int(maximum))
        self._v = min(self._v, self._m)
        self.update()

    def set_value(self, v: int):
        self._v = max(0, min(int(v), self._m))
        self.update()

    def reset(self):
        self._v = 0
        self.update()

    def ratio(self) -> float:
        return self._v / float(self._m)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        rad = self.height() / 2.0
        p.setBrush(c(T.SURFACE_4))
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), rad, rad)
        w = self.width() * self.ratio()
        if w >= 1.0:
            p.setBrush(c(T.INK))
            p.drawRoundedRect(
                QRectF(0, 0, max(w, float(self.height())), self.height()), rad, rad)
        p.end()


class SwatchRow(QWidget):
    """一排可点选的色块。

    flex=False：固定尺寸，色块外描深色圈表示选中。
    flex=True ：撑满所在控件列，带输入框同款外框，色块等分铺开。
    """

    picked = Signal(int)

    def __init__(self, colors, current: int = -1, cell: int = 22, gap: int = 9,
                 flex: bool = False, height: int = 27, parent=None):
        super().__init__(parent)
        self._colors = [tuple(int(x) for x in rgb[:3]) for rgb in colors]
        self._cur = current
        self._cell = cell
        self._gap = gap
        self._flex = flex
        self._pad = 4.0
        if flex:
            self.setFixedHeight(height)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            n = max(1, len(self._colors))
            self.setFixedSize(n * cell + (n - 1) * gap + 6, cell + 6)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("点击色块直接切换底色")

    def current(self) -> int:
        return self._cur

    def set_current(self, i: int):
        if i != self._cur:
            self._cur = i
            self.update()

    def _cell_rect(self, i: int) -> QRectF:
        n = max(1, len(self._colors))
        if self._flex:
            pad = self._pad
            gap = 6.0
            w = max(6.0, (self.width() - 2 * pad - (n - 1) * gap) / n)
            h = self.height() - 2 * pad
            return QRectF(pad + i * (w + gap), pad, w, h)
        return QRectF(3 + i * (self._cell + self._gap), 3, self._cell, self._cell)

    def mouseReleaseEvent(self, e):
        pos = e.position()
        for i in range(len(self._colors)):
            if self._cell_rect(i).contains(pos):
                self._cur = i
                self.update()
                self.picked.emit(i)
                return

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._flex:
            p.setPen(QPen(c(T.BORDER_2), 1))
            p.setBrush(c(T.SURFACE))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1),
                              T.R_CTRL, T.R_CTRL)
        for i, rgb in enumerate(self._colors):
            r = self._cell_rect(i)
            if i == self._cur and not self._flex:
                p.setPen(QPen(c(T.INK), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(-2.2, -2.2, 2.2, 2.2), 6, 6)
            p.setPen(QPen(c(T.BORDER_2), 1))
            p.setBrush(QColor(*rgb))
            p.drawRoundedRect(r, 4, 4)
            if i == self._cur and self._flex:
                p.setPen(QPen(c(T.INK), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(1.2, 1.2, -1.2, -1.2), 3, 3)
        p.end()

class SlotField(QWidget):
    """印章槽：外观同输入框，右侧内嵌 ＋ / × 两个热区。

    picked  —— 点击主体，要求选择文件
    cleared —— 点击右上 ×，要求清除
    """

    picked = Signal()
    cleared = Signal()

    def __init__(self, placeholder: str = "未导入", parent=None):
        super().__init__(parent)
        self.setFixedHeight(T.CTRL_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._ph = placeholder
        self._text = ""
        self._hover = False

    def setText(self, t: str):
        self._text = t or ""
        self.update()

    def text(self) -> str:
        return self._text

    def clear(self):
        self._text = ""
        self.update()

    def _act_rect(self) -> QRectF:
        return QRectF(self.width() - 26, (self.height() - 16) / 2, 16, 16)

    def mouseReleaseEvent(self, e):
        if self._act_rect().contains(e.position()):
            if self._text:
                self.cleared.emit()
            else:
                self.picked.emit()
            return
        self.picked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(c(T.BORDER_2), 1))
        p.setBrush(c(T.SURFACE))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1),
                          T.R_CTRL, T.R_CTRL)
        txt = self._text or self._ph
        p.setPen(c(T.TEXT if self._text else T.TEXT_HINT))
        p.setFont(f(12))
        p.drawText(QRectF(10, 0, self.width() - 40, self.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), txt)
        col = T.TEXT_SUB if self._text else T.TEXT_HINT
        draw_icon(p, "close" if self._text else "plus", self._act_rect(), c(col), 1.5)
        p.end()


class ThemeSwatch(QWidget):
    """导航轨底部的主题按钮：方形圆角、底色永远等于当前主题色，点击轮换。"""

    clicked = Signal()

    def __init__(self, size: int = 40, parent=None):
        super().__init__(parent)
        self._hover = False
        self._press = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._sync_tip()
        theme_bus.changed.connect(self._on_theme)

    def _sync_tip(self):
        i = theme_index()
        nxt = THEMES[(i + 1) % len(THEMES)]["name"]
        self.setToolTip("当前主题：%s\n点击切换到「%s」" % (THEMES[i]["name"], nxt))

    def _on_theme(self, _idx):
        self._sync_tip()
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._press = False
        self.update()

    def mousePressEvent(self, e):
        self._press = True
        self.update()

    def mouseReleaseEvent(self, e):
        was = self._press
        self._press = False
        self.update()
        if was and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        bg = T.INK_PRESS if self._press else (T.INK_HOVER if self._hover else T.INK)
        p.setPen(QPen(c(_mix(bg, "#000000", 0.12)), 1))
        p.setBrush(c(bg))
        p.drawRoundedRect(r, 10, 10)
        s = self.width() - 22
        draw_icon(p, "theme", QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s),
                  c(T.INK_FG), 1.5)
        p.end()


def fit_label_columns(root) -> int:
    """把一页里所有 Row 的标签列收成「最宽标签」的宽度。

    标签是右对齐的，列越宽、字越短，左边空得越多，整块看起来就越往右偏。
    统一按最宽的那个标签定列宽，左边空白最小、且所有卡片共用同一条竖线。
    """
    rows = [w for w in root.findChildren(Row) if w.isVisibleTo(root)]
    if not rows:
        return 66
    fm = QFontMetrics(f(12))
    widest = max((fm.horizontalAdvance(r.label.text()) for r in rows), default=0)
    w = max(46, min(84, widest + 2))
    for r in rows:
        r.label.setFixedWidth(w)
    return w
