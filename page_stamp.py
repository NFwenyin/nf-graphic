# -*- coding: utf-8 -*-
"""盖章页：预览画布 + 参数检查器"""
from __future__ import annotations

import io
import math
import os

import fitz
import numpy as np
from PIL import Image, ImageChops, ImageEnhance
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from nfcore import (
    T, CheckRow, ComboField, FlatButton, IconButton, NumField, btn_row_full,
    Row, ScrollBar, Section, Segment, TextField, c, draw_icon, engine, f,
    icon_pix, pil_to_pix, style_box, SlotField, SliderField,
)

# 「尺寸」预设下拉的序号 -> 直径(cm)；0 是「自定义」，不参与换算
PRESET_CM = {0: None, 1: 4.2, 2: 3.8, 3: 4.0, 4: 2.0}

SEAL_NAMES = {1: "骑缝章 1", 2: "骑缝章 2", 3: "尾页甲方", 4: "尾页乙方",
              5: "首页甲方", 6: "首页乙方"}

SEAL_ROWS = [
    (1, "骑缝章 1"),
    (2, "骑缝章 2"),
    (5, "首页甲方"),
    (6, "首页乙方"),
    (3, "尾页甲方"),
    (4, "尾页乙方"),
]


def pair_row(l1, w1, l2, w2, label_w=52):
    """双列参数行：左标签+控件 右标签+控件，等宽平分。"""
    row = QWidget()
    row.setStyleSheet("background:transparent;")
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    for lb, w in ((l1, w1), (l2, w2)):
        q = QLabel(lb)
        q.setFont(f(12))
        q.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        q.setFixedWidth(label_w)
        q.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        h.addWidget(q)
        h.addWidget(w, 1)
    return row


class StampModel:
    """盖章几何与状态（移植自 v7 业务逻辑，去除 Tk 依赖）。"""

    def __init__(self):
        # CM / MM 只是两个单位换算常量（1cm / 1mm 对应的 PDF 点数）。
        # 原先为取这两个值调了 engine()，会在启动瞬间把 563KB 的 nf_engine.py
        # 整包加载进来（实测 309ms），是冷启动慢的主因。
        # 这里直接内联同值常量，引擎推迟到真正盖章/渲染时才加载。
        self.CM = 72.0 / 2.54
        self.MM = 72.0 / 25.4
        self.pdf_path = None
        self.doc = None
        self.page = 0
        self.seals = {}          # idx -> dict(img=RGBA, w=, h=, x=, y=, scale=1.0)
        self.seal_cm = 4.0
        self.split_mode = True   # 骑缝章
        self.left_mm = 30.0
        self.right_mm = 0.0
        self.gap_mm = 50.0
        self.range_text = ""
        self.contrast = 100.0
        self.deepen = 0.0
        self.opacity = 100.0     # 印章透明度（%）：100 = 原样，越小越淡

    # ---------- 基础
    @property
    def page_count(self) -> int:
        return self.doc.page_count if self.doc else 0

    def page_size(self, i=None):
        if not self.doc:
            return 0.0, 0.0
        r = self.doc[i if i is not None else self.page].rect
        return r.width, r.height

    def open_pdf(self, path: str):
        if self.doc:
            try:
                self.doc.close()
            except Exception:
                pass
        self.doc = fitz.open(path)
        self.pdf_path = path
        self.page = 0
        for s in self.seals.values():
            s["x"] = s["y"] = 0.0
        self.snap_all()

    # ---------- 尺寸
    def has(self, idx: int) -> bool:
        return idx in self.seals

    def seal_dims(self, idx: int):
        s = self.seals.get(idx)
        if not s or s["w"] <= 0 or s["h"] <= 0:
            return 0.0, 0.0
        d = self.seal_cm * self.CM * s.get("scale", 1.0)
        k = d / max(s["w"], s["h"])
        return s["w"] * k, s["h"] * k

    def box(self, idx: int):
        s = self.seals.get(idx)
        if not s:
            return None
        w, h = self.seal_dims(idx)
        if w <= 0:
            return None
        return (s["x"], s["y"], s["x"] + w, s["y"] + h)

    def group_boxes(self):
        return [b for b in (self.box(2), self.box(1)) if b]

    # ---------- 吸附
    def snap_main(self):
        pw, ph = self.page_size(0)
        if not pw or not self.seals:
            return
        right = pw - self.right_mm * self.MM
        bottom = ph - self.left_mm * self.MM
        # 骑缝章与普通盖章共用同一套落位（右下角贴边、两枚上下相邻），
        # 位置由「右边距/下边距/章间距」三个参数决定，不要在代码里另算。
        if self.has(2):
            w2, h2 = self.seal_dims(2)
            self.seals[2]["x"] = right - w2
            self.seals[2]["y"] = bottom - h2
        if self.has(1):
            w1, h1 = self.seal_dims(1)
            self.seals[1]["x"] = right - w1
            if self.has(2):
                self.seals[1]["y"] = self.seals[2]["y"] - self.gap_mm * self.MM - h1
            else:
                self.seals[1]["y"] = bottom - h1

    def snap_tail(self, idx=None):
        pw, ph = self.page_size(0)
        if not pw:
            return
        bottom = ph - 40.0 * self.MM
        if self.has(3) and idx in (None, 3):
            _, h1 = self.seal_dims(3)
            self.seals[3]["x"] = 30.0 * self.MM
            self.seals[3]["y"] = bottom - h1
        if self.has(4) and idx in (None, 4):
            w2, h2 = self.seal_dims(4)
            self.seals[4]["x"] = pw - 30.0 * self.MM - w2
            self.seals[4]["y"] = bottom - h2

    def snap_head(self, idx=None):
        pw, ph = self.page_size(0)
        if not pw:
            return
        top = 40.0 * self.MM
        if self.has(5) and idx in (None, 5):
            self.seals[5]["x"] = 25.0 * self.MM
            self.seals[5]["y"] = top
        if self.has(6) and idx in (None, 6):
            h1 = self.seal_dims(5)[1] if self.has(5) else self.seal_dims(6)[1]
            self.seals[6]["x"] = 25.0 * self.MM
            self.seals[6]["y"] = top + h1 + 10.0 * self.MM

    def snap_all(self):
        self.snap_main()
        self.snap_tail()
        self.snap_head()

    def resize_keep_anchor(self, old_cm: float):
        """改直径时保留位置，但必须把章收回页面内。

        做法：以「改前的中心点」为锚放大/缩小；放大后若越出页面边界，
        就沿越界方向拉回来贴边（右/下越界贴右边距与下边距，
        左/上越界贴 0），不让章跑到纸外。

        snap_* 会整体覆写 x/y，把用户拖过的位置冲掉，所以这里不能用它们。
        """
        if old_cm <= 0:
            return
        pw, ph = self.page_size()
        for idx, st in self.seals.items():
            w_old, h_old = self._dims_at(idx, old_cm)
            cx = st["x"] + w_old / 2.0
            cy = st["y"] + h_old / 2.0
            w_new, h_new = self.seal_dims(idx)
            x = cx - w_new / 2.0
            y = cy - h_new / 2.0
            if pw > 0 and ph > 0:
                # 右边与下边用「边距」约束，左边与上边至少不越过纸边
                max_x = pw - self.right_mm * self.MM - w_new
                max_y = ph - self.left_mm * self.MM - h_new
                x = max(0.0, min(x, max_x)) if max_x >= 0 else 0.0
                y = max(0.0, min(y, max_y)) if max_y >= 0 else 0.0
            st["x"] = x
            st["y"] = y

    def _dims_at(self, idx: int, cm: float):
        """按指定直径算某枚章的宽高（不改状态）。"""
        st = self.seals.get(idx)
        if not st or st["w"] <= 0 or st["h"] <= 0:
            return 0.0, 0.0
        d = cm * self.CM * st.get("scale", 1.0)
        k = d / max(st["w"], st["h"])
        return st["w"] * k, st["h"] * k

    # ---------- 盖章范围
    def stamp_indices(self):
        if self.split_mode:
            return None
        eng = engine()
        pages = eng._parse_range_text(self.range_text, self.page_count)
        if pages is None:
            return None
        return {p - 1 for p in pages}

    def is_stamped(self, i: int) -> bool:
        idx = self.stamp_indices()
        return True if idx is None else (i in idx)

    def placements(self, i: int):
        out = []
        if self.is_stamped(i):
            for idx in (2, 1):
                b = self.box(idx)
                if b is None:
                    continue
                img = self.seals[idx]["img"]
                if self.split_mode:
                    n = max(1, self.page_count)
                    sw = (b[2] - b[0]) / n
                    rect = (b[2] - sw, b[1], b[2], b[3])
                    img = self._strip(idx, i)
                else:
                    rect = b
                out.append((rect, img))
        if self.page_count and i == self.page_count - 1:
            for idx in (3, 4):
                b = self.box(idx)
                if b:
                    out.append((b, self.seals[idx]["img"]))
        if self.page_count and i == 0:
            for idx in (5, 6):
                b = self.box(idx)
                if b:
                    out.append((b, self.seals[idx]["img"]))
        return out

    def _ink_bbox(self, rgba):
        """印章实际墨迹的水平范围（去掉四周透明/白底留白）。

        骑缝章若按整张图片宽度均分，圆形印章的左右两侧留白会白占几条：
        15 页时第 1–3 页和第 14–15 页切出来的全是空白，看着像"没盖"。
        按墨迹范围切，每一页都能分到章体的有效部分。
        结果按 (idx, size) 缓存，避免每次重绘都扫一遍像素。
        """
        key = (id(rgba), rgba.size)
        cache = self.__dict__.setdefault("_ink_cache", {})
        if key in cache:
            return cache[key]
        box = (0, 0, rgba.width, rgba.height)
        # 载入时已裁过边；这里再兜一层（老数据/外部调用）用同一套判定
        try:
            import numpy as np
            a = np.asarray(rgba.getchannel("A"), dtype=np.uint8)
            h, w = a.shape

            def _cols_span(mask):
                cols = np.where(mask.sum(axis=0) > 0)[0]
                return (int(cols[0]), int(cols[-1]) + 1) if cols.size else None

            span = None
            # 通道 1：抠图后的透明边缘——按 alpha 真实墨迹收紧（最准）
            if a.min() < 250:      # 确实带透明通道
                span = _cols_span(a > 16)

            # 通道 2：白底印章（alpha 全不透明）——退化为"非白像素"
            if span is None:
                rgb = np.asarray(rgba.convert("RGB"), dtype=np.uint8)
                nonwhite = rgb.min(axis=2) < 235
                span = _cols_span(nonwhite)

            if span:
                x0, x1 = span
                # 两侧各留一点余量，避免把章的细边切掉
                pad = max(1, int((x1 - x0) * 0.01))
                box = (max(0, x0 - pad), 0, min(w, x1 + pad), h)
        except Exception:
            pass
        cache[key] = box
        return box

    def _strip(self, idx, i):
        rgba = self.seals[idx]["img"]
        x0, _y0, x1, _y1 = self._ink_bbox(rgba)
        w = max(1, x1 - x0)
        h = rgba.height
        n = max(1, self.page_count)
        left = x0 + int(round(i * w / n))
        right = x0 + int(round((i + 1) * w / n))
        if right <= left:
            right = left + 1
        return rgba.crop((left, 0, min(right, rgba.width), h))

    # ---------- 增强
    @staticmethod
    def _hue_lut(gamma: float):
        """gamma 压暗 LUT：gamma>1 输出更暗（数值变小），0 保持不变。"""
        if gamma <= 1.0:
            return None
        return [max(0, min(255, int(round(255 * ((i / 255.0) ** gamma)))))
                for i in range(256)]

    def _dominant_hue(self):
        """判断印章主色：红章加深红像素、蓝章加深蓝像素。
        读的是当前导入印章的平均色（先按 alpha 加权），不猜参数。"""
        acc = {"R": 0.0, "B": 0.0}
        col = {"R": 0.0, "B": 0.0}
        for s in self.seals.values():
            try:
                im = s["img"].convert("RGBA")
                im.thumbnail((64, 64), Image.BILINEAR)
                a = np.asarray(im, dtype=np.float32) / 255.0
                al = a[..., 3]
                tot = float(al.sum())
                if tot <= 1e-6:
                    continue
                r, g, b = a[..., 0], a[..., 1], a[..., 2]
                red = np.clip(r - np.maximum(g, b), 0, 1)
                blu = np.clip(b - np.maximum(r, g), 0, 1)
                col["R"] += float((red * al).sum() / tot)
                col["B"] += float((blu * al).sum() / tot)
                acc["R"] += float((r * al).sum() / tot)
                acc["B"] += float((b * al).sum() / tot)
            except Exception:
                continue
        if col["R"] <= 1e-6 and col["B"] <= 1e-6:
            # 抠图后红/蓝差值为 0（灰度章、黑章）：退化为「哪个通道更亮」
            return "R" if acc["R"] >= acc["B"] else "B"
        return "R" if col["R"] >= col["B"] else "B"

    def _hue_mask(self, rgb):
        """主色像素掩膜（L 图，255=主色 / 0=其它），按印章主色返回。
        红章：R 明显高于 G、B 的像素；蓝章：B 明显高于 R、G 的像素。
        白底与灰黑三通道接近，自然落在 0，不会被重压。"""
        r, g, b = rgb.split()
        try:
            if self._dominant_hue() == "B":
                diff = ImageChops.subtract(b, ImageChops.lighter(r, g))
            else:
                diff = ImageChops.subtract(r, ImageChops.lighter(g, b))
        except Exception:
            return Image.new("L", rgb.size, 255)
        # 差值 0–255 → 掩膜：低于 18 视为「非主色」，高于 60 视为「纯主色」
        return diff.point(lambda v: 255 if v >= 60 else (v * 255 // 60 if v >= 18 else 0))

    def enhance(self, img):
        """对比度 + 加深。加深按印章主色分通道压：
        红章只压红通道（红色像素变深），蓝章只压蓝通道，
        黑/灰像素几乎不动——避免「勾了加深却看不出变化」。"""
        cf = max(0.5, min(2.0, self.contrast / 100.0))
        dp = max(0.0, min(100.0, self.deepen)) / 100.0
        op0 = max(0.0, min(100.0, self.opacity)) / 100.0
        if abs(cf - 1.0) < 1e-6 and dp <= 0.0 and op0 >= 1.0:
            return img
        has_a = img.mode in ("RGBA", "LA") or "transparency" in img.info
        alpha = img.getchannel("A") if has_a else None
        rgb = img.convert("RGB")
        if abs(cf - 1.0) >= 1e-6:
            rgb = ImageEnhance.Contrast(rgb).enhance(cf)
        if dp > 0:
            # 加深分两步，避免「整通道压暗 → 灰黑一起变黑、红变暗红发黑」：
            #   1) 主色通道按像素重压：红章压 R、蓝章压 B，让红更红、蓝更蓝；
            #      G/B（蓝章的 R/G）保持不动，颜色不会被压成灰。
            #   2) 灰黑（非主色像素）只做轻微整体压暗，符合「少量加深」。
            g_main = 1.0 + 1.0 * dp
            g_side = 1.0 + 0.12 * dp
            mask = self._hue_mask(rgb)
            r, g, b = rgb.split()
            lut_main = self._hue_lut(g_main)
            lut_side = self._hue_lut(g_side)
            if self._dominant_hue() == "B":
                # 蓝章：B 重压；R/G 只在非主色处轻压
                b_heavy = b.point(lut_main) if lut_main else b
                b = Image.composite(b_heavy, b.point(lut_side) if lut_side else b, mask)
                if lut_side:
                    r, g = r.point(lut_side), g.point(lut_side)
            else:
                # 红章：R 重压；G/B 只在非主色处轻压
                r_heavy = r.point(lut_main) if lut_main else r
                r = Image.composite(r_heavy, r.point(lut_side) if lut_side else r, mask)
                if lut_side:
                    g, b = g.point(lut_side), b.point(lut_side)
            rgb = Image.merge("RGB", (r, g, b))
        op = max(0.0, min(100.0, self.opacity)) / 100.0
        if alpha is None:
            # 没有 alpha（白底图）又要调透明：先补一条全不透明通道再统一缩放
            if op >= 1.0:
                return rgb
            alpha = Image.new("L", rgb.size, 255)
        if op < 1.0:
            # 透明度就是按比例缩 alpha：100% 原样，50% 半透，0% 全透明
            alpha = alpha.point(lambda v: int(v * op))
        # 用 merge 而不是 putalpha：32 位图上 putalpha 会把第 1 通道写坏，
        # 出现「灰色变红」的脏像素。
        r2, g2, b2 = rgb.split()
        return Image.merge("RGBA", (r2, g2, b2, alpha))

    # ---------- 导出
    def export(self, out_dir: str) -> str:
        eng = engine()
        if not self.doc:
            raise RuntimeError("请先导入要盖章的 PDF 文件。")
        if not self.seals:
            raise RuntimeError("请先导入至少一枚印章图片。")
        base = os.path.splitext(os.path.basename(self.pdf_path))[0]
        suffix = "_签章.pdf" if self.split_mode else "_盖章.pdf"
        out = self._unique(os.path.join(out_dir, base + suffix))
        enhance_on = ((abs(self.contrast - 100.0) > 1e-6) or self.deepen > 0
                      or abs(getattr(self, "opacity", 100.0) - 100.0) > 1e-6)
        src = fitz.open(self.pdf_path)
        out_doc = fitz.open()
        try:
            for i in range(src.page_count):
                page = src[i]
                pw, ph = page.rect.width, page.rect.height
                op = out_doc.new_page(width=pw, height=ph)
                if enhance_on:
                    img = self.enhance(eng._pixmap_image(page, 200 / 72))
                    buf = io.BytesIO()
                    img.save(buf, format="PNG", optimize=True)
                    op.insert_image(fitz.Rect(0, 0, pw, ph), stream=buf.getvalue())
                else:
                    op.show_pdf_page(fitz.Rect(0, 0, pw, ph), src, i)
                for (sl, st, sr, sb), strip in self.placements(i):
                    rect = fitz.Rect(sl, st, sr, sb)
                    if rect.width <= 0 or rect.height <= 0:
                        continue
                    buf = io.BytesIO()
                    strip.save(buf, format="PNG")
                    op.insert_image(rect, stream=buf.getvalue(), overlay=True)
            eng._pdf_save_with_dpi(out_doc, out)
        finally:
            out_doc.close()
            src.close()
        return out

    @staticmethod
    def _unique(path: str) -> str:
        if not os.path.exists(path):
            return path
        root, ext = os.path.splitext(path)
        i = 1
        while True:
            p = "%s(%d)%s" % (root, i, ext)
            if not os.path.exists(p):
                return p
            i += 1


# ------------------------------------------------------------------ 画布
class StampCanvas(QWidget):
    moved = Signal()
    zoom_changed = Signal(int)
    # 还没载入 PDF 时，单击画布就是要导入「待盖 PDF」
    import_requested = Signal()
    # 已载入 PDF 时，单击画布左半 / 右半 = 上一页 / 下一页
    page_step = Signal(int)

    def __init__(self, model: StampModel, parent=None):
        super().__init__(parent)
        self.m = model
        self._pix: QPixmap | None = None
        self._img_pt = None      # (w,h) of rendered page in pt
        self._scale = 1.0
        self._zoom_rel = 1.0     # 相对「适配」的缩放倍率
        self._off = QPointF(0, 0)
        self._pan = QPointF(0, 0)   # 放大后拖动平移的位移
        self._drag = None        # ("single"|"scale", idx, ...)
        self._press_empty = None # 空态下按下的位置（用于判断是单击还是拖动）
        self._hover_empty = False
        self._hover = False
        self._sel = None         # 当前选中的印章
        self._scale_edit = None  # 双击进入缩放的印章
        self._moved = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(200, 200)
        # 放大后纸张超出可视区：右侧/底部出现滚动条，被裁掉的部分能拖出来
        self.vbar = ScrollBar(True, self)
        self.hbar = ScrollBar(False, self)
        self.vbar.moved.connect(lambda v: self._scroll_to(v, None))
        self.hbar.moved.connect(lambda v: self._scroll_to(None, v))
        self.vbar.hide()
        self.hbar.hide()

    def refresh(self, force: bool = False):
        if not self.m.doc:
            self._pix = None
            self._img_pt = None
            self.update()
            return
        try:
            page = self.m.doc[self.m.page]
            zoom = 150 / 72.0
            img = engine()._pixmap_image(page, zoom)
            self._pix = pil_to_pix(img.convert("RGB"))
            self._img_pt = (page.rect.width, page.rect.height)
        except Exception:
            self._pix = None
        self._update_bars()
        self.update()

    # 坐标换算
    def _bars_pad(self):
        """可视区让位：右/下给滚动条轨道，左/上也留同样留白，四边对称。"""
        return 12, 12

    def fit_scale(self):
        if not self._img_pt:
            return 1.0
        pw, ph = self._img_pt
        mr, mb = self._bars_pad()
        return max(0.01, min((self.width() - 2 * mr - 32) / pw,
                             (self.height() - 2 * mb - 32) / ph))

    def _geom(self):
        """返回 (每 pt 像素数, 页面左上角屏幕坐标)。"""
        if not self._img_pt:
            self._scale, self._off = 1.0, QPointF(0, 0)
            return 1.0, self._off
        mr, mb = self._bars_pad()
        base = self.fit_scale() * self._zoom_rel
        pw, ph = self._img_pt
        off = QPointF(mr + (self.width() - 2 * mr - pw * base) / 2 + self._pan.x(),
                      mb + (self.height() - 2 * mb - ph * base) / 2 + self._pan.y())
        self._scale, self._off = base, off
        return base, off

    def _clamp_pan(self):
        """纸张不能被拖离视口：最多拖到边缘对齐，保证上下每块内容都够得着。"""
        if not self._img_pt:
            self._pan = QPointF(0, 0)
            return
        mr, mb = self._bars_pad()
        pw, ph = self._img_pt
        base = self.fit_scale() * self._zoom_rel
        lim_x = max(0.0, (pw * base - (self.width() - 2 * mr)) / 2.0 + 4)
        lim_y = max(0.0, (ph * base - (self.height() - 2 * mb)) / 2.0 + 4)
        self._pan = QPointF(max(-lim_x, min(lim_x, self._pan.x())),
                            max(-lim_y, min(lim_y, self._pan.y())))

    def _content_size(self):
        if not self._img_pt:
            return 0.0, 0.0, 0.0, 0.0
        mr, mb = self._bars_pad()
        pw, ph = self._img_pt
        base = self.fit_scale() * self._zoom_rel
        return pw * base, ph * base, self.width() - 2 * mr, self.height() - 2 * mb

    def _layout_bars(self):
        """滚动条贴住画布右/下边缘并内缩 4px：悬浮细条，不通栏抢视线。"""
        vw, vh = self.width(), self.height()
        inset = 4
        self.vbar.setGeometry(vw - 12 - inset, inset, 12,
                              vh - 2 * inset - (12 if self.hbar.isVisible() else 0))
        self.hbar.setGeometry(inset, vh - 12 - inset,
                              vw - 2 * inset - (12 if self.vbar.isVisible() else 0), 12)

    def _update_bars(self):
        w, h, aw, ah = self._content_size()
        has = w > 0
        need_v = has and h > ah + 0.5
        need_h = has and w > aw + 0.5
        if self.vbar.isVisible() != need_v:
            self.vbar.setVisible(need_v)
        if self.hbar.isVisible() != need_h:
            self.hbar.setVisible(need_h)
        self._clamp_pan()
        self._sync_bars()
        self._layout_bars()

    def _sync_bars(self):
        w, h, aw, ah = self._content_size()
        if w <= 0:
            return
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
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_bars()

    def to_pt(self, pos: QPointF):
        base, off = self._geom()
        return ((pos.x() - off.x()) / base, (pos.y() - off.y()) / base)

    def to_screen(self, rect):
        base, off = self._geom()
        x0, y0, x1, y1 = rect
        return QRectF(off.x() + x0 * base, off.y() + y0 * base,
                      (x1 - x0) * base, (y1 - y0) * base)

    def set_zoom_rel(self, rel: float, anchor=None):
        old = self._zoom_rel
        self._zoom_rel = max(0.3, min(8.0, rel))
        # 以鼠标为锚点缩放：指着的那块内容不跑（不传锚点则按视口中心）
        if anchor is not None and old > 0:
            k = self._zoom_rel / old
            cx, cy = self.width() / 2.0, self.height() / 2.0
            self._pan = QPointF(
                anchor.x() - cx - (anchor.x() - cx - self._pan.x()) * k,
                anchor.y() - cy - (anchor.y() - cy - self._pan.y()) * k)
        self.zoom_changed.emit(int(round(self._zoom_rel * 100)))
        self._update_bars()
        self.update()

    def zoom_step(self, up: bool):
        self.set_zoom_rel(self._zoom_rel * (1.15 if up else 1 / 1.15))

    def fit(self):
        self._pan = QPointF(0, 0)
        self.set_zoom_rel(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), c(T.CANVAS))
        if not self._pix:
            cw = min(420.0, max(240.0, self.width() * 0.52))
            card = QRectF((self.width() - cw) / 2,
                          (self.height() - 156) / 2, cw, 156)
            hot = self._hover_empty or self._press_empty is not None
            # 虚线卡片：明确「点这里就能导入」
            p.setPen(QPen(c(T.INK if hot else T.BORDER_STRONG),
                          1.4 if hot else 1.0, Qt.PenStyle.DashLine))
            p.setBrush(c(T.PAPER if hot else T.SURFACE, 0.6 if hot else 0.4))
            p.drawRoundedRect(card, 12, 12)
            ic = QRectF(card.center().x() - 27, card.top() + 20, 54, 54)
            p.setPen(QPen(c(T.BORDER_STRONG), 1))
            p.setBrush(c(T.SURFACE, 0.8))
            p.drawRoundedRect(ic, 14, 14)
            draw_icon(p, "stamp", ic.adjusted(13, 13, -13, -13),
                      c(T.TEXT_SUB if hot else T.TEXT_FAINT), 1.6)
            p.setPen(c(T.TEXT if hot else T.TEXT_SUB))
            p.setFont(f(13, 500))
            p.drawText(QRectF(card.left(), ic.bottom() + 12, card.width(), 22),
                       int(Qt.AlignmentFlag.AlignCenter), "还没有导入待盖 PDF")
            p.setPen(c(T.TEXT_SUB if hot else T.TEXT_HINT))
            p.setFont(f(12))
            p.drawText(QRectF(card.left(), ic.bottom() + 36, card.width(), 20),
                       int(Qt.AlignmentFlag.AlignCenter), "点击此处导入，或把 PDF 拖进来")
            p.end()
            return
        base, off = self._geom()
        pw, ph = self._img_pt
        pr = QRectF(off.x(), off.y(), pw * base, ph * base)
        for i, a in enumerate((0.05, 0.07, 0.10)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c("#0F1720", a))
            sp = 3 + i * 3
            p.drawRoundedRect(pr.adjusted(-sp, -sp + 4, sp, sp + 4), 8 + i, 8 + i)
        p.setPen(QPen(c(T.BORDER), 1))
        p.setBrush(c(T.PAPER))
        p.drawRect(pr)
        p.setClipRect(pr)
        p.drawPixmap(pr.toRect(), self._pix)
        p.setClipping(False)

        # 印章叠加（1/2 骑缝、3/4 尾页、5/6 首页，按当前页决定是否可见）
        for idx, s_ in self.m.seals.items():
            if not self._visible(idx):
                continue
            b = self.m.box(idx)
            if not b:
                continue
            dst = self.to_screen(b)
            if idx in (1, 2) and self.m.split_mode:
                n = max(1, self.m.page_count)
                sliver = dst.width() / n
                # 严格按 1/n 宽度画，绝不放大：章体必须留在自己的框内。
                # （之前为了"看得见"强行放大到 14px，结果竖条溢出了选中框。）
                sub = QRectF(dst.right() - sliver, dst.top(), sliver, dst.height())
                im = self.m._strip(idx, self.m.page)
                pm = pil_to_pix(im)
                p.drawPixmap(sub.toRect(), pm)
            else:
                p.drawPixmap(dst.toRect(), pil_to_pix(s_["img"]))

        self._paint_frame(p)
        p.end()

    # ---------- 选中框 / 缩放框
    def _visual_box(self, idx):
        """看得见的那块矩形。骑缝章按页数只画右侧一条竖条，框和命中都用这条。"""
        b = self.m.box(idx)
        if not b:
            return None
        if idx in (1, 2) and self.m.split_mode and self.m.page_count:
            n = max(1, self.m.page_count)
            sw = (b[2] - b[0]) / n
            return (b[2] - sw, b[1], b[2], b[3])
        return b

    def _paint_frame(self, p):
        idx = self._scale_edit if self._scale_edit is not None else self._sel
        if idx is None or not self._visible(idx):
            return
        b = self._visual_box(idx)
        if not b:
            return
        dst = self.to_screen(b)
        pen = QPen(c(T.INK), 1.4 if self._scale_edit is not None else 1.0)
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(dst)
        if self._scale_edit is not None:
            # 四角手柄：拖任一角等比缩放这一枚印章
            for cx, cy in ((dst.left(), dst.top()), (dst.right(), dst.top()),
                           (dst.left(), dst.bottom()), (dst.right(), dst.bottom())):
                p.setPen(QPen(c(T.SURFACE), 1.5))
                p.setBrush(c(T.INK))
                p.drawRect(QRectF(cx - 4.5, cy - 4.5, 9, 9))
        # 浮签：名称 + 当前实际边长（缩放时实时变化）
        scale = self.m.seals[idx].get("scale", 1.0)
        txt = "%s · %.1fcm" % (SEAL_NAMES[idx], self.m.seal_cm * scale)
        if self._scale_edit is not None:
            txt += " · 拖角点缩放"
        fm = QFontMetrics(f(10, 500))
        w = fm.horizontalAdvance(txt) + 14
        x = min(max(4.0, dst.center().x() - w / 2.0), max(4.0, self.width() - w - 4))
        y = dst.top() - 22
        if y < 4:
            y = dst.top() + 4
        chip = QRectF(x, y, w, 18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c(T.INK))
        p.drawRoundedRect(chip, 4, 4)
        p.setPen(c(T.INK_FG))
        p.setFont(f(10, 500))
        p.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), txt)

    # ---------- 交互
    def exit_scale(self):
        self._scale_edit = None
        self.update()

    def select(self, idx):
        """外部（导入签章后）指定当前选中的印章。"""
        self._sel = idx
        self._scale_edit = None
        self.update()

    def _visible(self, idx) -> bool:
        if idx not in self.m.seals or not self.m.doc:
            return False
        n = self.m.page_count
        if idx in (1, 2):
            return self.m.is_stamped(self.m.page)
        if idx in (3, 4):
            return n > 0 and self.m.page == n - 1
        return self.m.page == 0

    def _hits(self, pos):
        """命中列表：绘制上层的先返回（2 盖在 1 上 → 先 2 后 1）。"""
        pt = self.to_pt(pos)
        out = []
        for idx in (6, 5, 4, 3, 2, 1):
            if not self._visible(idx):
                continue
            b = self._visual_box(idx)
            if not b:
                continue
            if b[0] - 2 <= pt[0] <= b[2] + 2 and b[1] - 2 <= pt[1] <= b[3] + 2:
                out.append(idx)
        return out

    def _handle_at(self, pos):
        """缩放框四角手柄命中（屏幕 10px 容差）。"""
        if self._scale_edit is None:
            return None
        b = self._visual_box(self._scale_edit)
        if not b:
            return None
        dst = self.to_screen(b)
        for cx, cy in ((dst.left(), dst.top()), (dst.right(), dst.top()),
                       (dst.left(), dst.bottom()), (dst.right(), dst.bottom())):
            if abs(pos.x() - cx) <= 10 and abs(pos.y() - cy) <= 10:
                return (cx, cy)
        return None

    def _update_cursor(self, pos):
        if self._handle_at(pos) is not None:
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif self._hits(pos):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        self._moved = False
        # 空态（还没载入 PDF）：整块画布都是「点我导入」的入口
        if not self.m.doc:
            self._press_empty = pos
            e.accept()
            return
        # 缩放模式：按在角点手柄上 → 起拉缩放
        if self._handle_at(pos) is not None:
            idx = self._scale_edit
            b = self.m.box(idx)
            cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
            pt = self.to_pt(pos)
            d0 = math.hypot(pt[0] - cx, pt[1] - cy)
            self._drag = ("scale", idx, d0,
                          self.m.seals[idx].get("scale", 1.0), (cx, cy))
            return
        hits = self._hits(pos)
        if not hits:
            self._sel = None
            self._scale_edit = None
            # 空白处按住 = 平移画布（放大后靠它拖出上下被裁掉的部分）
            self._drag = ("pan", None, pos)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return
        # 优先拖「当前选中的那枚」；没选中才落到最上层那枚。
        # 这样拖动总是移动框住的那枚，不会因为落点相同而误拖另一枚。
        idx = self._sel if self._sel in hits else hits[0]
        if idx != self._scale_edit:
            self._scale_edit = None
        self._sel = idx
        # 单枚拖动（v8 行为）：1/2 即使落在同一位置也各拖各的，不再整组联动
        self._drag = ("single", idx, self.to_pt(pos))
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self.m.doc:
            # 空态：整块画布可点导入，鼠标进入给手型 + 高亮
            hot = not self._hover_empty
            if hot:
                self._hover_empty = True
                self.update()
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        if not self._drag:
            self._hover = bool(self._hits(pos))
            self._update_cursor(pos)
            self.update()
            return
        pt = self.to_pt(pos)
        kind = self._drag[0]
        if kind == "pan":
            _, _, start = self._drag
            d = pos - start
            self._drag = ("pan", None, pos)
            self._pan = QPointF(self._pan.x() + d.x(), self._pan.y() + d.y())
            self._clamp_pan()
            self._sync_bars()
            self.update()
            return
        if kind == "scale":
            _, idx, d0, s0, (cx, cy) = self._drag
            d = math.hypot(pt[0] - cx, pt[1] - cy)
            if d0 > 1e-6:
                self.m.seals[idx]["scale"] = max(0.15, min(6.0, s0 * d / d0))
                self._moved = True
            self.update()
            return
        _, idx, start = self._drag
        dx, dy = pt[0] - start[0], pt[1] - start[1]
        if abs(dx) > 0.2 or abs(dy) > 0.2:
            self._moved = True
        w, h = self.m.seal_dims(idx)
        pw, ph = self.m.page_size()
        s_ = self.m.seals[idx]
        s_["x"] = min(max(s_["x"] + dx, 0.0), max(0.0, pw - w))
        s_["y"] = min(max(s_["y"] + dy, 0.0), max(0.0, ph - h))
        self._drag = (kind, idx, pt)
        self.update()

    def mouseReleaseEvent(self, e):
        if getattr(self, "_press_empty", None) is not None:
            moved = e.position() - self._press_empty
            was_click = abs(moved.x()) < 4 and abs(moved.y()) < 4
            self._press_empty = None
            if was_click and not self.m.doc:
                self.import_requested.emit()
            e.accept()
            return
        if self._drag:
            kind = self._drag[0]
            self._drag = None
            if not self._moved:
                hits = self._hits(e.position())
                if len(hits) > 1 and self._sel in hits:
                    # 只点不拖且点中多枚重叠的章 → 轮换选中下一枚，
                    # 否则两枚章落在同一位置时，上面那枚会把下面那枚永远挡住
                    self._sel = hits[(hits.index(self._sel) + 1) % len(hits)]
                elif not hits:
                    # 只点不拖且点在空白处 → 按左右半边翻页。
                    # 左半边上一页、右半边下一页，鼠标不用跑到角落点按钮。
                    self.page_step.emit(
                        -1 if e.position().x() < self.width() / 2.0 else 1)
            if self._moved or kind == "scale":
                self.moved.emit()
            self._update_cursor(e.position())
        self.update()

    def leaveEvent(self, e):
        if self._hover_empty:
            self._hover_empty = False
            self.update()
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        """双击印章 → 出现缩放框（拖角点等比缩放）；双击空白 → 退出。"""
        hits = self._hits(e.position())
        self._drag = None
        if hits:
            self._sel = hits[0]
            self._scale_edit = hits[0]
        else:
            self._sel = None
            self._scale_edit = None
        self._update_cursor(e.position())
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._scale_edit = None
            self._drag = None
            self.update()
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if self._pix and self._img_pt and d:
            self.set_zoom_rel(self._zoom_rel * (1.12 if d > 0 else 1 / 1.12), e.position())


# ------------------------------------------------------------------ 页面
class StampPage(QWidget):
    def __init__(self, state, status, parent=None):
        super().__init__(parent)
        self.state = state
        self.status = status
        self.m = StampModel()
        self._seal_fields = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------- 画布列
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(self._canvas_toolbar())
        self.setAcceptDrops(True)
        self.canvas = StampCanvas(self.m)
        self.canvas.moved.connect(self._on_canvas_moved)
        self.canvas.zoom_changed.connect(
            lambda v: self.zoom_label.setText("%d%%" % v))
        # 预览窗口空态单击 → 选「待盖 PDF」
        self.canvas.import_requested.connect(self.pick_pdf)
        # 已载入 PDF 时，单击预览左半 / 右半 = 上一页 / 下一页
        self.canvas.page_step.connect(self._on_canvas_page_step)
        lv.addWidget(self.canvas, 1)
        # 翻页已移到预览窗右上角（见 _nav_group），此处不再占一条
        root.addWidget(left, 1)

        # ---------- 检查器
        root.addWidget(self._inspector())

        self._sync_empty()

    # ---------- 画布工具条
    def _canvas_toolbar(self) -> QWidget:
        w = QWidget()
        # 与右侧「参数检查器」标题行等高：两边的下边框才能连成一条横线
        w.setFixedHeight(T.HEAD_H)
        style_box(w, "background:%s;border-bottom:1px solid %s;" % (T.SURFACE, T.BORDER))
        h = QHBoxLayout(w)
        h.setContentsMargins(14, 0, 16, 0)
        h.setSpacing(4)

        b_fit = IconButton("image", 26, "适应画布")
        b_fit.clicked.connect(lambda: self.canvas.fit())
        h.addWidget(b_fit)
        b_out = IconButton("minus", 26, "缩小")
        b_out.clicked.connect(lambda: self.canvas.zoom_step(False))
        h.addWidget(b_out)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFont(f(11, 500, "Consolas"))
        self.zoom_label.setStyleSheet("color:%s;" % T.TEXT_SUB)
        self.zoom_label.setFixedWidth(40)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.zoom_label)
        b_in = IconButton("plus", 26, "放大")
        b_in.clicked.connect(lambda: self.canvas.zoom_step(True))
        h.addWidget(b_in)

        h.addSpacing(10)
        hint = QLabel("点击选中 · 拖动移位 · 双击印章缩放 · 滚轮缩放画布")
        hint.setFont(f(11))
        hint.setStyleSheet("color:%s;" % T.TEXT_FAINT)
        h.addWidget(hint)
        h.addStretch(1)
        # 翻页控件：原本在画布下方居中，现移到预览窗口右上角（toolbar 右端）
        h.addWidget(self._nav_group())
        return w

    # ---------- 翻页条
    def _nav_group(self) -> QWidget:
        """预览窗右上角的翻页组：首页 / 上一页 / 第 N 页 / 下一页 / 末页 / 跳至。"""
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        for icon, tip, fn in (("first", "首页", self.first_page),
                              ("chevron_left", "上一页", self.prev_page)):
            b = IconButton(icon, 24, tip)
            b.clicked.connect(fn)
            h.addWidget(b)
        self.page_label = QLabel("第 0 / 0 页")
        self.page_label.setFont(f(11))
        self.page_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
        self.page_label.setMinimumWidth(78)
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.page_label)
        for icon, tip, fn in (("chevron_right", "下一页", self.next_page),
                              ("last", "末页", self.last_page)):
            b = IconButton(icon, 24, tip)
            b.clicked.connect(fn)
            h.addWidget(b)
        # 跳至：跟在末尾，控件窄，不抢宽度
        jl = QLabel("跳至")
        jl.setFont(f(11))
        jl.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        h.addWidget(jl)
        self.jump_field = NumField("", "")
        self.jump_field.setFixedWidth(46)
        self.jump_field.editingFinished.connect(self._on_jump)
        h.addWidget(self.jump_field)
        # nav_hint 仍需存在（_sync_nav 会写它），这里用不可见占位承接
        self.nav_hint = QLabel("")
        self.nav_hint.hide()
        h.addWidget(self.nav_hint)
        return w

    def _on_jump(self):
        try:
            v = int(self.jump_field.value(1))
        except Exception:
            return
        self._goto(v - 1)

    # ---------- 检查器
    def _inspector(self) -> QWidget:
        wrap = QWidget()
        wrap.setFixedWidth(T.INSPECT_W)
        style_box(wrap, "background:%s;border-left:1px solid %s;" % ("#F2F5F8", T.BORDER))
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        head = QWidget()
        head.setFixedHeight(44)
        style_box(head, "background:%s;border-bottom:1px solid %s;" % (T.SURFACE, T.BORDER))
        hh = QHBoxLayout(head)
        hh.setContentsMargins(16, 0, 16, 0)
        lb = QLabel("参数检查器")
        lb.setFont(f(12, 600))
        lb.setStyleSheet("color:%s;" % T.TEXT_2)
        hh.addWidget(lb)
        hh.addStretch(1)
        chev = QLabel()
        chev.setPixmap(icon_pix("chevron_right", 12, T.TEXT_HINT, 1.6))
        chev.setStyleSheet("background:transparent;")
        hh.addWidget(chev)
        v.addWidget(head)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        # 原来 AlwaysOn：滚动条长期占 10px，内容区比卡片窄，
        # 表现为「右侧留白比左侧多一截」。改成按需出现，不需要时不占位。
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # 检查器宽度固定，内容一律自适应；禁止横向滚动，避免底部多出一条横条
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet(
            "QScrollArea{background:%s;border:none;}"
            "QScrollBar:vertical{background:%s;width:10px;margin:0;border-radius:5px;}"
            "QScrollBar::handle:vertical{background:%s;border-radius:5px;margin:2px;min-height:36px;}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}"
            % ("#F2F5F8", "#EEF1F5", T.BORDER_STRONG)
        )
        inner = QWidget()
        style_box(inner, "background:#F2F5F8;")
        iv = QVBoxLayout(inner)
        # 左右 12 与卡片内边距一致；上下 10/10、卡片间距 8：
        # 原来上下 12/20 + 间距 9，总高超出视口 16px，滚动条长期占着
        # 右侧 10px，视觉上就成了「右侧留白比左侧多一截」。
        iv.setContentsMargins(12, 9, 12, 9)
        # 卡片间距 6：小于卡片内行距 9，让「同一张卡里的行」更近、
        # 「不同卡之间」稍分开，避免用户看到「卡间距比行距还粗」的错觉。
        iv.setSpacing(6)

        self.sec_doc = self._card_source()
        self.sec_seal = self._card_seals()
        self.sec_mode = self._card_mode()
        self.sec_enh = self._card_enhance()
        iv.addWidget(self.sec_doc)
        iv.addWidget(self.sec_seal)
        iv.addWidget(self.sec_mode)
        iv.addWidget(self.sec_enh)
        iv.addStretch(1)

        sc.setWidget(inner)
        v.addWidget(sc, 1)

        # 翻页按钮固定在检查器最底部（不随卡片滚动）：
        # 原来它是滚动内容里的最后一张卡，参数一多就被挤到下面，
        # 得滚动才能点到。现在贴在面板底边常驻，翻页随时可点。
        v.addWidget(self._card_nav())
        # 底部那个「请导入印章图片 / 导出盖章 PDF」按钮已移除：
        # 导出统一走顶栏全局「导出文件」，这里再放一个只会重复。
        return wrap

    def _on_canvas_page_step(self, delta: int):
        """单击预览画布左/右半边：翻上一页 / 下一页。"""
        if delta < 0:
            self.prev_page()
        else:
            self.next_page()

    def _card_nav(self) -> Section:
        """右下角翻页卡：上一页 / 下一页两个黑色按钮，与右上角翻页组同一套功能。"""
        # 空标题：这张卡贴在检查器最底部，按钮本身就写着「上一页 / 下一页」，
        # 再加一行「翻页」标题会让上方留白比下方多出 19px（用户截图红框处）。
        card = Section("", show_head=False)
        # 不配图标：FlatButton 的图标恒画在文字左侧，chevron 带方向性，
        # 视觉上会像文字前多出一个小符号。与骑马钉页保持一致，纯文字。
        b_prev = FlatButton("上一页", primary=True, height=34)
        b_prev.clicked.connect(self.prev_page)
        b_next = FlatButton("下一页", primary=True, height=34)
        b_next.clicked.connect(self.next_page)
        # 用 btn_row_full：铺满整行，不留左侧 66px 标签占位
        card.add(btn_row_full(b_prev, b_next))
        self.nav_card_prev = b_prev
        self.nav_card_next = b_next
        return card

    def _card_source(self) -> Section:
        card = Section("文件与签章", "未导入", show_head=False)
        fld = TextField("尚未选择要盖章的 PDF", align="left")
        self.pdf_field = fld
        b_in = FlatButton("导入", icon="plus", primary=True)
        b_in.clicked.connect(self.pick_pdf)
        b_cl = FlatButton("清除")
        b_cl.clicked.connect(self.clear_pdf)
        card.add(Row("待盖 PDF", fld))
        # 导入 + 清除 并排，一起铺满整行（btn_row 会留 66px 标签占位，
        # 按钮只到卡片中间；btn_row_full 才是真正的通栏等宽）
        card.add(btn_row_full(b_in, b_cl))
        # 「共 N 页 · 已载入」不再在卡片里重复一行：页数、文件名、当前页
        # 已由底部信息栏的 mid 段统一显示，卡片保持 2 行，检查器不出竖向滚动条。
        self.pdf_info = None
        return card

    def _card_seals(self) -> Section:
        card = Section("印章规格", "0 枚", show_head=False)
        for idx, label in SEAL_ROWS:
            fld = SlotField("未导入")
            fld.setToolTip("点击导入印章图片；已导入时点右侧 × 清除")
            fld.picked.connect(lambda _=False, i=idx: self.pick_seal(i))
            fld.cleared.connect(lambda _=False, i=idx: self.clear_seal(i))
            card.add(Row(label, fld))
            self._seal_fields[idx] = fld

        self.preset = ComboField(["自定义", "合同章 4.2cm", "财务章 3.8cm",
                                  "发票章 4.0cm", "法人私章 2.0cm"], 0)
        # 预设必须真的改变直径：原来没接事件，选了"自定义"以外的项毫无反应
        self.preset.currentIndexChanged.connect(self._on_preset_changed)
        # 「尺寸」「大小」并排一行，两个控件等宽平分剩余空间
        # （下拉框若吃满 stretch 会占掉大半个卡片，下面一行也会跟着错位）
        size_row = QWidget()
        sh = QHBoxLayout(size_row)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(8)      # 与 Row 默认间距一致，控件左缘才对得上

        def _lab(t, w):
            lb = QLabel(t)
            lb.setFont(f(12))
            lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
            lb.setFixedWidth(w)
            lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return lb

        self.cm_field = NumField("4.0", "cm")
        self.cm_field.editingFinished.connect(self._on_cm_changed)
        sh.addWidget(_lab("尺寸", 52), 0)     # 与 Row 标签实测宽度 52 一致，字段左缘齐平
        sh.addWidget(self.preset, 1)
        sh.addWidget(_lab("大小", 34), 0)
        sh.addWidget(self.cm_field, 1)
        card.add(size_row)

        # 对比度 + 透明度：两个窄数值框并排，右侧跟「重置位置」按钮。
        # 原来对比度框独占一大格、按钮再占一格，数值框过宽显得空。
        self.contrast_field = NumField("100", "%")
        self.contrast_field.editingFinished.connect(self._on_enhance)
        self.opacity_field = NumField("100", "%")
        self.opacity_field.editingFinished.connect(self._on_opacity)

        reset = FlatButton("重置位置")
        reset.clicked.connect(self.reset_all_positions)

        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(6)

        def _lab(t, w=46):
            lb = QLabel(t)
            lb.setFont(f(12))
            lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
            lb.setFixedWidth(w)
            lb.setAlignment(Qt.AlignmentFlag.AlignRight
                            | Qt.AlignmentFlag.AlignVCenter)
            return lb

        rh.addWidget(_lab("对比度"), 0)
        rh.addWidget(self.contrast_field, 0)
        rh.addWidget(_lab("透明度", 46), 0)
        rh.addWidget(self.opacity_field, 0)
        rh.addWidget(reset, 1)
        # 两个数值框只吃固定窄宽，多余宽度全给「重置位置」。
        # 检查器固定 384px：12+46+6+66+6+46+6+66+6+按钮+12，按钮能拿到 112px 左右。
        for fld in (self.contrast_field, self.opacity_field):
            fld.setFixedWidth(66)
            fld.setMinimumWidth(66)
            fld.setMaximumWidth(66)
        card.add(row)
        return card

    def _on_opacity(self):
        """透明度数值变化：写进模型并重绘预览。"""
        try:
            v = float(self.opacity_field.value(100) or 100)
        except Exception:
            v = 100.0
        self.m.opacity = max(0.0, min(100.0, v))
        self.canvas.refresh()

    def _card_mode(self) -> Section:
        # 标题右侧原来是「骑缝章」三个字（摘要位），改成说明盖章范围的语义：
        # 「盖章范围」只在普通盖章下生效，骑缝章按整本均分，不受它影响。
        card = Section("盖章方式", "盖章范围仅受普通盖章影响", show_head=False)
        self.seg = Segment(["普通盖章", "骑缝章"], 1, height=T.CTRL_H)
        self.seg.changed.connect(self._on_mode)
        card.add(Row("方式", self.seg))
        r1 = Row("盖章范围", TextField("留空=全部，如 1,5,8-10"))
        self.range_field = r1.field
        self.range_field.editingFinished.connect(self._on_range)
        card.add(r1)
        self.right_field = NumField("0", "mm")
        self.bottom_field = NumField("30", "mm")
        self.right_field.editingFinished.connect(self._on_margins)
        self.bottom_field.editingFinished.connect(self._on_margins)
        card.add(Row("右边距", self.right_field))
        card.add(Row("下边距", self.bottom_field))
        self.gap_field = NumField("50", "mm")
        self.gap_field.editingFinished.connect(self._on_margins)
        card.add(Row("章间距", self.gap_field))
        return card

    def _card_enhance(self) -> Section:
        # 默认展开：这两项是常用开关，折叠起来反而多点一次
        card = Section("图像处理", show_head=False)
        card.summary_label.hide()
        # ── 第 1 行：加深黑红蓝 勾选 + 滑杆 + 数值（三者同一行）──
        self.chk_rgb = CheckRow("加深黑红蓝", False)
        self.chk_rgb.toggled.connect(self._on_deepen_rgb)

        self.deepen_slider = SliderField(0, 100, 0, "")
        self.deepen_slider.changed.connect(self._on_deepen_slider)
        # 滑杆缩短：原来占满剩余宽度，现在给个克制的宽度，把位置让给勾选框
        self.deepen_slider.setFixedWidth(120)
        self.deepen_slider.setSizePolicy(QSizePolicy.Policy.Fixed,
                                         QSizePolicy.Policy.Fixed)
        # 默认没勾「加深黑红蓝」：滑杆锁住，点了弹提示
        self.deepen_slider.set_switch_enabled(
            False, "请先勾选「加深黑红蓝」，再拖动此滑杆调整加深强度。")

        # 隐藏的数值载体：_on_enhance / 重置 / 导出都读 deepen_field，
        # 保留它让旧的读写路径不用改，滑杆负责改写它的值。
        self.deepen_field = NumField("0", "")
        self.deepen_field.hide()

        _r1 = QWidget()
        _r1.setStyleSheet("background:transparent;")
        _r1.setFixedHeight(T.CTRL_H)
        _h1 = QHBoxLayout(_r1)
        _h1.setContentsMargins(0, 0, 0, 0)
        _h1.setSpacing(10)
        _h1.addWidget(self.chk_rgb, 0)
        _h1.addWidget(self.deepen_slider, 0)
        _h1.addStretch(1)
        card.add(Row("", _r1, label_w=0))

        # ── 第 2 行：印章去白底 勾选 + 说明（同一行，说明精简为一句）──
        self.chk_white = CheckRow("印章去白底", True)
        self.chk_white.toggled.connect(self._on_white_removed)

        _r2 = QWidget()
        _r2.setStyleSheet("background:transparent;")
        _r2.setFixedHeight(T.CTRL_H)
        _h2 = QHBoxLayout(_r2)
        _h2.setContentsMargins(0, 0, 0, 0)
        _h2.setSpacing(10)
        _h2.addWidget(self.chk_white, 0)
        _r2_lb = QLabel("自动去白底，仅留墨迹")
        _r2_lb.setFont(f(11))
        _r2_lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        _h2.addWidget(_r2_lb, 0)
        _h2.addStretch(1)
        card.add(Row("", _r2, label_w=0))
        return card

    def reset_all_positions(self):
        """把已导入的印章全部放回默认落位，并清掉逐枚拖动/缩放的偏移。"""
        if not self.m.seals:
            return
        for s in self.m.seals.values():
            s["scale"] = 1.0
            s["x"] = s["y"] = 0.0
        # 没导入 PDF 时 page_size 为 0，snap_all 会整体跳过；
        # 坐标已在上面归零，导入 PDF 时 open_pdf 会再 snap 一次，行为一致。
        if self.m.page_count:
            self.m.snap_all()
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            if hasattr(canvas, "exit_scale"):
                canvas.exit_scale()
            canvas.update()
        self.status.set_hint("已把 %d 枚印章放回默认位置" % len(self.m.seals))

    def _on_deepen_rgb(self, on: bool):
        """勾选「加深黑红蓝」= 把加深强度直接给到 40；取消 = 归零。

        滑杆与勾选是同一份状态：勾选是快捷方式，滑杆负责细调。
        """
        val = 40.0 if on else 0.0
        if hasattr(self, "deepen_slider"):
            # 勾上才能拖；取消勾选则锁住（点了会提示）
            self.deepen_slider.set_switch_enabled(
                on, "请先勾选右侧「加深黑红蓝」，再拖动此滑杆调整加深强度。")
            self.deepen_slider.set_value(val)
        if hasattr(self, "deepen_field"):
            self.deepen_field.setText("%.0f" % val)
        self._on_enhance()

    def _on_deepen_slider(self, val: float):
        """滑杆拖动：同步到模型参数，并让勾选框跟随（0 之外就算勾上）。"""
        if hasattr(self, "deepen_field"):
            self.deepen_field.setText("%.0f" % val)
        if hasattr(self, "chk_rgb") and self.chk_rgb.isChecked() != (val > 0):
            self.chk_rgb.blockSignals(True)
            self.chk_rgb.setChecked(val > 0)
            self.chk_rgb.blockSignals(False)
        self._on_enhance()

    def _kv(self, key: str, val: str, box) -> QLabel:
        row = QWidget()
        row.setStyleSheet("background:transparent;")
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 1, 0, 1)
        h.setSpacing(8)
        a = QLabel(key)
        a.setFont(f(12))
        a.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        b = QLabel(val)
        b.setFont(f(12))
        b.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
        h.addWidget(a)
        h.addStretch(1)
        h.addWidget(b)
        box.add(row)
        return b

    def set_action_ready(self, ready: bool, note: str = None):
        """底部导出按钮已取消（改走顶栏全局「导出文件」），保留空实现兼容旧调用。"""
        return

    # ---------- 事件
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if not p or not os.path.isfile(p):
                continue
            low = p.lower()
            if low.endswith(".pdf"):
                self.load_pdf(p)
                return
            if low.rsplit(".", 1)[-1] in ("png", "jpg", "jpeg", "webp", "bmp"):
                self.load_seal(1, p)
                return

    def on_show(self):
        self.status.set_text(left="盖章工作台 · 就绪",
                             mid="拖动印章调整位置" if self.m.doc else "")

    def pick_pdf(self):
        p, _ = QFileDialog.getOpenFileName(self, "选择要盖章的 PDF", "", "PDF 文件 (*.pdf)")
        if p:
            self.load_pdf(p)

    def load_pdf(self, path: str):
        try:
            self.m.open_pdf(path)
        except Exception as e:
            QMessageBox.warning(self, "无法打开", "无法打开 PDF：%s" % e)
            return
        self.pdf_field.setText(os.path.basename(path))
        if self.pdf_info is not None:
            self.pdf_info.setText("共 %d 页 · 已载入" % self.m.page_count)
            self.pdf_info.setToolTip(path)
        self.canvas.refresh()
        self._sync_nav()
        self._sync_empty()

    def clear_pdf(self):
        if self.m.doc:
            try:
                self.m.doc.close()
            except Exception:
                pass
        self.m.doc = None
        self.m.pdf_path = None
        self.pdf_field.clear()
        if self.pdf_info is not None:
            self.pdf_info.setText("导入后可在左侧预览每一页，并拖动印章定位。")
        self.canvas.refresh()
        self._sync_nav()
        self._sync_empty()

    def pick_seal(self, idx: int):
        p, _ = QFileDialog.getOpenFileName(
            self, "选择印章图片", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*.*)")
        if not p:
            return
        self.load_seal(idx, p)

    def load_seal(self, idx: int, path: str):
        """登记一枚印章图片并吸附默认位置。"""
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            QMessageBox.warning(self, "无法读取", "无法读取图片：%s" % e)
            return
        if self.chk_white.isChecked():
            try:
                img = engine()._drop_near_white(img)
            except Exception:
                pass
        # 与「红蓝章抠图」一致：先把四周空白裁到墨迹边界再使用。
        # 不裁的话，骑缝章按整图宽度竖分，透明/白边会占掉前面几页，
        # 盖出来就是空白（这正是之前"前几页看不到骑缝章"的根因）。
        try:
            _eng = engine()
            img = _eng.trim_transparent(img)
            img = _eng._trim_white_margins(img)
        except Exception:
            pass
        self.m.seals[idx] = {"img": img, "src": Image.open(path).convert("RGBA"),
                             "w": img.width, "h": img.height,
                             "x": 0.0, "y": 0.0, "scale": 1.0}
        if idx in (1, 2):
            self.m.snap_main()
        elif idx in (3, 4):
            self.m.snap_tail(idx)
        else:
            self.m.snap_head(idx)
        # v8 行为：导完尾页章自动翻到最后一页、首页章自动翻到第一页，
        # 否则章落在看不到的页上，会以为没导进去
        n = self.m.page_count
        if n:
            if idx in (3, 4):
                self.m.page = n - 1
            elif idx in (5, 6):
                self.m.page = 0
        self._seal_fields[idx].setText(os.path.basename(path))
        self.canvas.select(idx)
        self.canvas.refresh() if n else self.canvas.update()
        self._sync_nav()
        self._sync_empty()

    def _on_white_removed(self, on: bool):
        """印章去白底：把已导入印章的近白背景转透明（原图留着，随时可逆）。"""
        for s in self.m.seals.values():
            src = s.get("src") or s["img"]
            s["src"] = src
            if on:
                try:
                    s["img"] = engine()._drop_near_white(src)
                except Exception:
                    s["img"] = src
            else:
                s["img"] = src
        self.canvas.update()
        self._sync_summary()

    def clear_seal(self, idx: int):
        self.m.seals.pop(idx, None)
        self._seal_fields[idx].clear()
        self.canvas.update()
        self._sync_empty()

    def reset_values(self):
        """重置软件：清空六枚印章与 PDF，参数回出厂默认。"""
        for i in range(1, 7):
            self.clear_seal(i)
        self.clear_pdf()
        self._syncing = True
        try:
            self.cm_field.setText("4.0")
            self.preset.setCurrentIndex(0)
            self.right_field.setText("0")
            self.bottom_field.setText("30")
            self.gap_field.setText("50")
            self.range_field.clear()
            self.contrast_field.setText("100")
            self.deepen_field.setText("0")
            self.chk_white.setChecked(False)
            self.chk_rgb.setChecked(False)
            self.seg.set_index(1)
        finally:
            self._syncing = False
        self.m.seal_cm = 4.0
        self.m.right_mm = 0.0
        self.m.left_mm = 30.0
        self.m.gap_mm = 50.0
        self.m.range_text = ""
        self.m.contrast = 100.0
        self.m.deepen = 0.0
        self.m.split_mode = True
        if hasattr(self.canvas, "exit_scale"):
            self.canvas.exit_scale()
        self.canvas._sel = None
        self.canvas.update()
        self._sync_summary()
        self._sync_empty()

    def _on_preset_changed(self, i: int):
        """「尺寸」预设：0=自定义（不动），其余把直径写进「大小」。"""
        if i <= 0:
            return
        cm = PRESET_CM.get(i)
        if not cm:
            return
        old = self.m.seal_cm
        self.cm_field.setText("%.1f" % cm)
        self.m.seal_cm = cm
        # 与手输尺寸一致：只改大小，不重置位置
        self.m.resize_keep_anchor(old)
        self.canvas.update()

    def _on_cm_changed(self):
        v = self.cm_field.value(4.0)
        v = max(0.1, v)
        old = self.m.seal_cm
        if abs(v - old) < 1e-9:
            return
        self.m.seal_cm = v
        # 只改大小，保留用户拖过的位置（原来是 snap_main，会把位置全部重置）
        self.m.resize_keep_anchor(old)
        self.canvas.update()

    def _on_mode(self, i: int):
        self.m.split_mode = (i == 1)
        self.m.snap_main()
        self.canvas.update()
        self._sync_summary()
        self.status.set_text(left="骑缝章：按页数等分切边" if self.m.split_mode else "普通盖章：按范围整枚盖章")

    def _on_range(self):
        self.m.range_text = self.range_field.text().strip()
        self.canvas.update()

    def _on_margins(self):
        self.m.left_mm = max(0.0, self.bottom_field.value(30.0))
        self.m.right_mm = max(0.0, self.right_field.value(0.0))
        self.m.gap_mm = max(0.0, self.gap_field.value(50.0))
        self.m.snap_main()
        self.canvas.update()

    def _on_enhance(self):
        self.m.contrast = self.contrast_field.value(100.0)
        self.m.deepen = max(0.0, self.deepen_field.value(0.0))
        self._sync_summary()
        self.canvas.refresh()

    def _on_canvas_moved(self):
        pw, ph = self.m.page_size()
        for idx in (1, 2):
            if self.m.has(idx):
                b = self.m.box(idx)
                if b:
                    mm = max(0.0, (ph - b[3]) / self.m.MM)
                    self.bottom_field.setText("%.0f" % mm)
                    break

    # 翻页
    def first_page(self):
        self._goto(0)

    def last_page(self):
        self._goto(self.m.page_count - 1)

    def prev_page(self):
        self._goto(self.m.page - 1)

    def next_page(self):
        self._goto(self.m.page + 1)

    def _goto(self, i: int):
        if not self.m.doc:
            return
        n = self.m.page_count
        i = max(0, min(i, n - 1))
        if i == self.m.page:
            return
        self.m.page = i
        self.canvas.exit_scale()   # 翻页后缩放框不留到另一页
        self.canvas.refresh()
        self._sync_nav()

    def _sync_nav(self):
        n = self.m.page_count
        self.page_label.setText("第 %d / %d 页" % (self.m.page + 1 if n else 0, n))
        if getattr(self, "jump_field", None) is not None and n:
            self.jump_field.setText(str(self.m.page + 1))
        if n:
            self.status.set_text(mid="%s · %d 页 · 第 %d 页"
                                 % (os.path.basename(self.m.pdf_path or ""), n,
                                    self.m.page + 1))
        else:
            self.status.set_text(mid="")
        self.nav_hint.setText("骑缝章：每页取切边斜条" if self.m.split_mode else "")

    def _sync_summary(self):
        self.sec_doc.set_summary(
            ("%d 页" % self.m.page_count) if self.m.doc else "未导入")
        self.sec_seal.set_summary("%d 枚" % len(self.m.seals))
        # 方式卡右侧固定为「盖章范围仅受普通盖章影响」的说明，不再随方式变字
        # 说明型摘要不占行：它是一句解释，不是状态，去掉后卡片更紧凑
        self.sec_mode.set_summary("")
        self.sec_enh.set_summary(
            "标准" if abs(self.m.contrast - 100) < 1e-6 and self.m.deepen == 0
            else "对比度 %d%% / 加深 %d" % (self.m.contrast, self.m.deepen))

    def _sync_empty(self):
        self._sync_summary()
        has_pdf = self.m.doc is not None
        has_seal = bool(self.m.seals)
        self.nav_hint.setText("" if has_pdf else "尚未导入 PDF")
        ready = has_pdf and has_seal
        if ready:
            self.set_action_ready(True, "可导出：%d 页 · %d 枚印章"
                                  % (self.m.page_count, len(self.m.seals)))
        else:
            hint = "请导入印章图片" if has_pdf else "请先导入 PDF 与印章"
            self._btn_hint = hint
            self.set_action_ready(False, "")

        # 导出摘要已并入底部状态栏
        self.status.set_export_summary(
            fmt="PDF · %s · %sdpi" % (self.state.color_mode, self.state.dpi),
            files="%d 个 PDF" % (1 if (has_pdf and has_seal) else 0))

    def export(self):
        if not self.m.doc:
            QMessageBox.information(self, "提示", "请先导入要盖章的 PDF 文件。")
            return
        if not self.m.seals:
            QMessageBox.information(self, "提示", "请先导入至少一枚印章图片。")
            return
        d = self.state.export_dir
        if not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return
        try:
            out = self.m.export(d)
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))
            return
        self.status.set_text(left="已导出：%s" % os.path.basename(out))
        QMessageBox.information(self, "完成", "盖章完成，已保存到：\n%s" % out)
