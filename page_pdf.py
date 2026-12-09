# -*- coding: utf-8 -*-
"""骑马钉拼版页 / PDF 拆分页"""
from __future__ import annotations

import os

import fitz
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from nfcore import (
    T, CanvasView, Section as Card, FlatButton, Hint, IconButton, NavStrip, NumField, Row,
    Segment, StatusHint, TextField, btn_row, btn_row_full, c, draw_icon, engine, f, pil_to_pix, style_box,
)

A4W, A4H = 595.276, 841.89


# ------------------------------------------------------------------ 共用骨架
class DocToolPage(QWidget):
    """画布 + 检查器 + 钉底导出 的通用骨架。"""

    def __init__(self, state, status, parent=None):
        super().__init__(parent)
        self.state = state
        self.status = status
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        left = QWidget()
        self._lv = QVBoxLayout(left)
        self._lv.setContentsMargins(0, 0, 0, 0)
        self._lv.setSpacing(0)
        root.addWidget(left, 1)

        wrap = QWidget()
        wrap.setFixedWidth(T.INSPECT_W)
        style_box(wrap, "background:#F2F5F8;border-left:1px solid %s;" % T.BORDER)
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
        v.addWidget(head)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # 禁止水平滚动：检查器宽度是固定的（T.INSPECT_W），内容一律按宽度自适应。
        # 之前 inner 因某张卡的 minimumSizeHint 被撑到 402 > 视口 384，
        # 底部就会多出一条横向滚动条。
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet(
            "QScrollArea{background:#F2F5F8;border:none;}"
            "QScrollBar:vertical{background:#EEF1F5;width:10px;margin:0;border-radius:5px;}"
            "QScrollBar::handle:vertical{background:%s;border-radius:5px;margin:2px;min-height:36px;}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}"
            % T.BORDER_STRONG
        )
        self.inner = QWidget()
        style_box(self.inner, "background:#F2F5F8;")
        self.iv = QVBoxLayout(self.inner)
        self.iv.setContentsMargins(12, 12, 12, 20)
        self.iv.setSpacing(9)
        self.iv.addStretch(1)
        sc.setWidget(self.inner)
        v.addWidget(sc, 1)
        # 底部条钉在检查器最下方（不随参数卡片滚动）：
        #   删除选中 → 清除全部 →（有翻页的页再加）上一页 / 下一页
        # 默认隐藏，由各页按需 opt-in。
        self._nav_bar_host = v
        self.nav_bar = self._make_nav_bar()
        self.nav_bar.setVisible(False)
        v.addWidget(self.nav_bar)
        root.addWidget(wrap)
        self._scroll = sc

    def show_nav_bar(self, with_paging: bool = False):
        """打开底部操作条。

        with_paging=True 时同时显示上一页 / 下一页（骑马钉、PDF 拆分）；
        否则只有「删除选中」「清除全部」（红章 / 蓝章 / 二维码抠图）。
        """
        if getattr(self, "nav_bar", None) is None:
            return
        self.nav_bar.setVisible(True)
        if getattr(self, "nav_page_box", None) is not None:
            self.nav_page_box.setVisible(bool(with_paging))

    def add_card(self, card):
        self.iv.insertWidget(self.iv.count() - 1, card)
        return card

    # ---- 翻页条（骑马钉 / PDF 拆分共用）
    def _make_nav_bar(self):
        """检查器最底部的操作条：删除选中 / 清除全部 / 上一页 / 下一页。

        每行铺满整行宽度；翻页放最底下，鼠标好点。
        """
        box = QWidget()
        style_box(box, "background:%s;border-top:1px solid %s;"
                       % (T.SURFACE, T.BORDER))
        v = QVBoxLayout(box)
        v.setContentsMargins(12, 11, 22, 11)
        v.setSpacing(8)
        # ① 删除选中
        # 不配图标：FlatButton 的图标永远画在文字左侧，chevron 带方向性，
        # 会出现「删除选中左边多个 >」「两个翻页箭头一左一右」的错乱。
        self.nav_del_btn = FlatButton("删除选中", primary=True, height=34)
        self.nav_del_btn.clicked.connect(self.nav_remove_selected)
        v.addWidget(btn_row_full(self.nav_del_btn))
        # ② 清除全部
        self.nav_clear_btn = FlatButton("清除全部", primary=True, height=34)
        self.nav_clear_btn.clicked.connect(self.clear)
        v.addWidget(btn_row_full(self.nav_clear_btn))
        # ③ 翻页（有翻页需求的页才显示）—— 必须走 btn_row_full，
        # 直接 addWidget(b, 1) 的话 FlatButton 的 minimumWidth(58) 会把它卡住，
        # 两个按钮只占中间一小段，看起来「没均分满行」。
        b_prev = FlatButton("上一页", primary=True, height=34)
        b_prev.clicked.connect(lambda: self._nav_step(-1))
        b_next = FlatButton("下一页", primary=True, height=34)
        b_next.clicked.connect(lambda: self._nav_step(1))
        self.nav_page_box = btn_row_full(b_prev, b_next)
        self.nav_page_box.setVisible(False)
        v.addWidget(self.nav_page_box)
        self.nav_card_prev = b_prev
        self.nav_card_next = b_next
        self.nav_bar = box
        return box

    def nav_remove_selected(self):
        """删除列表中当前选中的那一项。子类可覆盖。"""
        items = getattr(self, "items", None) or []
        if not items:
            QMessageBox.information(self, "提示", "还没有导入文件。")
            return
        cur = getattr(self, "sel", -1)
        if not (0 <= cur < len(items)):
            QMessageBox.information(self, "提示", "请先在列表里选中一项。")
            return
        it = items[cur]
        # 骑马钉的 booklet 对象要先关掉，否则文件句柄不释放
        if it.get("booklet") is not None:
            try:
                it["booklet"].close()
            except Exception:
                pass
        del items[cur]
        if getattr(self, "idx", 0) >= len(items):
            self.idx = max(0, len(items) - 1)
        self.sel = min(cur, len(items) - 1) if items else -1
        self._refresh_list() if hasattr(self, "_refresh_list") else None
        if items:
            self._select(self.sel, True)
        else:
            self.clear()
        self._sync_nav_buttons()

    def _nav_step(self, delta: int):
        """翻当前文件的页面（上一面 / 下一面），按顺序逐面翻，不按组跳。

        注意：这里翻的是 self.idx（当前 PDF 内的页序号），不是 self.sel
        （列表里选中的是哪个文件）—— 选文件请在左侧列表点。
        """
        if not (getattr(self, "items", None) or []):
            return
        self._goto(delta)          # 骑马钉：_goto(±1) 逐面翻
        self._sync_nav_buttons()

    def _sync_nav_buttons(self):
        """到第一面 / 最后一面时把对应按钮置灰，避免点了没反应。"""
        can_prev, can_next = self._nav_page_bounds()
        for b, enabled in ((getattr(self, "nav_card_prev", None), can_prev),
                           (getattr(self, "nav_card_next", None), can_next)):
            if b is not None:
                try:
                    b.set_enabled(bool(enabled))
                except Exception:
                    pass

    def _nav_page_bounds(self):
        """子类返回 (能否上一面, 能否下一面)。默认按文件数兜底。"""
        items = getattr(self, "items", None) or []
        n = len(items)
        cur = getattr(self, "sel", -1)
        return (n > 0 and cur > 0), (n > 0 and cur < n - 1)

    def _sync_nav_buttons_legacy(self):
        """（保留旧实现备查，当前不再调用。）"""
        items = getattr(self, "items", None) or []
        n = len(items)
        cur = getattr(self, "sel", -1)
        for b, enabled in ((getattr(self, "nav_card_prev", None), n > 0 and cur > 0),
                           (getattr(self, "nav_card_next", None), n > 0 and cur < n - 1)):
            if b is not None:
                try:
                    b.set_enabled(bool(enabled))
                except Exception:
                    pass

    def _sync_card_stretch(self, card, has_items: bool):
        """有文件 -> 指定卡片伸展、列表吃满；没文件 -> 收缩、控件靠上。

        必须显式指定是哪张卡：早先按「最后一张卡」给权重，
        骑马钉页最后一张是「翻页方式」，结果被拉高、里面空一大片。
        其余卡片一律不拉伸，多余空间给末尾空距。
        """
        if card is None:
            return
        card.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding if has_items else QSizePolicy.Policy.Maximum)
        if not has_items:
            card.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        n = self.iv.count()
        if n < 2:
            return
        # 先全部清零，再只给目标卡权重
        for i in range(n):
            self.iv.setStretch(i, 0)
        for i in range(n):
            w = self.iv.itemAt(i).widget()
            if w is card:
                self.iv.setStretch(i, 1 if has_items else 0)
                break
        # 不拉伸时把多余空间交给末尾空距，避免被信号下最后一卡吃掉
        if not has_items:
            self.iv.setStretch(n - 1, 1)

    def add_footer(self, hint_text: str, btn_text: str, fn, icon: str = "export",
                   inline: bool = False, stack: list = None):
        """页脚按钮。

        inline=False（默认）：固定在检查器列最底部，横贯整栏（PDF 拆分页）。
        inline=True：跟着参数卡一起排在滚动区里、紧贴在最后一张卡下方
        （骑马钉页用：列表缩短后按钮紧跟「翻页方式」，不再吊在栏底）。
        stack=[(文字, 回调, 是否主色), ...]：在这些按钮**上方**纵向堆叠、
        每个都独占整行（证件照页：导入图片 / 清除全部 叠在「开始处理」上面）。
        """
        wrap = QWidget()
        style_box(wrap, "background:%s;border:1px solid %s;border-radius:%dpx;"
                 % (T.SURFACE, T.BORDER, T.R_CARD) if inline else
                 "background:%s;border-top:1px solid %s;" % (T.SURFACE, T.BORDER))
        if not inline:
            wrap.setFixedWidth(T.INSPECT_W)
        v = QVBoxLayout(wrap)
        if inline:
            # 卡片形态：内边距与参数卡一致，按钮占满卡片宽度
            v.setContentsMargins(12, 10, 12, 10)
        else:
            # 上下各 11 + 按钮 34 = 56 = T.FOOT_H：与画布下方翻页条等高，
            # 横贯窗口的那条分隔线才能左右对平。左右 13/23 咬住参数卡边缘。
            v.setContentsMargins(13, 11, 23, 11)
        v.setSpacing(8 if stack else 0)
        self._footer_layout = v
        self._btn_action = btn_text
        self._btn_hint = hint_text
        self._btn_icon = icon
        # 提示语直接写在黑按钮上：未就绪显示提示，导入文件后变动作名
        b = FlatButton(hint_text, primary=True, height=34, fill=True)
        b.clicked.connect(fn)
        b.set_enabled(False)
        # 堆叠按钮：竖排在主按钮上方，每个占满整行
        self._stack_btns = []
        for text, fn2, primary2 in (stack or []):
            sb = FlatButton(text, height=32, fill=True, primary=bool(primary2))
            sb.clicked.connect(fn2)
            v.addWidget(sb)
            self._stack_btns.append(sb)
        # 按钮横排同一行：多一个按钮就并排，不往下堆（堆行会撑高，分隔线就错位）
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        v.addLayout(row)
        row.addWidget(b, 1)
        self._footer_row = row
        self.footer_btn = b
        self.footer_hint = StatusHint(self.status, "")
        self._footer_wrap = wrap
        self._footer_inline = bool(inline)
        if inline:
            # 挂在滚动区内容末尾（紧跟最后一张参数卡），随内容一起上下滚动
            self.iv.insertWidget(self.iv.count() - 1, wrap)
        else:
            # 放到 root 的检查器列（固定贴底）
            outer = self.inspector_column()
            outer.layout().addWidget(wrap)
        self._sync_footer_pad()
        sc = getattr(self, "_scroll", None)
        if sc is not None:
            sc.verticalScrollBar().rangeChanged.connect(lambda *_: self._sync_footer_pad())

    def _sync_footer_pad(self):
        """导出按钮右边缘咬住参数卡的右边缘（滚动条出现时让出 10px）。"""
        wrap = getattr(self, "_footer_wrap", None)
        sc = getattr(self, "_scroll", None)
        if wrap is None or sc is None:
            return
        if getattr(self, "_footer_inline", False):
            return      # inline 形态：宽度由内容区决定，不需要跟滚动条让位
        sb = sc.verticalScrollBar()
        right = 23 if sb.isVisible() else 13
        m = wrap.layout().contentsMargins()
        if m.right() != right:
            wrap.layout().setContentsMargins(13, 11, right, 11)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_footer_pad()

    def reset_values(self):
        """「重置软件」钩子：子类覆盖，把本页参数控件拨回出厂值。"""

    def reset_defaults(self):
        """页脚与预览重算（重置后统一收尾）。"""
        self._sync_footer_pad()

    def set_action_ready(self, ready: bool, note: str = None):
        """未就绪：按钮显示提示语并置灰；就绪：换成动作名并可选图标。"""
        b = getattr(self, "footer_btn", None)
        if b is None:
            return
        b.setText(self._btn_action if ready else self._btn_hint)
        b.set_icon(getattr(self, "_btn_icon", "export") if ready else "")
        b.set_enabled(bool(ready))
        if note is not None and getattr(self, "footer_hint", None) is not None:
            self.footer_hint.setText(note)

    def inspector_column(self):
        return self.layout().itemAt(1).widget()

    def add_footer_button(self, text, fn, primary=False):
        """页脚附加按钮：与主按钮并排等宽（保持页脚 56px 高）。"""
        b = FlatButton(text, primary=primary, height=34, fill=True)
        b.clicked.connect(fn)
        self._footer_row.addWidget(b, 1)
        return b


class PageNavBar(NavStrip):
    """画布下方翻页条（左右等宽留白，翻页组严格居中）。"""

    def __init__(self, on_goto, parent=None):
        super().__init__(parent=parent)
        self.label = QLabel("第 0 / 0 面")
        self.label.setFont(f(12))
        self.label.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
        self.label.setMinimumWidth(104)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for icon, tip, delta in (("first", "首页", "first"), ("chevron_left", "上一页", -1)):
            b = IconButton(icon, 26, tip)
            b.clicked.connect(lambda _=False, d=delta: on_goto(d))
            self.center(b)
        self.center(self.label)
        for icon, tip, delta in (("chevron_right", "下一页", 1), ("last", "末页", "last")):
            b = IconButton(icon, 26, tip)
            b.clicked.connect(lambda _=False, d=delta: on_goto(d))
            self.center(b)


# ------------------------------------------------------------------ 骑马钉
def build_saddle(src_paths, flip: str = "long") -> fitz.Document:
    """骑马钉拼版。

    src_paths 可以是单个路径，也可以是按顺序排列的多个路径：
    多个文件按导入顺序首尾相接成一个「总页序」，再按 4 的倍数补空白页。
    这样多个 PDF 可以拼成一本小册子（例如封面单独一个文件）。
    """
    if isinstance(src_paths, str):
        src_paths = [src_paths]
    src_paths = [p for p in src_paths if p and os.path.isfile(p)]
    if not src_paths:
        raise RuntimeError("没有可用的 PDF 文件。")

    docs = []
    try:
        for p in src_paths:
            docs.append(fitz.open(p))
        # 总页序：[(doc_index, page_index), ...]
        seq = []
        for di, d in enumerate(docs):
            seq.extend((di, pi) for pi in range(d.page_count))
        n = len(seq)
        if n <= 0:
            raise RuntimeError("PDF 没有页面。")

        n4 = ((n + 3) // 4) * 4
        page_w, page_h = A4W * 2, A4H
        back_rot = 180 if flip == "long" else 0
        out = fitz.open()

        def put(page, rect, pno, rot=0):
            """pno 是总页序里的 1 基页号；超出范围就留空白（补页）。

            源页可能是纯空白（没有任何内容对象），show_pdf_page 会抛
            "source page empty" 让整本拼版失败。空白页本来就该留白，
            所以这里吞掉该异常，继续拼下一页。
            """
            if 1 <= pno <= n:
                di, pi = seq[pno - 1]
                try:
                    page.show_pdf_page(rect, docs[di], pi, rotate=rot)
                except Exception:
                    pass    # 空白页 / 无内容页：留白即可

        for k in range(n4 // 4):
            front = (n4 - 2 * k, 2 * k + 1)
            back = (2 * k + 2, n4 - 2 * k - 1)
            p = out.new_page(width=page_w, height=page_h)
            put(p, fitz.Rect(0, 0, A4W, A4H), front[0])
            put(p, fitz.Rect(A4W, 0, page_w, A4H), front[1])
            p = out.new_page(width=page_w, height=page_h)
            put(p, fitz.Rect(0, 0, A4W, A4H), back[0], back_rot)
            put(p, fitz.Rect(A4W, 0, page_w, A4H), back[1], back_rot)
        return out
    finally:
        for d in docs:
            try:
                d.close()
            except Exception:
                pass


class SaddlePage(DocToolPage):
    """骑马钉排版：批量导入，每个 PDF 各自独立排版，点列表切换预览。"""

    def __init__(self, state, status, parent=None):
        super().__init__(state, status, parent)
        self.items = []          # [{"path", "booklet", "pages", "error"}]
        self.sel = -1
        self.flip = "long"
        self.idx = 0
        self.files_list = None

        self.canvas = CanvasView("拼版预览（A3 横向 · 每面 2 页 A4）")
        self.canvas.files_dropped.connect(self._on_drop)
        self.canvas.set_placeholder("导入 A4 PDF 后自动生成骑马钉拼版",
                                    "点击此处批量导入 PDF")
        # 预览窗口空态单击 → 批量导入 PDF
        self.canvas.import_requested.connect(self.pick)
        self.canvas.set_click_zones(True)
        self.canvas.set_midline(True)
        self.canvas.page_stepped.connect(self._on_canvas_click)
        self._lv.addWidget(self.canvas, 1)
        # 画布下方原来那条「‹ 第 5/8 面 ›」翻页条已取消：
        # 翻页改成直接点画布左右半边 / 滚轮，页码与翻页方式统一进底部全局信息栏。
        self.nav = PageNavBar(self._goto)     # 保留对象供内部翻页逻辑复用
        self.nav.hide()

        src = self.add_card(self._card_source())
        # 未导入时收缩（控件靠上、不留大片空白）；导入后由 _sync_card_stretch 打开伸展，
        # 让列表吃满剩余高度。两种状态切换，不能固定成任一种。
        src.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._card_source_widget = src
        self.add_card(self._card_setup())
        # 底部「导出选中文件」已移除：导出统一走顶栏全局「导出文件」。
        # 翻页条由基类钉在检查器底部，这里打开它。
        self.show_nav_bar(with_paging=True)

    def _card_source(self) -> Card:
        card = Card("源文件")
        self.path_field = TextField("尚未选择 A4 PDF", align="left")
        self.path_field.setReadOnly(True)
        self.path_field.setToolTip("点「导入（可多选）」可一次选多个 PDF；每个文件各自独立排版")
        card.add(Row("A4 PDF", self.path_field))
        b = FlatButton("导入（可多选）", icon="plus")
        b.clicked.connect(self.pick)
        b2 = FlatButton("清除")
        b2.clicked.connect(self.clear)
        card.add(btn_row(b, b2))

        self.files_list = QListWidget()
        # 列表缩短（原来 150 起、吃满剩余高度，把「翻页方式」和页脚按钮顶到很下面）。
        # 现在固定一个较矮的高度，让翻页方式卡与页脚按钮整体上移。
        self.files_list.setMinimumHeight(120)
        self.files_list.setMaximumHeight(210)
        self.files_list.setSizePolicy(QSizePolicy.Policy.Expanding,
                                      QSizePolicy.Policy.Fixed)
        self.files_list.setFont(f(11))
        self.files_list.setWordWrap(False)
        # 长文件名用中间省略 + 悬停看全名，不撑出横向滚动条
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.files_list.setStyleSheet(
            "QListWidget{background:%s;border:1px solid %s;border-radius:8px;"
            "padding:4px;color:%s;}"
            "QListWidget::item{padding:5px 8px;border-radius:5px;}"
            "QListWidget::item:selected{background:%s;color:%s;}"
            "QScrollBar:horizontal{height:0;}"
            % (T.PAPER, T.BORDER, T.TEXT, T.INK, T.INK_FG))
        self.files_list.currentRowChanged.connect(self._on_pick_row)
        self.files_list.setVisible(False)
        card.add(self.files_list, 1)

        self.info = Hint("导入后自动按 4 的倍数补空白页拼版。")
        card.add(self.info)
        return card

    def _card_setup(self) -> Card:
        card = Card("翻页方式")
        self.seg = Segment(["长边翻页", "短边翻页"], 0, height=T.CTRL_H)
        self.seg.changed.connect(self._on_flip)
        card.add(Row("方式", self.seg))
        # 注释挂标题行右侧：与标题同一行、垂直居中，自动吃掉剩余宽度
        self.flip_hint = Hint("按长边翻页打印排版导出", align="right")
        self.flip_hint.setWordWrap(False)
        self.flip_hint.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Preferred)
        self.flip_hint.setMinimumWidth(1)
        card.add_header(self.flip_hint)
        return card

    def on_show(self):
        self._push_status()

    # ---------- 导入
    def pick(self):
        ps, _ = QFileDialog.getOpenFileNames(
            self, "选择要拼版的 A4 PDF（可多选，各自独立排版）", "", "PDF 文件 (*.pdf)")
        if ps:
            self.add_files(ps)

    def _on_drop(self, paths):
        pdfs = [x for x in paths if x.lower().endswith(".pdf")]
        if pdfs:
            self.add_files(pdfs)

    def load(self, paths):
        self.clear()
        self.add_files(paths if isinstance(paths, list) else [paths])

    def add_files(self, paths):
        added = 0
        for p in (paths if isinstance(paths, list) else [paths]):
            if not p or not os.path.isfile(p):
                continue
            if any(os.path.normcase(it["path"]) == os.path.normcase(p) for it in self.items):
                continue
            try:
                doc = fitz.open(p)
                pages = doc.page_count
                doc.close()
                if pages <= 0:
                    continue
            except Exception as e:
                QMessageBox.warning(self, "无法打开",
                                    "无法打开 %s：%s" % (os.path.basename(p), e))
                continue
            self.items.append({"path": p, "booklet": None, "pages": pages, "error": ""})
            added += 1
        if not added:
            return
        self._rebuild_all()
        self._select(len(self.items) - 1, force_render=True)
        self._refresh_list()

    def _refresh_list(self):
        if self.files_list is None:
            return
        self.files_list.blockSignals(True)
        self.files_list.clear()
        for it in self.items:
            n = it["booklet"].page_count if it["booklet"] is not None else 0
            name = os.path.basename(it["path"])
            # 骑马钉恢复原样：行内「文件名 · N 面」
            text = ("%s  ·  失败" % name) if it["error"] else ("%s  ·  %d 面" % (name, n))
            item = QListWidgetItem(text)
            item.setToolTip(it["path"] + ("\n" + it["error"] if it["error"] else ""))
            self.files_list.addItem(item)
        self.files_list.setCurrentRow(self.sel if self.sel >= 0 else -1)
        self.files_list.blockSignals(False)
        self.files_list.setVisible(len(self.items) > 0)
        # 列表已固定矮高度：源文件卡始终按内容收缩，翻页方式卡与页脚按钮随之上移，
        # 不再随文件多少把整栏拉长。
        self._sync_card_stretch(self._card_source_widget, False)
        _lay = self.iv
        for _i in range(_lay.count()):
            _w = _lay.itemAt(_i).widget()
            if _w is not None:
                _w.updateGeometry()
        if len(self.items) > 1:
            self.info.setText("已导入 %d 个文件 · 点列表切换预览 · 共 %d 页"
                              % (len(self.items), sum(it["pages"] for it in self.items)))
        elif self.items:
            it = self.items[0]
            n = it["booklet"].page_count if it["booklet"] is not None else 0
            self.info.setText("共 %d 页 · 拼版后 %d 个 A3 面" % (it["pages"], n))
        self.path_field.setText(self._summary_text())

    def _summary_text(self) -> str:
        if not self.items:
            return ""
        if len(self.items) == 1:
            return os.path.basename(self.items[0]["path"])
        return "%s 等 %d 个文件" % (os.path.basename(self.items[0]["path"]), len(self.items))

    def _current(self):
        if 0 <= self.sel < len(self.items):
            return self.items[self.sel]
        return None

    def _booklet(self):
        it = self._current()
        return it["booklet"] if it else None

    def _select(self, row: int, force_render: bool = False):
        if not self.items:
            self.sel = -1
            return
        row = max(0, min(row, len(self.items) - 1))
        same = (row == self.sel)
        if not same:
            self.idx = 0
        self.sel = row
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.setCurrentRow(row)
            self.files_list.blockSignals(False)
        if not same or force_render:
            self._render()
        self._sync_nav_buttons()

    def _on_pick_row(self, row: int):
        if row >= 0:
            self._select(row)

    def clear(self):
        for it in self.items:
            if it.get("booklet") is not None:
                try:
                    it["booklet"].close()
                except Exception:
                    pass
        self.items = []
        self.sel = -1
        self.idx = 0
        self.path_field.clear()
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.clear()
            self.files_list.setVisible(False)
            self.files_list.blockSignals(False)
        self.info.setText("导入后自动按 4 的倍数补空白页拼版。")
        self.canvas.set_image(None)
        self.nav.label.setText("第 0 / 0 面")
        self.nav.note.clear()
        # 清空后要把卡片收回收缩态，否则空列表仍占满高度、中间留白
        self._sync_card_stretch(self._card_source_widget, False)
        self._sync_footer()

    # ---------- 参数
    def _on_flip(self, i: int):
        self.flip = "long" if i == 0 else "short"
        self._sync_flip_hint()
        if self.items:
            self._rebuild_all()

    def _sync_flip_hint(self):
        if getattr(self, "flip_hint", None) is None:
            return
        self.flip_hint.setText("按长边翻页打印排版导出" if self.flip == "long"
                               else "按短边翻页打印排版导出")

    def reset_values(self):
        self.clear()
        self.flip = "long"
        self.seg.set_index(0)
        self._sync_flip_hint()

    # ---------- 拼版与预览
    def _rebuild_all(self):
        """按当前参数重建所有文件的拼版（各自独立）。"""
        for it in self.items:
            old = it.get("booklet")
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
                it["booklet"] = None
            try:
                it["booklet"] = build_saddle(it["path"], self.flip)
                it["error"] = ""
            except Exception as e:
                it["error"] = str(e)
        if self.sel < 0 and self.items:
            self.sel = 0
        self.idx = 0
        self._refresh_list()
        self._render()

    def _rebuild(self):
        self._rebuild_all()

    def _render(self):
        it = self._current()
        bk = it["booklet"] if it else None
        if bk is None:
            self.canvas.set_image(None)
            self.canvas.set_caption("")
            self.nav.label.setText("拼版失败" if (it and it["error"]) else "第 0 / 0 面")
            self.nav.note.clear()
            self._sync_footer()
            self._push_status()
            return
        n = bk.page_count
        self.idx = max(0, min(self.idx, n - 1))
        page = bk[self.idx]
        img = engine()._pixmap_image(page, 130 / 72)
        self.canvas.set_image(pil_to_pix(img.convert("RGB")))
        name = os.path.basename(it["path"])
        if len(self.items) > 1:
            self.canvas.set_caption("%s · 第 %d / %d 面" % (name, self.idx + 1, n))
        else:
            self.canvas.set_caption("拼版预览 · 第 %d / %d 面" % (self.idx + 1, n))
        self.nav.label.setText("第 %d / %d 面" % (self.idx + 1, n))
        # 「长边/短边翻页」不再在翻页条右侧重复显示，已并入底部全局信息栏
        self.nav.note.clear()
        self._sync_footer()
        self._push_status()

    # ---------- 底部全局信息栏
    def _status_text(self):
        """本页要显示在窗口底部信息栏里的信息（切到本页时自动刷新）。"""
        it = self._current()
        bk = it["booklet"] if it else None
        side = "长边翻页" if self.flip == "long" else "短边翻页"
        if bk is None:
            return {"left": "骑马钉拼版 · 就绪",
                    "mid": "A4 → A3 双面拼版 · 导入后自动生成拼版",
                    "right": "0 个文件"}
        n = bk.page_count
        name = os.path.basename(it["path"])
        if len(self.items) > 1:
            return {"left": "骑马钉拼版 · %s 共 %d 页 → %d 个 A3 面"
                            % (name, it["pages"], n),
                    "mid": "第 %d / %d 面 · %s" % (self.idx + 1, n, side),
                    "right": "%d 个文件" % len(self.items)}
        return {"left": "骑马钉拼版 · %s 共 %d 页 → %d 个 A3 面"
                        % (name, it["pages"], n),
                "mid": "第 %d / %d 面 · %s" % (self.idx + 1, n, side),
                "right": "%d 个文件" % len(self.items)}

    def _push_status(self):
        try:
            self.status.set_text(**self._status_text())
        except Exception:
            pass

    def _on_canvas_click(self, zone: int):
        if self._booklet() is None:
            return
        self._goto(-1 if zone < 0 else 1)

    def _nav_page_bounds(self):
        """骑马钉：能不能翻到上一面 / 下一面（按当前文件的页数）。"""
        bk = self._booklet()
        if bk is None:
            return False, False
        n = bk.page_count
        return self.idx > 0, self.idx < n - 1

    def _goto(self, d):
        bk = self._booklet()
        if bk is None:
            return
        n = bk.page_count
        if d == "first":
            i = 0
        elif d == "last":
            i = n - 1
        else:
            i = self.idx + d
        i = max(0, min(i, n - 1))
        if i != self.idx:
            self.idx = i
            self._render()

    def _sync_footer(self):
        it = self._current()
        bk = it["booklet"] if it else None
        if bk is None:
            self._btn_hint = "请先导入要拼版的 PDF"
            self.set_action_ready(False, "")
        else:
            # 页脚只管选中文件；整批数量在提示里点明走右上角全局导出
            n_all = sum(1 for x in self.items if x.get("booklet") is not None)
            side = "长边翻页" if self.flip == "long" else "短边翻页"
            if n_all > 1:
                self.set_action_ready(
                    True, "选中文件 %d 个 A3 面 · %s（整批 %d 个走右上角导出）"
                          % (bk.page_count, side, n_all))
            else:
                self.set_action_ready(True, "将导出 %d 个 A3 面 · %s"
                                      % (bk.page_count, side))

    def export(self):
        """批量导出（右上角全局「导出文件」调用）：拼版列表里的全部 PDF。"""
        self._export_items(list(self.items), batch=True)

    def export_selected(self):
        """页脚「导出选中文件」：只导出列表里当前选中的那一个 PDF。"""
        it = self._current()
        if it is None or it.get("booklet") is None:
            QMessageBox.information(self, "提示", "请先在列表里选中一个已拼版的 PDF 文件。")
            return
        self._export_items([it], batch=False)

    def _export_items(self, todo, batch: bool = True):
        """把给定文件的骑马钉拼版结果导出。batch 只影响提示文案。"""
        todo = [it for it in todo if it.get("booklet") is not None]
        if not todo:
            QMessageBox.information(self, "提示", "请先导入要拼版的 PDF 文件。")
            return
        d = self.state.export_dir
        if not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return
        tag = "长边翻页" if self.flip == "long" else "短边翻页"
        outs, fails = [], []
        for it in todo:
            base = os.path.splitext(os.path.basename(it["path"]))[0]
            out = _unique(os.path.join(d, "%s_骑马钉_%s.pdf" % (base, tag)))
            try:
                engine()._pdf_save_with_dpi(it["booklet"], out)
                outs.append(out)
            except Exception as e:
                fails.append("%s：%s" % (os.path.basename(it["path"]), e))
        if outs:
            self.status.set_text(
                left="已导出 %d 个文件%s" % (len(outs), "" if batch else "（选中文件）"))
        if fails:
            QMessageBox.warning(self, "部分失败", "\n".join(fails))
            return
        if not outs:
            QMessageBox.information(self, "提示", "没有可导出的拼版结果。")
            return
        if len(outs) == 1:
            QMessageBox.information(
                self, "批量导出完成" if batch else "导出完成",
                "拼版完成，已保存到：\n%s" % outs[0])
        else:
            QMessageBox.information(
                self, "批量导出完成" if batch else "导出完成",
                "已导出 %d 个文件到：\n%s" % (len(outs), d))


# ------------------------------------------------------------------ PDF 拆分
class SplitDiagram(QWidget):
    """拆分预览：双页对照。

    左右只显示「当前这一组」的首尾两页（默认第 1 页 / 本组最后一页），
    点左半边翻上一组、点右半边翻下一组，不再把所有页平铺出来。
    """

    # 空态单击 → 请求批量导入 PDF
    import_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.total = 0
        self.per = 5
        self.path = None
        self.left_idx = 0          # 左页页码（0 基）
        self._pix = {}             # {页号: QPixmap}，按需渲染并缓存
        self.setMinimumHeight(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self._hover = 0            # -1 左 / 1 右 / 0 无
        self._hover_empty = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ---------- 数据
    def set_data(self, total: int, per: int, path: str = None):
        new_file = (path != self.path)
        self.total, self.per = int(total), max(1, int(per))
        if new_file:
            self._pix = {}
            self.left_idx = 0
        self.path = path
        if self.total <= 0:
            self.left_idx = 0
        else:
            self.left_idx = max(0, min(self.left_idx, self.total - 1))
        self._ensure_pair()
        if self.height() < 320:
            self.setMinimumHeight(320)
        self._hover_empty = False
        self.setCursor(Qt.CursorShape.PointingHandCursor
                       if (self.total <= 0 or not self.path)
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def reset_page(self):
        """重新导入文件时回到第 1 页。"""
        self.left_idx = 0
        self._ensure_pair()
        self.update()

    # ---------- 页对
    def _group_of(self, i: int) -> int:
        return i // self.per

    def _pair(self):
        """返回 (左页号, 右页号)。右页 = 本组最后一页；单页组时右页为 None。"""
        if self.total <= 0:
            return None, None
        l = max(0, min(self.left_idx, self.total - 1))
        g = self._group_of(l)
        r = min(self.total - 1, (g + 1) * self.per - 1)
        return l, (r if r != l else None)

    def _ensure_pair(self):
        """只为当前页对的两页渲染位图（按需，不预渲染整本）。"""
        l, r = self._pair()
        for idx in (l, r):
            if idx is None or idx in self._pix:
                continue
            self._pix[idx] = self._render(idx)

    def _render(self, idx: int):
        """渲染单页为 QPixmap（存大图，显示时平滑缩放不糊）。"""
        if not self.path or not os.path.isfile(self.path):
            return QPixmap()
        try:
            doc = fitz.open(self.path)
        except Exception:
            return QPixmap()
        try:
            if idx >= doc.page_count:
                return QPixmap()
            page = doc[idx]
            w = max(1.0, page.rect.width)
            zoom = 600.0 / w
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            img = QImage(pix.samples, pix.width, pix.height,
                         pix.stride, QImage.Format.Format_RGB888)
            return QPixmap.fromImage(img.copy())
        except Exception:
            return QPixmap()
        finally:
            doc.close()

    # ---------- 翻页
    def _half(self, x: float) -> int:
        return -1 if x < self.width() / 2 else 1

    def _prev(self):
        if self.total <= 0:
            return
        self._go(self.left_idx - self.per)

    def _next(self):
        if self.total <= 0:
            return
        self._go(self.left_idx + self.per)

    def _go(self, left: int):
        if self.total <= 0:
            return
        left = max(0, min(left, self.total - 1))
        if left == self.left_idx:
            return
        self.left_idx = left
        self._ensure_pair()
        self.update()

    def wheelEvent(self, e):
        if e.angleDelta().y() > 0:
            self._prev()
        elif e.angleDelta().y() < 0:
            self._next()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        # 还没导入文件：点一下就是批量导入 PDF
        if self.total <= 0 or not self.path:
            self.import_requested.emit()
            e.accept()
            return
        if self._half(e.position().x()) < 0:
            self._prev()
        else:
            self._next()

    def _can_flip(self):
        if self.total <= 0:
            return False
        return (self.left_idx > 0) or (self.left_idx + self.per <= self.total - 1)

    def mouseMoveEvent(self, e):
        if self.total <= 0 or not self.path:
            # 空态：整块都可点导入，给手型并做轻微高亮
            if not self._hover_empty:
                self._hover_empty = True
                self.update()
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        if self._hover_empty:
            self._hover_empty = False
        h = self._half(e.position().x()) if self._can_flip() else 0
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h
                           else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = 0
        self._hover_empty = False
        self.update()

    # ---------- 绘制
    def _page_rect(self, area: QRectF, pm: QPixmap) -> QRectF:
        """等比铺进给定区域并居中。"""
        if pm.isNull():
            return area
        avail_w = max(1.0, area.width() - 8)
        avail_h = max(1.0, area.height() - 8)
        k = min(avail_w / pm.width(), avail_h / pm.height())
        w, hh = pm.width() * k, pm.height() * k
        return QRectF(area.x() + (area.width() - w) / 2,
                      area.y() + (area.height() - hh) / 2, w, hh)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), c(T.CANVAS))

        if self.total <= 0 or not self.path:
            # 空态：虚线卡片 + 加号，点一下就是批量导入 PDF
            cw, ch = min(360.0, max(220.0, w * 0.5)), 120.0
            card = QRectF((w - cw) / 2, (h - ch) / 2, cw, ch)
            hot = getattr(self, "_hover_empty", False)
            p.setPen(QPen(c(T.INK if hot else T.BORDER_STRONG),
                          1.4 if hot else 1.0, Qt.PenStyle.DashLine))
            p.setBrush(c(T.PAPER if hot else T.SURFACE, 0.55 if hot else 0.35))
            p.drawRoundedRect(card, 10, 10)
            ic = QRectF(card.center().x() - 13, card.top() + 20, 26, 26)
            draw_icon(p, "plus", ic, c(T.TEXT_SUB if hot else T.TEXT_FAINT), 1.8)
            p.setPen(c(T.TEXT_2 if hot else T.TEXT_SUB))
            p.setFont(f(13, 500))
            p.drawText(QRectF(card.left(), ic.bottom() + 8, card.width(), 22),
                       int(Qt.AlignmentFlag.AlignCenter), "还没有导入要拆分的 PDF")
            p.setPen(c(T.TEXT_FAINT))
            p.setFont(f(11.5))
            p.drawText(QRectF(card.left(), ic.bottom() + 32, card.width(), 20),
                       int(Qt.AlignmentFlag.AlignCenter), "点击此处批量导入 PDF")
            p.end()
            return

        l, r = self._pair()
        self._ensure_pair()
        if l is None or l not in self._pix:
            p.setPen(c(T.TEXT_FAINT))
            p.setFont(f(12))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "正在生成预览…")
            p.end()
            return

        top_h, bot_h, pad = 14, 24, 20
        # 画布顶部不再画「文件名 · 共 N 页 · 第 X/Y 组」：
        # 这些信息已并入窗口底部全局信息栏，画布只留页面本身。

        area = QRectF(pad, top_h, w - pad * 2, max(60, h - top_h - bot_h))
        gap = 16
        half_w = (area.width() - gap) / 2
        lr = QRectF(area.x(), area.y(), half_w, area.height())
        rr = QRectF(area.x() + half_w + gap, area.y(), half_w, area.height())

        for rect, idx, cap in ((lr, l, "第 %d 页" % (l + 1)),
                               (rr, r, ("第 %d 页" % (r + 1)) if r is not None else None)):
            p.setPen(QPen(c(T.BORDER), 1))
            p.setBrush(c(T.PAPER))
            p.drawRect(rect)
            if idx is None:
                p.setPen(c(T.TEXT_FAINT))
                p.setFont(f(11))
                p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "本组只有 1 页")
                continue
            pm = self._pix.get(idx, QPixmap())
            if not pm.isNull():
                p.drawPixmap(self._page_rect(rect, pm), pm, QRectF(pm.rect()))
            p.setPen(c(T.TEXT_SUB))
            p.setFont(f(10))
            p.drawText(QRectF(rect.x(), rect.bottom() - 20, rect.width(), 18),
                       int(Qt.AlignmentFlag.AlignHCenter), cap)

        # 悬停高亮 + 底部翻页提示
        if self._hover:
            hx = 0.0 if self._hover < 0 else w / 2
            p.setBrush(QColor(0, 0, 0, 12))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(QRectF(hx, top_h, w / 2, h - top_h - bot_h))
        can_prev = self.left_idx > 0
        can_next = self.left_idx + self.per <= self.total - 1
        p.setFont(f(11))
        p.setPen(c(T.INK if can_prev else T.TEXT_FAINT))
        p.drawText(QRectF(pad, h - bot_h, w / 2 - pad, bot_h),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   "‹ 上一组（点左半边）" if can_prev else "")
        p.setPen(c(T.INK if can_next else T.TEXT_FAINT))
        p.drawText(QRectF(w / 2, h - bot_h, w / 2 - pad, bot_h),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   "下一组（点右半边）›" if can_next else "")
        p.end()


class SplitPage(DocToolPage):
    """PDF 拆分：批量导入，每个文件各自设置「按几页拆分」。"""

    def __init__(self, state, status, parent=None):
        super().__init__(state, status, parent)
        self.items = []          # [{"path", "pages", "per"}]
        self.sel = -1
        self.files_list = None
        self.total = 0

        self.diag = SplitDiagram()
        # 预览空态单击 → 批量导入 PDF
        self.diag.import_requested.connect(self.pick)
        self._lv.addWidget(self.diag, 1)
        # 原来画布下方那条「分组结果命名规则」独立提示条已取消：
        # 文件名/页数/组数/命名规则统一进窗口底部全局信息栏（见 _status_text）。

        src = self.add_card(self._card_split())
        # 与骑马钉页一致：卡片不拉伸，内容顶部对齐；列表自身固定高度。
        # 拉伸整卡会让「导入」按钮与「每 N 页」被推到卡片首尾，中间空一大片。
        src.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        src.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._card_split_widget = src
        # 底部「导出选中文件」已移除：导出统一走顶栏全局「导出文件」。
        # 翻页条由基类钉在检查器底部，这里打开它。
        self.show_nav_bar(with_paging=True)

    def _card_split(self) -> Card:
        """源文件 + 拆分设置合成一张卡。"""
        card = Card("文件与拆分")
        self.path_field = TextField("尚未选择 A4 PDF", align="left")
        self.path_field.setReadOnly(True)
        self.path_field.setToolTip("可一次导入多个 PDF，每个文件各自设置拆分页数")
        _row0 = Row("A4 PDF", self.path_field)
        card.add(_row0)
        b = FlatButton("导入（可多选）", icon="plus")
        b.clicked.connect(self.pick)
        b2 = FlatButton("清除")
        b2.clicked.connect(self.clear)
        _brow = btn_row(b, b2)
        card.add(_brow)

        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(240)     # 有下限，多余高度由 stretch=1 吃掉
        self.files_list.setFont(f(11))
        self.files_list.setWordWrap(False)
        # 关掉横向滚动条：长文件名靠 elide + 悬停提示，不撑出横向条
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.files_list.setStyleSheet(
            "QListWidget{background:%s;border:1px solid %s;border-radius:8px;"
            "padding:4px;color:%s;}"
            "QListWidget::item{padding:9px 10px;border-radius:5px;}"
            "QListWidget::item:selected{background:%s;color:%s;}"
            "QListWidget{font-size:11px;}"
            "QScrollBar:horizontal{height:0;}"
            % (T.PAPER, T.BORDER, T.TEXT, T.INK, T.INK_FG))
        self.files_list.currentRowChanged.connect(self._on_pick_row)
        self.files_list.setVisible(False)
        # stretch=1：多余高度只给它，其它行保持自身高度
        card.add(self.files_list, 1)

        self.per_field = NumField("5", "页")
        self.per_field.setFixedWidth(78)
        self.per_field.editingFinished.connect(self._on_per)
        per_row = QWidget()
        ph = QHBoxLayout(per_row)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(6)
        lb = QLabel("每")
        lb.setFont(f(12))
        lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        lb.setFixedWidth(52)
        lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ph.addWidget(lb, 0)
        # 减 / 加 两个小按钮，点一下就 ±1，不用手输
        minus = FlatButton("−", height=T.CTRL_H)
        minus.setFixedWidth(30)
        minus.clicked.connect(lambda: self._step_per(-1))
        ph.addWidget(minus, 0)
        ph.addWidget(self.per_field, 0)
        plus = FlatButton("+", height=T.CTRL_H)
        plus.setFixedWidth(30)
        plus.clicked.connect(lambda: self._step_per(1))
        ph.addWidget(plus, 0)
        self.per_hint = Hint("页拆分 · 只改选中的文件", align="left")
        self.per_hint.setWordWrap(False)      # 单行，不换行
        self.per_hint.setMinimumWidth(1)
        ph.addWidget(self.per_hint, 1)
        card.add(per_row)

        self.info = Hint("导入后自动统计页数并给出分组方案。", align="left")
        card.add(self.info)
        # 除列表外，其余行固定高度，不被 layout 均分拉高
        for _w in (_row0, _brow, per_row, self.info):
            _w.setSizePolicy(QSizePolicy.Policy.Preferred,
                             QSizePolicy.Policy.Fixed)
        return card

    def on_show(self):
        # 首次进入就同步一次：否则 diag 从未拿到数据，画面停在空态
        self._refresh()
        self.diag.update()

    # ---------- 导入
    def pick(self):
        ps, _ = QFileDialog.getOpenFileNames(
            self, "选择要拆分的 A4 PDF（可多选，各自设置页数）", "", "PDF 文件 (*.pdf)")
        if ps:
            self.add_files(ps)

    def _on_drop(self, paths):
        pdfs = [x for x in paths if x.lower().endswith(".pdf")]
        if pdfs:
            self.add_files(pdfs)

    def load(self, paths):
        self.clear()
        self.add_files(paths if isinstance(paths, list) else [paths])

    def add_files(self, paths):
        added = 0
        for p in (paths if isinstance(paths, list) else [paths]):
            if not p or not os.path.isfile(p):
                continue
            if any(os.path.normcase(it["path"]) == os.path.normcase(p) for it in self.items):
                continue
            try:
                doc = fitz.open(p)
                pages = doc.page_count
                doc.close()
                if pages <= 0:
                    continue
            except Exception as e:
                QMessageBox.warning(self, "无法打开",
                                    "无法打开 %s：%s" % (os.path.basename(p), e))
                continue
            self.items.append({"path": p, "pages": pages, "per": self._default_per()})
            added += 1
        if not added:
            return
        self.diag.reset_page()
        self._select(len(self.items) - 1)
        self._refresh_list()
        self._refresh()

    def _default_per(self) -> int:
        try:
            return max(1, min(999, int(self.per_field.value(5))))
        except Exception:
            return 5

    # ---------- 列表
    def _refresh_list(self):
        if self.files_list is None:
            return
        self.files_list.blockSignals(True)
        self.files_list.clear()
        for it in self.items:
            g = (it["pages"] + it["per"] - 1) // it["per"]
            # 行内只放文件名：一行同时塞文件名和统计，文件名只剩几个字、
            # 反而看不清是哪个文件。统计改到 tooltip 里。
            item = QListWidgetItem(os.path.basename(it["path"]))
            item.setToolTip("%s\n%d 页 · 按 %d 页拆 → %d 个 PDF"
                            % (it["path"], it["pages"], it["per"], g))
            self.files_list.addItem(item)
        self.files_list.setCurrentRow(self.sel if self.sel >= 0 else -1)
        self.files_list.blockSignals(False)
        self.files_list.setVisible(bool(self.items))
        self._sync_card_stretch(getattr(self, "_card_split_widget", None), bool(self.items))
        self.path_field.setText(self._summary_text())

    def _summary_text(self) -> str:
        if not self.items:
            return ""
        if len(self.items) == 1:
            return os.path.basename(self.items[0]["path"])
        return "%s 等 %d 个文件" % (os.path.basename(self.items[0]["path"]), len(self.items))

    def _current(self):
        if 0 <= self.sel < len(self.items):
            return self.items[self.sel]
        return None

    def _select(self, row: int, force: bool = False):
        if not self.items:
            self.sel = -1
            return
        row = max(0, min(row, len(self.items) - 1))
        same = (row == self.sel)
        self.sel = row
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.setCurrentRow(row)
            self.files_list.blockSignals(False)
        self.per_field.setText(str(self.items[row]["per"]))
        # 明确告诉用户这一行作用于哪个文件
        self.per_hint.setText("页拆分 · 正在改：%s" % os.path.basename(self.items[row]["path"]))
        if not same or force:
            self._refresh()
        self._sync_nav_buttons()

    def _on_pick_row(self, row: int):
        if row >= 0:
            self._select(row)

    def clear(self):
        self.items = []
        self.sel = -1
        self.path_field.clear()
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.clear()
            self.files_list.setVisible(False)
            self.files_list.blockSignals(False)
        self.diag.reset_page()
        self._sync_card_stretch(getattr(self, "_card_split_widget", None), False)
        self._refresh()

    def _per(self) -> int:
        try:
            v = int(self.per_field.value(5))
        except Exception:
            v = 5
        return max(1, min(999, v))

    def reset_values(self):
        self.clear()
        self.per_field.setText("5")
        self._refresh()

    def _step_per(self, d: int):
        """每 N 页 加减 1（1..999）。"""
        v = max(1, min(999, self._per() + d))
        self.per_field.setText(str(v))
        self._on_per()

    def _on_per(self):
        it = self._current()
        if it is not None:
            it["per"] = self._per()
            self._refresh_list()
        self._refresh()

    # ---------- 汇总与导出
    def _nav_page_bounds(self):
        """PDF 拆分：能不能翻到上一页 / 下一页（逐页，不按组）。"""
        d = getattr(self, "diag", None)
        if d is None or getattr(d, "total", 0) <= 0:
            return False, False
        return d.left_idx > 0, d.left_idx < d.total - 1

    def _nav_step(self, delta: int):
        """翻当前文件的页面（逐页 ±1），不是按组跳。"""
        d = getattr(self, "diag", None)
        if d is None or getattr(d, "total", 0) <= 0:
            return
        d._go(d.left_idx + delta)
        self._sync_nav_buttons()

    def _refresh(self):
        it = self._current()
        if it is None:
            self.total = 0
            self.diag.set_data(0, self._per(), None)
            self.info.setText("导入后自动统计页数并给出分组方案。")
            self._btn_hint = "请先导入要拆分的 PDF"
            self.set_action_ready(False, "")
            self._push_status()
            return
        self.total = it["pages"]
        per = it["per"]
        groups = (it["pages"] + per - 1) // per
        # 预览画的是列表里选中的那个文件本身，不是抽象页块
        self.diag.set_data(it["pages"], per, it["path"])
        if len(self.items) > 1:
            total_files = sum((x["pages"] + x["per"] - 1) // x["per"] for x in self.items)
            self.info.setText("已导入 %d 个文件 · 点列表切换 · 合计将导出 %d 个 PDF"
                              % (len(self.items), total_files))
            self.set_action_ready(
                True, "选中文件将拆成 %d 个 PDF（整批 %d 个走右上角导出）"
                      % (groups, total_files))
        else:
            self.info.setText("共 %d 页 → 将导出 %d 个 PDF" % (it["pages"], groups))
            self.set_action_ready(True, "将导出 %d 个 PDF · 每 %d 页一个" % (groups, per))
        self._push_status()

    # ---------- 底部全局信息栏
    def _status_text(self):
        """本页要显示在窗口底部信息栏里的信息（切到本页时自动刷新）。"""
        it = self._current()
        if it is None:
            return {"left": "PDF 拆分 · 就绪",
                    "mid": "选择「原文件名_拆分_序号_第X-Y页.pdf」命名 · 每 N 页一组",
                    "right": "0 个文件"}
        groups = (it["pages"] + it["per"] - 1) // it["per"]
        name = os.path.basename(it["path"])
        if len(self.items) > 1:
            total_files = sum((x["pages"] + x["per"] - 1) // x["per"]
                              for x in self.items)
            return {
                "left": "PDF 拆分 · %s 共 %d 页 → %d 组（每 %d 页一组）"
                        % (name, it["pages"], groups, it["per"]),
                "mid": "已导入 %d 个文件 · 整批将导出 %d 个 PDF" % (len(self.items),
                                                            total_files),
                "right": "%d 个文件" % len(self.items),
            }
        return {
            "left": "PDF 拆分 · %s 共 %d 页 → %d 组（每 %d 页一组）"
                    % (name, it["pages"], groups, it["per"]),
            "mid": "分组结果会以「原文件名_拆分_序号_第X-Y页.pdf」命名",
            "right": "%d 个文件" % len(self.items),
        }

    def _push_status(self):
        try:
            self.status.set_text(**self._status_text())
        except Exception:
            pass

    def export(self):
        """批量导出（右上角全局「导出文件」调用）：拆分列表里的全部 PDF。"""
        self._export_items(list(self.items), batch=True)

    def export_selected(self):
        """页脚「导出选中文件」：只拆列表里当前选中的那一个 PDF。"""
        it = self._current()
        if it is None:
            QMessageBox.information(self, "提示", "请先在列表里选中一个 PDF 文件。")
            return
        self._export_items([it], batch=False)

    def _export_items(self, todo, batch: bool = True):
        """按各自「每 N 页」把给定文件拆开导出。batch 只影响提示文案。"""
        if not todo:
            QMessageBox.information(self, "提示", "请先导入要拆分的 PDF 文件。")
            return
        d = self.state.export_dir
        if not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return
        outs, fails = [], []
        for it in todo:
            per = max(1, it["per"])
            base = os.path.splitext(os.path.basename(it["path"]))[0]
            try:
                src = fitz.open(it["path"])
            except Exception as e:
                fails.append("%s：%s" % (base, e))
                continue
            try:
                total = src.page_count
                for i, start in enumerate(range(0, total, per)):
                    end = min(start + per, total)
                    out = fitz.open()
                    try:
                        out.insert_pdf(src, from_page=start, to_page=end - 1)
                        dst = _unique(os.path.join(
                            d, "%s_拆分_%s_第%d-%d页.pdf"
                            % (base, str(i + 1).zfill(2), start + 1, end)))
                        out.save(dst, garbage=3, deflate=True)
                        outs.append(dst)
                    finally:
                        out.close()
            except Exception as e:
                fails.append("%s：%s" % (base, e))
            finally:
                src.close()
        if outs:
            self.status.set_text(
                left="已导出 %d 个 PDF 到 %s%s"
                     % (len(outs), d, "" if batch else "（选中文件）"))
        if fails:
            QMessageBox.warning(self, "部分失败", "\n".join(fails))
            return
        if not outs:
            QMessageBox.information(self, "提示", "没有可导出的拆分结果。")
            return
        title = "批量导出完成" if batch else "导出完成"
        QMessageBox.information(self, title,
                                "已导出 %d 个 PDF 文件到：\n%s" % (len(outs), d))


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
