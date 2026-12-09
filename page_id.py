# -*- coding: utf-8 -*-
"""身份证批量抠图页。

功能对齐旧版 v8（自动识别卡四角 + 透视矫正 + A4 上下排版），布局按定稿图：
  顶部控制条：导入 / 清除（左） + 灰度 / 导出格式 / 导出选中（中） + 进度（右）
  三栏：导入窗口 | 裁剪窗口 | A4 上下排版（右栏下方是「两张裁剪图间距」）
  底部控制条：针对 A4 排版的翻页
导出：本页不放「整本导出」按钮，统一走顶栏「导出文件」（export() 被全局调用）。
"""
from __future__ import annotations

import os
from datetime import datetime

from PIL import Image, ImageOps
from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from nfcore import (
    T, CheckRow, FlatButton, NumField,
    engine, f, pil_to_pix, style_box,
)
from page_pdf import DocToolPage

DPI = 300                                    # 卡片缓存的基准分辨率
PREVIEW_DPI = 120                            # A4 预览合成分辨率（够清晰且快）
IMG_EXTS = ("png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff")
ID_MM_W, ID_MM_H = 85.6, 54.0                # 二代身份证标准尺寸（mm）
A4_MM_W, A4_MM_H = 210.0, 297.0
PER_PAGE = 2                                 # A4 每页 2 张（正反面）
HEAD_H = 34                                  # 三栏标题位高度：导出按钮 30 + 上下余量
DEFAULT_GAP = 50.0                           # 正反面上下间距默认值（与 v8 一致）

# 导出格式：与 v8 同一套清单，默认 JPG（v8 默认值）
FMT_ITEMS = ("PDF", "JPG", "JPEG", "BMP", "WEBP", "TIF", "TIFF", "PNG")
FMT_DEFAULT = 1


# ---------------------------------------------------------------- 颜色取值
def _c(key):
    from nfcore import c as _cc
    return _cc(key)


def palette_color():
    return _c(T.INK)


def ink_fg():
    return _c(T.INK_FG)


def ink_color():
    return _c(T.INK)


def border_color():
    return _c(T.BORDER)


def paper_color():
    return _c(T.PAPER)


def text_color():
    return _c(T.TEXT)


def sub_color():
    return _c(T.TEXT_SUB)


# ---------------------------------------------------------------- 缩略图格
class ThumbCell(QWidget):
    """一格缩略图：角标 + 图 + 文件名；可点选、可作为拖动源/放置目标。"""

    clicked = Signal(int)
    pressed = Signal(int)
    dragging = Signal(int, QPoint)
    dropped = Signal(int, QPoint)

    def __init__(self, idx: int, pix: QPixmap, name: str, caption: str = "",
                 box: tuple = (120, 120), parent=None):
        super().__init__(parent)
        self.idx = idx
        self._pix = pix
        self._name = name
        self._caption = caption
        self._box = box
        self._sel = False
        self._drop_on = False
        self._drag_ok = False
        self._pressed = False
        self._start = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        nm_h = 16
        cap_h = 20 if caption else 0
        self.setFixedSize(box[0] + 12, box[1] + nm_h + cap_h + 8)

    def set_selected(self, on: bool):
        if on != self._sel:
            self._sel = on
            self.update()

    def set_drop(self, on: bool):
        if on != self._drop_on:
            self._drop_on = on
            self.update()

    def set_drag_enabled(self, on: bool):
        self._drag_ok = bool(on)

    # ---- 交互：点选 + 拖动排序
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._start = e.globalPosition().toPoint()
            self.clicked.emit(self.idx)
            self.pressed.emit(self.idx)

    def mouseMoveEvent(self, e):
        if not (self._pressed and self._drag_ok):
            return
        p = e.globalPosition().toPoint()
        if self._start is None or (p - self._start).manhattanLength() < 6:
            return
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.dragging.emit(self.idx, p)

    def mouseReleaseEvent(self, e):
        was = self._pressed
        ok = self._drag_ok
        start = self._start
        self._pressed = False
        self._start = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if was and ok and start is not None:
            p = e.globalPosition().toPoint()
            if (p - start).manhattanLength() >= 6:
                self.dropped.emit(self.idx, p)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        y = 0
        if self._caption:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(palette_color())
            p.drawRoundedRect(QRectF(0, 0, self.width(), 18), 3, 3)
            p.setPen(ink_fg())
            p.setFont(f(10, 600))
            p.drawText(QRectF(0, 0, self.width(), 18),
                       int(Qt.AlignmentFlag.AlignCenter), self._caption)
            y = 20
        box = QRectF(6, y + 2, self._box[0], self._box[1])
        p.setBrush(paper_color())
        p.setPen(QPen(ink_color() if self._sel else border_color(),
                      2 if self._sel else 1))
        p.drawRect(box)
        if not self._pix.isNull() and self._pix.width() > 0:
            k = min(box.width() / self._pix.width(),
                    box.height() / self._pix.height())
            pw, ph = self._pix.width() * k, self._pix.height() * k
            p.drawPixmap(QRectF(box.x() + (box.width() - pw) / 2,
                                box.y() + (box.height() - ph) / 2, pw, ph),
                         self._pix, QRectF(self._pix.rect()))
        p.setPen(text_color() if self._sel else sub_color())
        p.setFont(f(10))
        fm = p.fontMetrics()
        txt = fm.elidedText(self._name, Qt.TextElideMode.ElideMiddle,
                            int(self.width()) - 6)
        p.drawText(QRectF(3, box.bottom() + 2, self.width() - 6, 14),
                   int(Qt.AlignmentFlag.AlignHCenter), txt)
        if self._drop_on:
            pen = QPen(ink_color(), 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(1.5, 1.5, self.width() - 3, self.height() - 3))
        p.end()


class ThumbGrid(QScrollArea):
    """可滚动的缩略图墙（默认 3 列，可传 cols 改）；reorderable 时支持拖动排序。"""

    COLS = 3
    picked = Signal(int)
    reordered = Signal(int, int)
    # 空态（还没有缩略图）时单击整块区域 → 请求导入
    import_requested = Signal()
    # 选中后按 DELETE / BACKSPACE → 请求删除
    delete_requested = Signal(int)

    def __init__(self, box: tuple, with_caption: bool = False,
                 reorderable: bool = False, parent=None, cols: int = None):
        super().__init__(parent)
        if cols and cols > 0:
            self.COLS = int(cols)      # 实例级覆盖，不影响别的页面
        self._cols_target = self.COLS   # 期望列数：窄了自动减列，不裁切
        self._box = box
        self._with_caption = with_caption
        self._reorderable = reorderable
        self._empty_clickable = False
        self._cells = []
        self._drop_idx = -1
        self.selected = -1

        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea{background:%s;border:1px solid %s;"
                           "border-radius:8px;}" % (T.PAPER, T.BORDER))
        self._inner = QWidget()
        self._inner.setStyleSheet("background:%s;" % T.PAPER)
        self._grid = QGridLayout(self._inner)
        self._grid.setContentsMargins(6, 6, 6, 6)
        self._grid.setSpacing(8)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop
                                | Qt.AlignmentFlag.AlignLeft)
        self.setWidget(self._inner)
        self._empty = QLabel()
        self._empty.setFont(f(11))
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft
                                 | Qt.AlignmentFlag.AlignTop)
        self._empty.setStyleSheet("color:%s;background:%s;padding:14px;"
                                  % (T.TEXT_HINT, T.PAPER))
        self._grid.addWidget(self._empty, 0, 0, 1, self.COLS)
        self.viewport().installEventFilter(self)

    def set_empty_text(self, t: str):
        self._empty.setText(t)

    def set_empty_clickable(self, on: bool):
        """空态整块可点（点一下就是导入）。裁剪栏不开启。"""
        self._empty_clickable = bool(on)
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor
            if on and not self._cells else Qt.CursorShape.ArrowCursor)

    def eventFilter(self, obj, ev):
        if obj is self.viewport() and self._empty_clickable and not self._cells:
            if ev.type() == QEvent.Type.MouseButtonRelease \
                    and ev.button() == Qt.MouseButton.LeftButton:
                self.import_requested.emit()
                return True
        return super().eventFilter(obj, ev)

    # ---- DELETE 删除：焦点在缩略图墙里（点过任意一格）就能直接删
    def keyPressEvent(self, e: QKeyEvent):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if 0 <= self.selected < len(self._cells):
                self.delete_requested.emit(self.selected)
                e.accept()
                return
        super().keyPressEvent(e)

    # 点到缩略图上时给墙本身焦点，DELETE 才能收到
    def focusInEvent(self, e):
        super().focusInEvent(e)

    def clear(self):
        while self._grid.count():
            it = self._grid.takeAt(0)
            w = it.widget()
            if w is not None and w is not self._empty:
                w.setParent(None)
        self._cells = []
        self._drop_idx = -1
        self.selected = -1
        self._empty.setParent(self._inner)
        self._grid.addWidget(self._empty, 0, 0, 1, self.COLS)
        self._empty.show()
        if self._empty_clickable:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)

    def _col_box(self) -> int:
        """按当前视口宽度，算出能完整放下目标列数的单元格边长。"""
        avail = self.viewport().width() - 12 - 2      # 内边距 6+6，留 2px 余量
        gap = 8
        cols = max(1, self._cols_target)
        box = (avail - gap * (cols - 1)) / cols - 12  # 减掉单元格左右各 6px
        return max(56, int(box))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 宽度变了：重排一次，保证第 N 列不会被裁掉
        if self._cells:
            self._relayout()

    def _relayout(self):
        box = self._col_box()
        if box == getattr(self, "_cur_box", None):
            return
        self._cur_box = box
        entries = [(c._pix, c._name, c._caption) for c in self._cells]
        sel = self.selected
        self.set_items(entries)
        self.set_selected(sel)

    def set_items(self, entries):
        """entries: [(QPixmap, name, caption)]；数量变化时重建整墙。"""
        sel = self.selected
        self.clear()
        if not entries:
            return
        # 必须把 _empty 从布局里摘掉，只 hide() 不够：它还占着 (0,0) 且横跨全部列，
        # 随后 addWidget(cell, 0, 0) 会与它重叠，Qt 会把后加的 cell 隐藏掉，
        # 表现为「缩略图墙一片空白、格子都在但不可见」。
        self._empty.hide()
        self._grid.removeWidget(self._empty)
        self._empty.setParent(None)
        box = self._col_box()
        self._cur_box = box
        for i, (pm, name, cap) in enumerate(entries):
            cell = ThumbCell(i, pm, name, cap, (box, box))
            cell.clicked.connect(self._on_click)
            if self._reorderable:
                cell.set_drag_enabled(True)
                cell.dragging.connect(self._on_drag)
                cell.dropped.connect(self._on_drop)
            self._grid.addWidget(cell, i // self.COLS, i % self.COLS)
            cell.show()      # 父控件此前可能未显示，显式 show 才能立即画出缩略图
            self._cells.append(cell)
        self.set_selected(sel if 0 <= sel < len(entries) else -1)
        if self._empty_clickable:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def set_selected(self, i: int):
        self.selected = i
        for j, cell in enumerate(self._cells):
            cell.set_selected(j == i)

    def _on_click(self, i: int):
        self.set_selected(i)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.picked.emit(i)

    # ---- 拖动排序：命中测试用 mapFromGlobal，不依赖绝对坐标
    def _cell_at(self, gp: QPoint):
        for i, cell in enumerate(self._cells):
            if cell.rect().contains(cell.mapFromGlobal(gp)):
                return i
        return None

    def _set_drop(self, i: int, on: bool):
        if 0 <= i < len(self._cells):
            self._cells[i].set_drop(on)

    def _on_drag(self, idx: int, gp: QPoint):
        t = self._cell_at(gp)
        if t is None or t == self._drop_idx:
            return
        self._set_drop(self._drop_idx, False)
        self._drop_idx = t
        self._set_drop(t, True)

    def _on_drop(self, idx: int, gp: QPoint):
        t = self._cell_at(gp)
        self._set_drop(self._drop_idx, False)
        self._drop_idx = -1
        if t is not None and t != idx:
            self.reordered.emit(idx, t)


class _FixedPerPage:
    """只读占位：固定「每页张数」= 2（v8 定版，不提供修改入口）。"""

    def __init__(self, per: int = PER_PAGE):
        self._per = max(1, int(per))

    def currentIndex(self) -> int:
        return self._per - 1

    def setCurrentIndex(self, i: int):
        return None

    def currentText(self) -> str:
        return "每页 %d 张" % self._per


class A4Preview(QFrame):
    """A4 排版预览：纸张等比缩放居中，纸边画虚线裁切框。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix = None
        self.setMinimumSize(200, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setStyleSheet("QFrame{background:%s;border:1px solid %s;"
                           "border-radius:8px;}" % (T.PAPER, T.BORDER))

    def set_page(self, img):
        if img is None:
            self._pix = None
            self.update()
            return
        w, h = img.size
        k = min(1.0, 1200.0 / max(w, h))
        if k < 1.0:
            img = img.resize((max(1, int(w * k)), max(1, int(h * k))),
                             Image.LANCZOS)
        self._pix = pil_to_pix(img.convert("RGB"))
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()
        if self._pix is None or self._pix.isNull():
            p.setPen(sub_color())
            p.setFont(f(11))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter),
                       "导入身份证图片后在此预览 A4 排版")
            p.end()
            return
        pad = 10
        avail_w, avail_h = max(1, w - pad * 2), max(1, h - pad * 2)
        k = min(avail_w / self._pix.width(), avail_h / self._pix.height())
        pw, ph = self._pix.width() * k, self._pix.height() * k
        x, y = (w - pw) / 2, (h - ph) / 2
        p.drawPixmap(QRectF(x, y, pw, ph), self._pix,
                     QRectF(self._pix.rect()))
        # 虚线裁切框：贴着纸边，提示实际裁切范围
        pen = QPen(QColor(_c(T.BORDER_STRONG)))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setWidth(1)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(x + 0.5, y + 0.5, max(1.0, pw - 1),
                          max(1.0, ph - 1)))
        p.end()


class _Loader(QThread):
    """批量装载：读图 + 方向/卡边检测，在后台线程跑，界面不冻结。"""

    loaded = Signal(object)
    failed = Signal(str, str)
    progressed = Signal(int, int)

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self._paths = list(paths)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        total = len(self._paths)
        eng = None
        for i, p in enumerate(self._paths, 1):
            if self._stop:
                return
            try:
                im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
            except Exception as e:
                self.failed.emit(p, str(e))
                self.progressed.emit(i, total)
                continue
            quad = None
            try:
                if eng is None:
                    eng = engine()
                oriented, quad = eng._id_orient_detect(im)
                im = oriented
            except Exception:
                quad = None
            if self._stop:
                return
            self.loaded.emit({"src": im, "quad": quad, "path": p,
                              "card_cache": None, "thumb": None})
            self.progressed.emit(i, total)


class IdPage(DocToolPage):
    def __init__(self, state, status, parent=None):
        super().__init__(state, status, parent)
        self.items = []        # [{'src','quad','path','card_cache','thumb'}]
        self.sel = -1
        self.page_idx = 0
        self._loader = None
        self._new_from = 0
        self._added = 0
        self._fails = []
        self._prog_on = False
        # 参数全部搬到顶部控制条，右侧检查器列本页不再使用
        try:
            self.inspector_column().setVisible(False)
        except Exception:
            pass
        self.per_page = _FixedPerPage(PER_PAGE)   # 兼容旧接口
        self._build_ui()
        self._refresh_grids()
        self._render_a4()
        self._sync_controls()

    # ------------------------------------------------------------ 界面
    def _vline(self) -> QFrame:
        v = QFrame()
        v.setFixedSize(1, 20)
        v.setStyleSheet("background:%s;border:none;" % T.BORDER)
        return v

    def _build_ui(self):
        # 三栏：按钮直接嵌进各栏标题位，去掉窗口标题文字；
        # 三栏窗口顶端因此完全齐平，参数下移到右栏底部。
        body = QWidget()
        bh = QHBoxLayout(body)
        bh.setContentsMargins(12, 10, 14, 8)
        bh.setSpacing(10)

        self.btn_imp = FlatButton("导入身份证图片", icon="plus", primary=True,
                                  height=HEAD_H)
        self.btn_imp.clicked.connect(self.pick)
        self.btn_clr = FlatButton("清除全部", height=HEAD_H)
        self.btn_clr.clicked.connect(self.clear)
        self.btn_one = FlatButton("导出选中图片", height=HEAD_H)
        self.btn_one.clicked.connect(self.export_one)
        # 「删除选中」：删掉导入窗口里当前点选的那一张
        self.btn_del = FlatButton("删除选中", height=HEAD_H)
        self.btn_del.clicked.connect(self.remove_selected)

        # 导入按钮横向居中在导入窗口上方（清除全部已移到右下翻页条左侧）
        left, lv = self._column([], center=[self.btn_imp])
        self.src_grid = ThumbGrid((120, 120), reorderable=True)
        self.src_grid.picked.connect(self._on_pick_src)
        self.src_grid.reordered.connect(self._on_reorder)
        # 空态整块可点：预览窗口本身就是导入入口
        self.src_grid.set_empty_clickable(True)
        self.src_grid.import_requested.connect(self.pick)
        self.src_grid.delete_requested.connect(self.remove_one)
        self.src_grid.set_empty_text(
            "点击此处或「导入身份证图片」，可一次导入多张。\n"
            "按导入顺序排列；按住缩略图可拖动调整顺序。\n"
            "选中一张后按 DELETE 键可删除。")
        lv.addWidget(self.src_grid, 1)
        bh.addWidget(left, 1)

        # 中栏：标题位只放「导出选中图片」，横向居中在裁剪窗口上方
        mid, mv = self._column([], center=[self.btn_one])
        self.cut_grid = ThumbGrid((112, 71), with_caption=True)
        self.cut_grid.picked.connect(self._on_pick_cut)
        self.cut_grid.set_empty_text("暂无裁剪结果\n导入图片后自动识别卡边并矫正")
        mv.addWidget(self.cut_grid, 1)
        bh.addWidget(mid, 1)

        # 右栏：灰度/格式/间距 参数行（放在标题位，与「导出选中图片」齐平）
        #       → A4 排版预览（吃满剩余高度）→ 翻页
        self.opt_panel = self._opt_panel()
        right, rv = self._column([], center=[self.opt_panel], margins=True)
        self.a4 = A4Preview()
        rv.addWidget(self.a4, 1)
        rv.addWidget(self._nav_panel())
        bh.addWidget(right, 1)

        # 页面信息与提示统一进底部全局信息栏
        self._lv.addWidget(body, 1)
        self.footer_one = self.btn_one       # 兼容旧接口名

    def _column(self, heads=(), lhead=None, center=None, margins=False):
        """一栏：标题位只放按钮/控件（没有标题文字），固定高度保证三栏顶端齐平。

        lhead = (左按钮, 右按钮)：给定时两个按钮一左一右顶到该栏两端
        （身份证页导入窗口用：导入在左、清除全部贴右边缘）。
        center = [控件...]：给定时这些控件在本栏标题位横向居中
        （裁剪窗口用：导出选中图片居中；右栏用：灰度参数行整行铺满）。
        margins = True 时标题位控件铺满整行宽度（参数行要占满右栏）。
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        head = QWidget()
        head.setFixedHeight(HEAD_H)
        hl = QHBoxLayout(head)
        # 参数行要跟 A4 预览同宽：这种整行控件不能留左右内边距
        if margins:
            hl.setContentsMargins(0, 0, 0, 0)
        else:
            hl.setContentsMargins(2, 0, 2, 0)
        hl.setSpacing(8)
        if lhead:
            lb, rb = lhead
            hl.addWidget(lb)
            hl.addStretch(1)
            hl.addWidget(rb)
        elif center:
            if margins:
                # 参数行这类要铺满整宽的控件：整行等高（HEAD_H）铺开，
                # 顶边对齐（不居中），与相邻栏同高按钮严格齐平
                for b in center:
                    hl.addWidget(b, 1)     # stretch=1 铺满整栏，与 A4 预览同宽
            else:
                hl.addStretch(1)
                for b in center:
                    hl.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
                hl.addStretch(1)
        else:
            for b in heads:
                hl.addWidget(b)
            hl.addStretch(1)
        v.addWidget(head)
        return w, v

    def _nav_panel(self) -> QWidget:
        """A4 翻页条：紧贴预览下方，只负责本栏翻页。"""
        box = QWidget()
        box.setFixedHeight(38)
        style_box(box, "background:%s;border:1px solid %s;border-radius:8px;"
                       % (T.SURFACE, T.BORDER))
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(8)
        h.addStretch(1)
        # 清除全部放最左（原在导入窗口标题位，现移到这里）
        self.btn_clr.setFixedHeight(26)
        h.addWidget(self.btn_clr)
        self.prev_btn = FlatButton("上一页", height=26)
        self.prev_btn.clicked.connect(lambda: self._page_nav(-1))
        self.page_lbl = QLabel("未导入图片")
        self.page_lbl.setFont(f(11))
        self.page_lbl.setStyleSheet("color:%s;background:transparent;"
                                    % T.TEXT_SUB)
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_lbl.setMinimumWidth(92)
        self.next_btn = FlatButton("下一页", height=26)
        self.next_btn.clicked.connect(lambda: self._page_nav(1))
        h.addWidget(self.prev_btn)
        h.addWidget(self.page_lbl)
        h.addWidget(self.next_btn)
        # 删除选中放最右：删掉导入窗口点选的那一张
        self.btn_del.setFixedHeight(26)
        h.addWidget(self.btn_del)
        h.addStretch(1)
        return box

    def _opt_panel(self) -> QWidget:
        """右栏参数行：灰度 + 导出格式 + 上下间距，做成一整行。

        顺序按定稿图：灰度 → 导出格式 → 上下间距 → 50mm 数值框。
        文字标签一律在数值/开关左边，数值框可直接点进去改。
        整行高度压到 HEAD_H，与中栏「导出选中图片」按钮齐平。
        """
        box = QWidget()
        box.setFixedHeight(HEAD_H)
        style_box(box, "background:%s;border:1px solid %s;border-radius:8px;"
                       % (T.SURFACE, T.BORDER))
        v = QHBoxLayout(box)
        v.setContentsMargins(10, 0, 8, 0)
        v.setSpacing(6)

        self.chk_gray = CheckRow("灰度", False)
        self.chk_gray.toggled.connect(self._on_gray)
        self.gap_field = NumField("%.0f" % DEFAULT_GAP, "mm")
        self.gap_field.setFixedWidth(72)
        self.gap_field.setFixedHeight(T.CTRL_H)
        self.gap_field.editingFinished.connect(self._on_gap)

        v.addWidget(self.chk_gray)
        v.addStretch(1)
        v.addWidget(self._hint_label("上下间距", T.TEXT_SUB))
        v.addWidget(self.gap_field)
        return box

    def _hint_label(self, text: str, color: str = None) -> QLabel:
        lb = QLabel(text)
        lb.setFont(f(11))
        lb.setStyleSheet("color:%s;background:transparent;"
                         % (color or T.TEXT_HINT))
        return lb

    # ------------------------------------------------------------ 状态
    def _sync_controls(self):
        has = bool(self.items)
        ok_one = has and 0 <= self.sel < len(self.items)
        self.btn_one.setEnabled(bool(ok_one))
        self.btn_one.set_enabled(bool(ok_one))
        n = len(self.items)
        # 张数/页数这类信息并进底部信息栏，页内不再有标题文字
        try:
            self.status.set_export_summary(
                files="%d 张 · %d 页 A4" % (n, len(self._pages())))
        except Exception:
            pass

    def on_show(self):
        self.status.set_text(left="身份证批量抠图 · 就绪",
                             mid="自动识别卡边 + 透视矫正 · A4 上下排版")

    # ------------------------------------------------------------ 导入
    def pick(self):
        ps, _ = QFileDialog.getOpenFileNames(
            self, "导入身份证图片（可多选）", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;所有文件 (*.*)")
        if ps:
            self.add_images(ps)

    def _on_drop(self, paths):
        imgs = [p for p in paths if p.lower().rsplit(".", 1)[-1] in IMG_EXTS]
        if imgs:
            self.add_images(imgs)

    def load(self, paths, wait: bool = False):
        """兼容旧调用名（v9 早期/测试脚本用的是 load）。"""
        self.add_images(paths if isinstance(paths, (list, tuple)) else [paths],
                        wait=wait)

    def _load_item(self, p):
        im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        quad = None
        try:
            oriented, quad = engine()._id_orient_detect(im)
            im = oriented
        except Exception:
            quad = None
        return {"src": im, "quad": quad, "path": p,
                "card_cache": None, "thumb": None}

    def add_images(self, paths, wait: bool = False):
        paths = [p for p in paths
                 if str(p).lower().rsplit(".", 1)[-1] in IMG_EXTS]
        if not paths or self._loader is not None:
            return
        try:
            engine()          # 主线程预热引擎，避免工作线程里首次导入模块
        except Exception:
            pass
        self._new_from = len(self.items)
        self._added = 0
        self._fails = []
        if wait:
            self._import_sync(paths)
            return
        self._set_proc(0, len(paths))
        self._set_proc_visible(True)
        self._set_import_enabled(False)
        w = _Loader(paths)
        w.loaded.connect(self._on_loaded)
        w.failed.connect(self._on_failed)
        w.progressed.connect(self._set_proc)
        w.finished.connect(self._on_batch_done)
        self._loader = w
        w.start()

    def _import_sync(self, paths):
        total = len(paths)
        for i, p in enumerate(paths, 1):
            try:
                self.items.append(self._load_item(p))
                self._added += 1
            except Exception as e:
                self._fails.append((os.path.basename(p), str(e)))
            self._set_proc(i, total)
        self._finish_import()

    def _on_loaded(self, item):
        self.items.append(item)
        self._added += 1

    def _on_failed(self, path, err):
        self._fails.append((os.path.basename(path), err))

    def _on_batch_done(self):
        self._loader = None
        self._set_proc_visible(False)
        self._set_import_enabled(True)
        self._finish_import()

    def _finish_import(self):
        if not self._added:
            msg = "没有可用图片。"
            if self._fails:
                msg += "\n" + "\n".join("%s：%s" % t for t in self._fails[:5])
            QMessageBox.warning(self, "无法读取", msg)
            self._sync_controls()
            return
        self.sel = self._new_from
        self.page_idx = max(0, len(self._pages()) - 1)
        self._refresh_grids()
        self._render_a4()
        self._sync_controls()
        nodet = sum(1 for it in self.items[self._new_from:]
                    if it.get("quad") is None)
        self.status.set_text(
            left="已导入 %d 张（共 %d 张）%s%s"
                 % (self._added, len(self.items),
                    "；%d 张未识别到卡边，已按比例居中裁剪" % nodet if nodet else "",
                    "；%d 张打开失败" % len(self._fails) if self._fails else ""))

    def _set_proc(self, done: int, total: int):
        """批量导入进度统一走底部信息栏，本页不再自建进度条。"""
        try:
            if not getattr(self, "_prog_on", False):
                self.status.start_progress(total)
                self._prog_on = True
            self.status.set_progress(done, total)
            self.status.set_text(left="正在识别卡边 第 %d/%d 张" % (done, total))
        except Exception:
            pass

    def _set_proc_visible(self, on: bool):
        self._prog_on = bool(on)
        if not on:
            try:
                self.status.finish_progress()
            except Exception:
                pass

    def _set_import_enabled(self, on: bool):
        for b in (self.btn_imp, self.btn_clr):
            b.setEnabled(bool(on))
            b.set_enabled(bool(on))

    def clear(self):
        if self._loader is not None:
            self._loader.stop()
            self._loader = None
        self._set_proc_visible(False)
        self._set_import_enabled(True)
        self.items = []
        self.sel = -1
        self.page_idx = 0
        self._refresh_grids()
        self._render_a4()
        self._sync_controls()
        self.status.set_text(left="已清除全部导入图片")

    def reset_values(self):
        self.clear()
        self.gap_field.setText("%.0f" % DEFAULT_GAP)
        self.chk_gray.setChecked(False)
        # 导出格式由顶栏统一管理，这里不再重置

    def remove_selected(self):
        """删除导入窗口里当前点选的那一张（右下「删除选中」按钮）。"""
        if not self.items:
            QMessageBox.information(self, "提示", "还没有导入图片。")
            return
        i = getattr(self, "sel", -1)
        if not (0 <= i < len(self.items)):
            QMessageBox.information(self, "提示", "请先在导入窗口点选一张图片。")
            return
        self.remove_one(i)

    def remove_one(self, i: int):
        """删除导入窗口里的第 i 张（DELETE 键 / 右键菜单共用）。"""
        if not (0 <= i < len(self.items)):
            return
        name = os.path.basename(self.items[i].get("path", ""))
        del self.items[i]
        # 选中项跟随：删掉的是当前选中 → 落到同一位置的后一张
        if self.sel == i:
            self.sel = min(i, len(self.items) - 1)
        elif self.sel > i:
            self.sel -= 1
        # 页位置别越界
        npages = len(self._pages())
        self.page_idx = max(0, min(self.page_idx, npages - 1))
        self._refresh_grids()
        self._render_a4()
        self._sync_controls()
        self.status.set_text(left="已删除 %s（剩 %d 张）"
                                  % (name or "该图片", len(self.items)))

    # ------------------------------------------------------------ 卡片与网格
    def _card_of(self, it):
        """裁剪结果卡（RGBA 圆角）；未识别卡边时引擎按 85.6:54 居中裁剪兜底。"""
        if it is None:
            return None
        if it.get("card_cache") is None:
            try:
                eng = engine()
                size = (eng._id_mm_px(ID_MM_W, DPI),
                        eng._id_mm_px(ID_MM_H, DPI))
                card = eng._id_warp(it["src"], it.get("quad"), size)
                if eng._id_card_flip_needed(card):
                    card = card.transpose(Image.ROTATE_180)
                it["card_cache"] = card
            except Exception:
                it["card_cache"] = None
        card = it["card_cache"]
        if card is not None and getattr(self, "chk_gray", None) is not None \
                and self.chk_gray.isChecked():
            return ImageOps.grayscale(card.convert("RGB")).convert("RGB")
        return card

    def _thumb_of(self, it, size=(120, 120)):
        key = (size, it["path"])
        if it.get("thumb_key") == key and it.get("thumb") is not None:
            return it["thumb"]
        img = engine()._id_fit(it["src"], size)
        pm = pil_to_pix(img)
        it["thumb_key"] = key
        it["thumb"] = pm
        return pm

    def _cut_thumb_of(self, it, size=(112, 71)):
        card = self._card_of(it)
        if card is None:
            return QPixmap()
        img = card.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, (0, 0), img)
        k = min(size[0] / bg.width, size[1] / bg.height)
        bg = bg.resize((max(1, int(bg.width * k)),
                        max(1, int(bg.height * k))), Image.LANCZOS)
        return pil_to_pix(bg)

    def _refresh_grids(self):
        src_entries, cut_entries = [], []
        for i, it in enumerate(self.items):
            name = os.path.basename(it["path"])
            src_entries.append((self._thumb_of(it), name, ""))
            cut_entries.append((self._cut_thumb_of(it), name,
                                "第 %d 张" % (i + 1)))
        self.src_grid.set_items(src_entries)
        self.cut_grid.set_items(cut_entries)
        self.src_grid.set_selected(self.sel)
        self.cut_grid.set_selected(self.sel)

    def _on_pick_src(self, i: int):
        self.sel = i
        self.cut_grid.set_selected(i)
        self._sync_controls()

    def _on_pick_cut(self, i: int):
        self.sel = i
        self.src_grid.set_selected(i)
        self._sync_controls()

    def _on_reorder(self, frm: int, to: int):
        if not (0 <= frm < len(self.items) and 0 <= to < len(self.items)):
            return
        self.items.insert(to, self.items.pop(frm))
        self.sel = to
        self.page_idx = to // PER_PAGE
        self._refresh_grids()
        self._render_a4()
        self._sync_controls()
        self.status.set_text(left="已调整顺序：第 %d 张 → 第 %d 张"
                                  % (frm + 1, to + 1))

    # ------------------------------------------------------------ A4
    def _gap_mm(self) -> float:
        try:
            return max(0.0, min(100.0, float(self.gap_field.value(DEFAULT_GAP))))
        except Exception:
            return DEFAULT_GAP

    def _pages(self):
        return [self.items[i:i + PER_PAGE]
                for i in range(0, len(self.items), PER_PAGE)]

    def _compose_a4(self, page, dpi=DPI):
        """按 A4 实际尺寸排版一页：卡片居中、上下排列、间距可调。"""
        eng = engine()
        W, H = eng._id_mm_px(A4_MM_W, dpi), eng._id_mm_px(A4_MM_H, dpi)
        cw, ch = eng._id_mm_px(ID_MM_W, dpi), eng._id_mm_px(ID_MM_H, dpi)
        g = self._gap_mm()
        gap = eng._id_mm_px(g, dpi) if g > 0 else 0
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        total = ch * len(page) + gap * max(0, len(page) - 1)
        x = (W - cw) // 2
        y = max(0, (H - total) // 2)
        for it in page:
            card = self._card_of(it)
            if card is None:
                continue
            img = card.convert("RGBA").resize((cw, ch), Image.LANCZOS)
            canvas.paste(img, (x, y), img)
            y += ch + gap
        return canvas

    def _render_a4(self):
        pages = self._pages()
        if not pages:
            self.page_idx = 0
            self.a4.set_page(None)
            self.page_lbl.setText("未导入图片")
            self.prev_btn.setEnabled(False)
            self.next_btn.setEnabled(False)
            return
        self.page_idx = max(0, min(self.page_idx, len(pages) - 1))
        self.a4.set_page(self._compose_a4(pages[self.page_idx],
                                          dpi=PREVIEW_DPI))
        self.page_lbl.setText("第 %d / %d 页" % (self.page_idx + 1, len(pages)))
        self.prev_btn.setEnabled(self.page_idx > 0)
        self.next_btn.setEnabled(self.page_idx < len(pages) - 1)

    def _page_nav(self, d: int):
        pages = self._pages()
        if not pages:
            return
        self.page_idx = max(0, min(self.page_idx + d, len(pages) - 1))
        self._render_a4()

    def _on_gap(self):
        self._render_a4()
        self.status.set_text(left="两张裁剪图间距 %.0f mm，预览已刷新"
                                  % self._gap_mm())

    def _on_gray(self, on=False):
        self._refresh_grids()
        self._render_a4()
        self.status.set_text(left="灰度模式：%s（预览与导出同步）"
                                  % ("开" if self.chk_gray.isChecked() else "关"))

    # ------------------------------------------------------------ 导出
    def _fmt(self) -> str:
        """导出格式统一取顶栏下拉（本页支持 PDF + 各种图片）。"""
        t = getattr(self.state, "export_fmt", "PDF")
        return t if t in FMT_ITEMS else "PDF"

    def _dpi_value(self) -> int:
        """顶栏 DPI → 整数；「原图」或非法值返回 0（表示按原图估算）。"""
        t = (self.state.dpi or "").strip()
        return int(t) if t.isdigit() else 0

    def _export_dpi(self, only=None) -> int:
        """导出 DPI：显式档位直取；「原图」按卡片四边形宽度估算，钳 150–1200。"""
        dv = self._dpi_value()
        if dv:
            return dv
        eng = engine()
        items = [self.items[only]] if only is not None else self.items
        vals = []
        for it in items:
            q = it.get("quad")
            if q:
                vals.append(eng._id_quad_dpi(q))
            else:
                vals.append(it["src"].size[0] / (ID_MM_W / 25.4))
        if not vals:
            return DPI
        return int(round(max(150.0, min(1200.0, min(vals)))))

    def _save_kw(self, fmt: str, dpi: int):
        pil_fmt, ext = "JPEG", ".jpg"
        kw = {"quality": 95, "dpi": (dpi, dpi), "subsampling": 0}
        if fmt == "JPEG":
            ext = ".jpeg"
        elif fmt == "PNG":
            pil_fmt, ext, kw = "PNG", ".png", {"dpi": (dpi, dpi)}
        elif fmt == "BMP":
            pil_fmt, ext, kw = "BMP", ".bmp", {"dpi": (dpi, dpi)}
        elif fmt == "WEBP":
            pil_fmt, ext, kw = "WEBP", ".webp", {"quality": 95}
        elif fmt in ("TIF", "TIFF"):
            pil_fmt, ext, kw = "TIFF", "." + fmt.lower(), {"dpi": (dpi, dpi)}
        return pil_fmt, ext, kw

    def _prepare_img(self, img, fmt: str, dpi: int):
        """按灰度/颜色模式整理待存图，返回 (img, pil_fmt, ext, kw, fmt)。

        · RGB + PNG：保留圆角透明；
        · 其它：展平到白底；
        · CMYK：转 CMYK，PNG/WEBP 存不了 CMYK，自动改 TIFF。
        """
        gray = self.chk_gray.isChecked()
        cmyk = getattr(self.state, "color_mode", "RGB") == "CMYK"
        if gray:
            img = ImageOps.grayscale(img.convert("RGB"))
        if cmyk:
            if img.mode in ("RGBA", "LA"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, (0, 0), img)
                img = bg
            img = img.convert("CMYK")
            if fmt in ("PNG", "WEBP"):
                fmt = "TIF"
        elif not gray and img.mode in ("RGBA", "LA"):
            if fmt != "PNG":           # 只有 PNG 能留透明角
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, (0, 0), img)
                img = bg
        pil_fmt, ext, kw = self._save_kw(fmt, dpi)
        return img, pil_fmt, ext, kw, fmt

    def _export_dir(self):
        d = self.state.export_dir
        if not d or not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return None
        return d

    def export_one(self):
        """导出选中的那一张（按顶栏 DPI / 颜色 + 本页格式/灰度）。"""
        if not (0 <= self.sel < len(self.items)):
            QMessageBox.information(self, "提示", "请先选中一张。")
            return
        card = self._card_of(self.items[self.sel])
        if card is None:
            QMessageBox.information(self, "提示", "当前这张没有可导出的矫正结果。")
            return
        d = self._export_dir()
        if d is None:
            return
        dpi = self._export_dpi(self.sel)
        eng = engine()
        cw, ch = eng._id_mm_px(ID_MM_W, dpi), eng._id_mm_px(ID_MM_H, dpi)
        card = card.resize((cw, ch), Image.LANCZOS)
        fmt = self._fmt()
        name = os.path.splitext(os.path.basename(self.items[self.sel]["path"]))[0]
        base = "身份证_%s_%s" % (name, datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            if fmt == "PDF":
                out = self._unique(d, base + ".pdf")
                self._write_pdf([card], out, dpi)
            else:
                img, pil_fmt, ext, kw, fmt = self._prepare_img(card, fmt, dpi)
                out = self._unique(d, base + ext)
                img.save(out, pil_fmt, **kw)
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))
            return
        self.status.set_text(left="已导出选中图片（%s，%d DPI）：%s"
                                  % (fmt, dpi, os.path.basename(out)))

    def _write_pdf(self, canvases, out, dpi):
        """图像型 PDF：版心严格 A4，像素由 dpi 决定（像素 ÷ dpi = 210×297mm）。

        与骑马钉 / 红蓝章同一套规则：RGB 直存；CMYK 转 DeviceCMYK 图像型
        PDF；灰度先转 L 再按需转 CMYK。本页整页都是照片像素、没有矢量
        文字，所以 DPI 一定生效，不会被当成矢量 PDF 跳过。
        """
        cmyk = getattr(self.state, "color_mode", "RGB") == "CMYK"
        gray = self.chk_gray.isChecked()
        pages = []
        for cv in canvases:
            img = cv
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, (0, 0), rgba)
                img = bg
            if gray:
                img = ImageOps.grayscale(img.convert("RGB"))
            if cmyk:
                img = img.convert("CMYK")
            pages.append(img)
        pages[0].save(out, "PDF", resolution=float(dpi), quality=95,
                      save_all=True, append_images=pages[1:])

    def export_layout(self):
        """导出整本 A4 排版：PDF 多页；其它格式按页出文件。"""
        pages = self._pages()
        if not pages:
            QMessageBox.information(self, "提示", "请先导入身份证照片。")
            return
        d = self._export_dir()
        if d is None:
            return
        dpi = self._export_dpi()
        fmt = self._fmt()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = "身份证_A4排版_%s" % stamp
        canvases = [self._compose_a4(pg, dpi) for pg in pages]
        try:
            if fmt == "PDF":
                out = self._unique(d, base + ".pdf")
                self._write_pdf(canvases, out, dpi)
                outs = [out]
            else:
                outs = []
                for i, cv in enumerate(canvases):
                    img, pil_fmt, ext, kw, f2 = self._prepare_img(cv, fmt, dpi)
                    suffix = "_第%d页" % (i + 1) if len(canvases) > 1 else ""
                    out = self._unique(d, "%s%s%s" % (base, suffix, ext))
                    img.save(out, pil_fmt, **kw)
                    outs.append(out)
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))
            return
        self.status.set_text(
            left="已导出 %d 页 %s（%d DPI）：%s"
                 % (len(canvases), fmt, dpi, os.path.basename(outs[0])))

    def export_pdf(self):
        """兼容旧调用名（顶部「导出文件」实际走 export()）。"""
        self.export_layout()

    def export(self):
        """顶栏「导出文件」派发入口：本页导出整本 A4 排版。"""
        self.export_layout()

    @staticmethod
    def _unique(directory, name):
        out = os.path.join(directory, name)
        if not os.path.exists(out):
            return out
        root, ext = os.path.splitext(name)
        for i in range(2, 1000):
            p = os.path.join(directory, "%s_%d%s" % (root, i, ext))
            if not os.path.exists(p):
                return p
        return out
