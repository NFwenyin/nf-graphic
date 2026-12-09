# -*- coding: utf-8 -*-
"""证件照人物换底页（对齐 v8 旧版引擎：抠像 → 换底 → 规格 / 自定义尺寸 → 批量排版拼版）。

与旧版 v8 一致的能力：
  · 左「原图」窗口：缩略图墙，单击空白即可批量导入；点击缩略图选中；DELETE 删除
  · 右「成品预览」：拖动窗口 = 预览翻张（不做人像位移，保持与 v8 出图 100% 一致）
  · 规格：原图尺寸 / 常用尺寸 / 自定义尺寸（mm）
  · 底色：常用色块 + 颜色代码
  · 导出格式：JPG / PDF / PNG / BMP / WEBP / JPEG
  · 批量排版：启用 / 单人重复 / 所有人拼版 / 版面（含自定义版面）/ 行 / 列 / 间隔 / 角线
处理一律走引擎 _idp_photo_replica（Hivision 原版流水线），与 v8 同一套代码。
"""
from __future__ import annotations

import os

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QSizePolicy, QVBoxLayout, QWidget,
)

from nfcore import (
    T, CanvasView, Section as Card, CheckRow, ComboField, FlatButton, Hint,
    NumField, SwatchRow, engine, f, pil_to_pix, style_box,
)
from page_id import ThumbGrid
from page_pdf import DocToolPage

IMG_EXTS = ("png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff")
ORIGINAL = "原图尺寸"       # 导入啥尺寸导出啥尺寸（仅换底，不改像素）
CUSTOM = "自定义尺寸…"
# 证件照常用底色（下拉与色块共用同一份数据，序号严格一一对应）。
# 依据机关证件照公开规范整理：
#   白底 #FFFFFF（人事考试/身份证/护照）；
#   蓝底三档：#438EDB 人事政务标准宝蓝、#0066CC 政务蓝、#3492C4 单位指定专用蓝；
#   红底三档：#DC143C 结婚登记柔和深红、#FF0000 鲜艳红、#AA0000 暗红；
#   海马体：连锁影楼风格底色（浅灰蓝调），常用于形象照/简历照。
STD_BGS = (
    ("纯白",     (255, 255, 255)),   # #FFFFFF  人事考试/身份证/护照
    ("国标蓝",   (67, 142, 219)),    # #438EDB  人事政务标准宝蓝
    ("政务蓝",   (0, 102, 204)),     # #0066CC  深政务蓝（公务员/报名系统）
    ("国标红",   (220, 20, 60)),     # #DC143C  结婚登记柔和深红
    ("亮红",     (255, 0, 0)),       # #FF0000  鲜艳红
    ("暗红",     (170, 0, 0)),       # #AA0000  暗红
    ("海马体",   (226, 235, 242)),   # #E2EBF2  影楼风格浅灰蓝
    ("浅灰",     (240, 240, 240)),   # #F0F0F0  仅限出入境/部分采集
)
BG_ITEMS = tuple(x[0] for x in STD_BGS)
GB_BGS = STD_BGS      # 兼容旧引用
SHEET_CUSTOM = "自定义版面…"
FMT_ITEMS = ("JPG", "PDF", "PNG", "BMP", "WEBP", "JPEG")
FMT_DEFAULT = 0


def parse_hex(text: str):
    """'#438EDB' / '438EDB' / '4AD' → (r, g, b)；非法返回 None。"""
    s = (text or "").strip().lstrip("#").strip()
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return None
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def hex_of(rgb) -> str:
    return "#%02X%02X%02X" % tuple(int(x) for x in tuple(rgb)[:3])


def _row_widget(layout) -> QWidget:
    """把一段 QHBoxLayout 包成一个控件：分区卡只能 addWidget。"""
    w = QWidget()
    w.setStyleSheet("background:transparent;")
    layout.setContentsMargins(0, 0, 0, 0)
    w.setLayout(layout)
    return w


class IdPhotoPage(DocToolPage):
    """证件照人物换底（v8 引擎）。"""

    def __init__(self, state, status, parent=None):
        super().__init__(state, status, parent)
        eng = engine()
        # 尺寸 / 底色 / 版面清单全部沿用 v8 常量，保证出图与旧版逐像素一致
        self.sizes = list(eng._IDP_REPLICA_SIZES)
        # 底色数据：下拉与色块共用同一份（下标一一对应，点色块=选中同序号的项）
        self.bgs = [(n, rgb) for n, rgb in STD_BGS]
        self.sheet_presets = list(eng._IDP_SHEETS)
        self.custom_mm = (25.0, 35.0)          # 自定义尺寸默认（标准一寸）
        self.custom_sheet_mm = (152.0, 102.0)  # 自定义版面默认（6寸横）
        self.items = []                        # [{'src','out','name','sheet'}]
        self.idx = 0
        self._sheet_pages = []                 # 当前批次拼版结果（PIL 列表）
        self._sheet_i = 0
        self._sheet_note = "批量排版未启用（成品按单张导出）"
        self._tone_note = ""

        # 照搬 v8.0.5 的两列结构：左（导入窗口）+ 右（一个预览窗口）。
        # 参数卡由 add_card 放进右侧检查器列，不在中间占栏。
        # 最左边的竖向导航栏由主窗口提供，不在此页。
        body = QWidget()
        bh = QHBoxLayout(body)
        bh.setContentsMargins(0, 0, 0, 0)
        bh.setSpacing(12)

        # ① 导入窗口（缩略图墙）
        lbox = QWidget()
        lv = QVBoxLayout(lbox)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        # 导入/清除按钮已移到右栏页脚（叠在「开始处理」上方），左栏只放缩略图墙
        # 4 列：按可用宽度自适应排 4 列，右栏不会剩一大条空白
        self.grid = ThumbGrid((118, 118), reorderable=False, cols=4)
        self.grid.picked.connect(self._on_grid_pick)
        self.grid.set_empty_clickable(True)
        self.grid.import_requested.connect(self.pick)
        self.grid.delete_requested.connect(self.remove_one)
        self.grid.set_empty_text(
            "点击此处或「导入图片」，可一次导入多张。\n"
            "点击缩略图切换预览；选中后按 DELETE 键可删除。")
        lv.addWidget(self.grid, 1)
        bh.addWidget(lbox, 1)

        # ② 预览窗口（v8.0.5 只有一个预览窗：显示当前这张换底后的成品）
        # 这里只负责看，不接导入：批量导入归左侧导入窗口，避免两处都能点导入。
        self.canvas = CanvasView("成品预览")
        self.canvas.files_dropped.connect(self._on_drop)
        # 空态直接显示白底纸张：还没导入先看到白底效果，不放「点击导入」虚线卡
        self.canvas.set_white_empty((25, 35))
        # 预览窗口内调整人像：拖动=移动（松手近中心自动吸附）、滚轮=缩放
        self.canvas.set_adjust_mode(True, crosshair=True)
        self.canvas.person_dragged.connect(self._on_person_drag)
        self.canvas.person_zoomed.connect(self._on_person_zoom)
        self._drag_base = None
        bh.addWidget(self.canvas, 1)
        self._lv.addWidget(body, 1)
        self._lv.addWidget(self._nav_bar())

        # 卡片顺序：处理参数 → 批量排版 → 肤色校准 → 肤色分析
        self.add_card(self._card_params())
        self.add_card(self._card_sheet())
        self.add_card(self._card_tone())
        self._card_analyze = self.add_card(self._card_analyze())
        # 右下角「导出全部成品」已取消：统一走右上角全局「导出文件」（调 export()）。
        # 自上而下：导入图片 → 清除全部 → 刷新 → 单张抠图；「开始处理」固定在最底部
        self.add_footer("请先导入照片", "开始处理", self.process, icon="play",
                        stack=[("导入图片", self.pick, True),
                               ("清除全部", self.clear, False),
                               ("刷新", self.refresh_thumbs, False),
                               ("单张抠图", self.process_one, False)])
        self.btn_imp = self._stack_btns[0]
        self.btn_clr = self._stack_btns[1]
        self.btn_refresh = self._stack_btns[2]
        self.btn_one = self._stack_btns[3]
        # 顶栏 DPI / 颜色模式 / 导出目录一变，本页底部信息栏立刻跟着刷新
        try:
            self.state.changed.connect(self._on_global_changed)
        except Exception:
            pass

    def _on_global_changed(self):
        self._push_status()

    def on_global_changed(self):
        """主窗口切页/改全局设置时可调用（与 _on_global_changed 等价）。"""
        self._push_status()

    # ------------------------------------------------------------ 组件
    def _nav_bar(self) -> QWidget:
        box = QWidget()
        box.setFixedHeight(44)
        style_box(box, "background:%s;border:1px solid %s;border-radius:8px;"
                       % (T.SURFACE, T.BORDER))
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(8)
        h.addStretch(1)
        self.prev_btn = FlatButton("上一张", height=26)
        self.prev_btn.clicked.connect(lambda: self._goto(self.idx - 1))
        self.nav_label = QLabel("第 0 / 0 张")
        self.nav_label.setFont(f(11))
        self.nav_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        self.nav_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.nav_label.setMinimumWidth(96)
        self.next_btn = FlatButton("下一张", height=26)
        self.next_btn.clicked.connect(lambda: self._goto(self.idx + 1))
        # 人像位移/缩放实时读数 + 复位
        self.adj_label = QLabel("位移 0.00 / 0.00mm · 缩放 100%")
        self.adj_label.setFont(f(11))
        self.adj_label.setStyleSheet("color:%s;background:transparent;" % T.TEXT_HINT)
        self.reset_btn = FlatButton("复位", height=26)
        self.reset_btn.clicked.connect(self._reset_adjust)
        self.reset_btn.setToolTip("人像位移与缩放回到默认位置（100%）")
        h.addWidget(self.prev_btn)
        h.addWidget(self.nav_label)
        h.addWidget(self.next_btn)
        h.addSpacing(10)
        h.addWidget(self.adj_label)
        h.addWidget(self.reset_btn)
        h.addStretch(1)
        return box

    def _card_params(self) -> Card:
        """处理参数（四行）：规格 / 自定义 / 底色+颜色代码 / 标准色块。
        规格与自定义各占一整行，控件拉伸填满，不会被挤到卡片边缘外面。"""
        card = Card("处理参数")

        # 第 1 行：规格下拉（独占整行，长尺寸名也放得下）
        self.size_combo = ComboField(
            [ORIGINAL] + [s[0] for s in self.sizes] + [CUSTOM], 1)
        self.size_combo.currentIndexChanged.connect(self._on_size)
        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(6)
        r1.addWidget(self._lab("规格"))
        r1.addWidget(self.size_combo, 1)
        card.add(_row_widget(r1))

        # 第 2 行：自定义 宽 mm × 高 mm（两框拉伸填满整行）
        self.mm_w = NumField("%.0f" % self.custom_mm[0], "mm")
        self.mm_h = NumField("%.0f" % self.custom_mm[1], "mm")
        for fld in (self.mm_w, self.mm_h):
            fld.setMinimumWidth(72)
            fld.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            fld.editingFinished.connect(self._on_custom_mm)
        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(6)
        r2.addWidget(self._lab("自定义"))
        r2.addWidget(self.mm_w, 1)
        r2.addWidget(self._lab("×"))
        r2.addWidget(self.mm_h, 1)
        card.add(_row_widget(r2))
        self._sync_custom_enabled()

        # 第 3 行：底色下拉 + 颜色代码
        self.bg_combo = ComboField(list(BG_ITEMS) + ["自定义"], 0)   # 默认纯白
        self.bg_combo.currentIndexChanged.connect(self._on_bg)
        self.hex_field = NumField("", "")
        self.hex_field.setText(hex_of(self.bgs[0][1]))
        self.hex_field.setMinimumWidth(76)
        self.hex_field.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Fixed)
        self.hex_field.editingFinished.connect(self._on_hex)
        self.bg_combo.setFixedWidth(96)        # 约 6 个字符宽
        self.bg_combo.setSizePolicy(QSizePolicy.Policy.Fixed,
                                    QSizePolicy.Policy.Fixed)
        r3 = QHBoxLayout()
        r3.setContentsMargins(0, 0, 0, 0)
        r3.setSpacing(6)
        r3.addWidget(self._lab("底色"))
        r3.addWidget(self.bg_combo)
        r3.addSpacing(14)                      # 与右侧「颜色代码」拉开距离
        r3.addWidget(self._lab("颜色代码"))
        r3.addWidget(self.hex_field, 1)        # 颜色代码吃掉剩余宽度
        card.add(_row_widget(r3))

        # 第 4 行：国家标准机关证件照色块，点一下直接换底
        self.gb_swatch = SwatchRow([c[1] for c in STD_BGS],
                                   self.bg_combo.currentIndex(),
                                   flex=True, height=T.CTRL_H)
        self.gb_swatch.picked.connect(self._on_gb_swatch)
        self.gb_swatch.setToolTip("点击色块切换底色（与上方下拉联动）")
        r4 = QHBoxLayout()
        r4.setContentsMargins(0, 0, 0, 0)
        r4.setSpacing(6)
        r4.addWidget(self._lab("标准底色"))
        r4.addWidget(self.gb_swatch, 1)      # 色块吃满整行
        card.add(_row_widget(r4))
        return card

    def _card_tone(self) -> Card:
        """肤色校准（两行）：启用挂右上；基准+分区匹配一行。"""
        card = Card("肤色校准")
        # 「启用」挪到标题右边、贴右边缘
        self.chk_tone = CheckRow("启用（需↓刷新）", False)
        self.chk_tone.toggled.connect(self._on_tone)
        card.add_header(self.chk_tone)

        self.tone_mode = ComboField(["全批中位（自动）", "以选中为基准"], 0)
        self.tone_mode.currentIndexChanged.connect(self._on_tone)
        self.tone_mode.setMinimumWidth(118)
        self.chk_band = CheckRow("分区匹配", False)
        self.chk_band.toggled.connect(self._on_tone)
        # 肤色分析（照 v8 移植）：逐张列出 Y/Cb/Cr 与相对中位偏差
        self.btn_analyze = FlatButton("分析", height=28)
        self.btn_analyze.setFixedWidth(56)
        self.btn_analyze.setToolTip("逐张查看肤色 Y/Cb/Cr 与相对中位的偏差")
        self.btn_analyze.clicked.connect(self.analyze_skin)
        r = QHBoxLayout()
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(6)
        r.addWidget(self._lab("基准"))
        r.addWidget(self.tone_mode, 1)
        r.addWidget(self.btn_analyze)
        r.addWidget(self.chk_band)
        card.add(_row_widget(r))
        # 卡片内状态行：启用后立刻在这里显示"对齐了几张、偏差多少"，
        # 不用去底部状态栏找——之前反馈"启用后没反应"就是因为反馈只看得到底部那行。
        self.tone_hint = Hint("勾选「启用」后按基准统一整批肤色。")
        card.add(self.tone_hint)
        return card

    def _card_analyze(self) -> Card:
        """肤色分析结果（卡片列表，不弹窗）：点「分析」直接在这里列出每张数据。"""
        card = Card("肤色分析")
        self.ana_head = Hint("点「肤色校准」里的「分析」，逐张列出 Y/Cb/Cr 与偏差。")
        card.add(self.ana_head)
        # 结果列表：可滚动，固定矮高度，不挤占其他卡
        self.ana_list = QListWidget()
        self.ana_list.setFixedHeight(118)
        self.ana_list.setFont(f(11))
        self.ana_list.setWordWrap(False)
        self.ana_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ana_list.setStyleSheet(
            "QListWidget{background:%s;border:1px solid %s;border-radius:8px;"
            "padding:4px;color:%s;}"
            "QListWidget::item{padding:4px 6px;border-radius:4px;}"
            "QListWidget::item:selected{background:%s;color:%s;}"
            % (T.PAPER, T.BORDER, T.TEXT, T.INK, T.INK_FG))
        card.add(self.ana_list)
        return card

    def _card_sheet(self) -> Card:
        """批量排版（三行，每行都吃满整行不留空）：
        拼版+版面 / 自定义宽×高 / 行+列+间隔+角线。"""
        card = Card("批量排版")
        self.chk_sheet = CheckRow("启用（需↓刷新）", False)
        self.chk_sheet.toggled.connect(self._on_sheet_opt)
        card.add_header(self.chk_sheet)

        # 第 1 行：拼版（短，2 份）+ 版面（长，5 份，容量给「6寸横 152×102mm」）
        self.sheet_mode = ComboField(["单人重复", "所有人拼版"], 0)
        self.sheet_mode.currentIndexChanged.connect(self._on_sheet_opt)
        names = [x[0] for x in self.sheet_presets] + [SHEET_CUSTOM]
        self.sheet_size = ComboField(names, 0)
        self.sheet_size.currentIndexChanged.connect(self._on_sheet_size)
        self.sheet_mode.setMinimumWidth(76)
        self.sheet_mode.setSizePolicy(QSizePolicy.Policy.Fixed,
                                      QSizePolicy.Policy.Fixed)
        self.sheet_size.setMinimumWidth(120)
        self.sheet_size.setSizePolicy(QSizePolicy.Policy.Expanding,
                                      QSizePolicy.Policy.Fixed)
        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(6)
        r1.addWidget(self._lab("拼版"))
        r1.addWidget(self.sheet_mode)          # 固定宽，不再抢右侧空间
        r1.addWidget(self._lab("版面"))
        r1.addWidget(self.sheet_size, 1)       # 吃掉全部剩余宽度，右端不留空
        card.add(_row_widget(r1))

        # 第 2 行：自定义宽 × 高（两个框对半分，吃满整行）
        self.sheet_w = NumField("%.0f" % self.custom_sheet_mm[0], "mm")
        self.sheet_h = NumField("%.0f" % self.custom_sheet_mm[1], "mm")
        for fld in (self.sheet_w, self.sheet_h):
            fld.setMinimumWidth(80)
            fld.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            fld.editingFinished.connect(self._on_custom_sheet)
        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(6)
        r2.addWidget(self._lab("自定义"))
        r2.addWidget(self.sheet_w, 1)
        r2.addWidget(self._lab("×"))
        r2.addWidget(self.sheet_h, 1)
        card.add(_row_widget(r2))

        # 第 3 行：行 + 列 + 间隔 + 角线（间隔吃满，右端不留白）
        self.rows_field = NumField("0", "")
        self.cols_field = NumField("0", "")
        for fld in (self.rows_field, self.cols_field):
            fld.setMinimumWidth(46)
            fld.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            fld.editingFinished.connect(self._on_sheet_opt)
        self.gap_field = NumField("0.2", "mm")
        self.gap_field.setMinimumWidth(72)
        self.gap_field.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Fixed)
        self.gap_field.editingFinished.connect(self._on_sheet_opt)
        self.chk_marks = CheckRow("角线", True)
        self.chk_marks.toggled.connect(self._on_sheet_opt)
        r3 = QHBoxLayout()
        r3.setContentsMargins(0, 0, 0, 0)
        r3.setSpacing(5)
        r3.addWidget(self._lab("行"))
        r3.addWidget(self.rows_field, 2)
        r3.addWidget(self._lab("列"))
        r3.addWidget(self.cols_field, 2)
        r3.addWidget(self._lab("间隔"))
        r3.addWidget(self.gap_field, 4)
        r3.addWidget(self.chk_marks)
        card.add(_row_widget(r3))
        return card

    def _lab(self, text: str, color: str = None) -> QLabel:
        """卡片里的行内小标签（统一字号与颜色，不换行、不抢宽度）。"""
        lb = QLabel(text)
        lb.setFont(f(11))
        lb.setStyleSheet("color:%s;background:transparent;"
                         % (color or T.TEXT_HINT))
        lb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        lb.setWordWrap(False)
        return lb

    def _on_gb_swatch(self, i: int):
        """点标准色块 → 下拉切到同序号那一项（下标一一对应，不做颜色比对）。"""
        if not (0 <= i < len(self.bgs)):
            return
        if self.bg_combo.currentIndex() == i:
            # 已经是这一项：setCurrentIndex 不会发信号，直接走一次换底
            self._on_bg(i)
        else:
            # 换一项：setCurrentIndex 会触发 currentIndexChanged → _on_bg，
            # 这里不要再手动调一次（会二次换底、且第二次 todo 为空误触作废成品）
            self.bg_combo.setCurrentIndex(i)

    def _sync_swatch(self, i: int):
        """下拉/色码变化后，把色块高亮同步过去（找不到就取消高亮）。"""
        try:
            cur = i if 0 <= i < len(self.bgs) else -1
            if hasattr(self.gb_swatch, "set_current"):
                self.gb_swatch.set_current(cur)
        except Exception:
            pass

    # ------------------------------------------------------------ 参数
    def _size_mm(self):
        """返回 (宽mm, 高mm)；None 表示「原图尺寸」。"""
        i = self.size_combo.currentIndex()
        if i == 0:
            return None
        if 1 <= i <= len(self.sizes):
            s = self.sizes[i - 1]
            return (s[1], s[2])
        return self.custom_mm

    def _bg_rgb(self):
        i = self.bg_combo.currentIndex()
        if 0 <= i < len(self.bgs):
            return tuple(self.bgs[i][1][:3])
        return parse_hex(self.hex_field.text()) or tuple(self.bgs[0][1][:3])

    def _sheet_mm(self):
        i = self.sheet_size.currentIndex()
        if 0 <= i < len(self.sheet_presets):
            s = self.sheet_presets[i]
            return (s[1], s[2])
        return self.custom_sheet_mm

    def _dpi(self) -> int:
        """顶栏 DPI。「原图」/非法值 → 0，表示跟随图片自身 DPI（与 v8 一致）。"""
        t = (self.state.dpi or "").strip()
        if not t or not t.isdigit():
            return 0
        return int(t)

    def _dpi_or(self, default: int = 300) -> int:
        """要具体数值时用这个：0（原图档）退回 default。"""
        d = self._dpi()
        return d if d > 0 else default

    # ------------------------------------------------------------ 联动
    def _sync_custom_enabled(self):
        on = self.size_combo.currentIndex() == len(self.sizes) + 1
        for fld in (self.mm_w, self.mm_h):
            fld.setEnabled(on)
        if on:
            return
        mm = self._size_mm()
        if mm:
            self.mm_w.setText("%.0f" % mm[0])
            self.mm_h.setText("%.0f" % mm[1])

    def _on_size(self, _i: int):
        if self.size_combo.currentIndex() == len(self.sizes) + 1:
            self.mm_w.setText("%.0f" % self.custom_mm[0])
            self.mm_h.setText("%.0f" % self.custom_mm[1])
        self._sync_custom_enabled()
        # 换规格会改变成品尺寸：自动重算，而不是把成品/拼版全作废
        self._reprocess_for_size()

    def _reprocess_for_size(self):
        """规格变了：按新尺寸重出成品，并立即重排拼版（不用再点「开始处理」）。"""
        self._sync_empty_preview()
        if not any(it.get("out") is not None for it in self.items):
            self._render()
            return
        self.process(auto=True)

    def _on_custom_mm(self):
        try:
            w = max(5.0, min(600.0, self.mm_w.value(self.custom_mm[0])))
            h = max(5.0, min(600.0, self.mm_h.value(self.custom_mm[1])))
        except Exception:
            return
        self.custom_mm = (w, h)
        self.size_combo.setCurrentIndex(len(self.sizes) + 1)
        self._reprocess_for_size()

    def _on_bg(self, i: int):
        if 0 <= i < len(self.bgs):
            self.hex_field.setText(hex_of(self.bgs[i][1]))
        self._sync_swatch(i)
        self._recompose_bg()

    def _on_hex(self):
        rgb = parse_hex(self.hex_field.text())
        if rgb is None:
            self.hex_field.setText(hex_of(self._bg_rgb()))
            return
        self.hex_field.setText(hex_of(rgb))
        self.bg_combo.setCurrentIndex(len(self.bgs))     # 切到「自定义」
        self._sync_swatch(-1)                            # 色块取消高亮
        self._recompose_bg()

    def _recompose_bg(self):
        """换底色：用已存的前景 RGBA 直接重合成，不重跑抠图（与 v8 一致）。

        没有前景缓存（还没处理过）时退回「参数已改，请重新处理」的老逻辑。
        """
        bg = self._bg_rgb()
        eng = engine()
        todo = [it for it in self.items
                if it.get("fg") is not None and it.get("bg_used") != bg]
        if not todo:
            # 没有需要换底的（参数没变 / 已换过）：不要作废成品，
            # 只有当真的还没抠过（无前景缓存）时才退回「请重新处理」
            if any(it.get("fg") is None and it.get("out") is not None
                   for it in self.items):
                self._mark_dirty()
            self._render()
            self._push_status()
            return
        for it in todo:
            try:
                it["out"] = eng._idp_recompose_bg(it["fg"], bg)
                it["bg_used"] = bg
                it["tone"] = None      # 底色一变，旧肤色结果作废
            except Exception:
                pass
        if self.chk_tone.isChecked():
            self._on_tone()            # 底色换了，肤色按新成品再对齐一次
        self._sync_empty_preview()     # 没有成品时预览窗底色也跟着变
        self._render()
        if any(it.get("out") is not None for it in self.items):
            self._fill_grid(force=True)   # 换底色后缩略图同步换色
        self._sync_footer()
        self.info_update("已换底色（%s），未重新抠图" % self._bg_name())

    def _bg_name(self) -> str:
        i = self.bg_combo.currentIndex()
        return self.bgs[i][0] if 0 <= i < len(self.bgs) else "自定义色"

    def _on_sheet_size(self, _i: int):
        if self.sheet_size.currentIndex() < len(self.sheet_presets):
            name = self.sheet_presets[self.sheet_size.currentIndex()][0]
            dr, dc = 0, 0
            for key, r, c in engine()._IDP_SHEET_DEFAULTS:
                if name.startswith(key):
                    dr, dc = r, c
            self.rows_field.setText(str(dr))    # 0 = 自动
            self.cols_field.setText(str(dc))
        self._on_sheet_opt()

    def _on_custom_sheet(self):
        try:
            w = max(20.0, min(1200.0, self.sheet_w.value(self.custom_sheet_mm[0])))
            h = max(20.0, min(1200.0, self.sheet_h.value(self.custom_sheet_mm[1])))
        except Exception:
            return
        self.custom_sheet_mm = (w, h)
        self.sheet_size.setCurrentIndex(len(self.sheet_presets))
        self._on_sheet_opt()

    def _on_sheet_opt(self, *_a):
        """拼版参数（行/列/间隔/角线/版面/拼版方式）一改就即时重排。"""
        self._sheet_pages = []
        for it in self.items:
            it["sheet"] = None
        if self.chk_sheet.isChecked() and any(
                it["out"] is not None for it in self.items):
            # 已启用且有成品：立即按新参数重排，不必再点一次「开始处理」
            try:
                self._build_sheets()
            except Exception:
                pass
        self._render()
        self._update_sheet_info()

    def _update_sheet_info(self):
        """拼版摘要存成字符串，统一在底部信息栏显示（卡内不再放灰字）。"""
        if not self.chk_sheet.isChecked():
            self._sheet_note = "批量排版未启用（成品按单张导出）"
            self._push_status()
            return
        eng = engine()
        mm = self._sheet_mm()
        pm = self._size_mm() or (25.0, 35.0)
        try:
            gap = max(0.0, min(20.0, self.gap_field.value(0.2)))
        except Exception:
            gap = 0.2
        mr, mc = eng._idp_fit_count(mm, pm, gap)
        rq = int(self.rows_field.value(0) or 0)
        cq = int(self.cols_field.value(0) or 0)
        r = int(max(1, min(rq or mr, mr)))
        c = int(max(1, min(cq or mc, mc)))
        # 把实际生效的行列回填到框里：
        # 原来只"超上限时夹回"，框里是 0 就一直显示 0，用户以为没联动。
        # 现在启用排版后立即显示真实行列数，改版面也会同步刷新。
        if rq != r:
            self.rows_field.setText(str(r))
        if cq != c:
            self.cols_field.setText(str(c))
        self._sheet_note = ("每版 %d 行 × %d 列 ＝ %d 张（该版面最多 %d 行 × %d 列）"
                            % (r, c, r * c, mr, mc))
        self._push_status()

    def _mark_dirty(self):
        """参数改了：已出的成品作废，需重新处理（与 v8 行为一致）。"""
        if any(it.get("out") is not None for it in self.items):
            for it in self.items:
                it["out"] = None
                it["sheet"] = None
            self._sheet_pages = []
            self._render()
            self._sync_footer()
            self.info_update("参数已更改 · 请重新点击「开始处理」")

    def info_update(self, text: str):
        """临时提示：只覆盖左侧那半句，另外两栏仍由 _status_text 维护。"""
        try:
            st = self._status_text()
            st["left"] = "证件照人物换底 · %s" % text
            self.status.set_text(**st)
        except Exception:
            pass

    def reset_values(self):
        self.clear()
        self.size_combo.setCurrentIndex(1)
        # 底色回「纯白」= bgs[0]；原来写的 1 是国标蓝，重置后还留着蓝底。
        self.bg_combo.setCurrentIndex(0)
        self.hex_field.setText(hex_of(self.bgs[0][1]))
        self.chk_sheet.setChecked(False)
        self.sheet_mode.setCurrentIndex(0)
        self.sheet_size.setCurrentIndex(0)
        self.chk_marks.setChecked(True)
        self.chk_tone.setChecked(False)
        self.tone_mode.setCurrentIndex(0)
        self.chk_band.setChecked(False)
        self._sync_custom_enabled()
        self._update_sheet_info()
        self._clear_analysis()          # 分析结果一并清掉
        self._sync_empty_preview()      # 底色回白后重画空白底板
        self._render()

    def on_show(self):
        # 进入本页：没成品时先把预览窗的底色纸张画出来（首次进入也生效）
        self._sync_empty_preview()
        self._render()
        self._push_status()

    # ------------------------------------------------------------ 底部信息栏
    def _status_text(self):
        """本页要显示在窗口底部信息栏里的信息（切到本页时自动刷新）。"""
        if not self.items:
            return {"left": "证件照人物换底 · 就绪",
                    "mid": "抠像 + 换底 + 规格裁剪 · 可一次导入多张",
                    "right": "0 张"}
        it = self.items[max(0, min(self.idx, len(self.items) - 1))]
        done = sum(1 for x in self.items if x["out"] is not None)
        i_size = self.size_combo.currentIndex()
        if i_size == 0:
            size_name = ORIGINAL
        elif 1 <= i_size <= len(self.sizes):
            size_name = self.sizes[i_size - 1][0]
        else:
            size_name = "自定义 %.0f×%.0fmm" % self.custom_mm
        parts = ["原图 %d×%d px" % it["src"].size]
        if it["out"] is not None:
            parts.append("成品 %d×%d px" % it["out"].size)
        parts.append(size_name)
        parts.append(self._bg_name())
        parts.append("%s%s" % (getattr(self.state, "color_mode", "RGB"),
                               (" %sdpi" % self._dpi()) if self._dpi() else " 原图dpi"))
        # 灰字说明（原来是卡片里的 Hint），现已整合到这里
        notes = []
        if self.chk_tone.isChecked() and self._tone_note:
            notes.append(self._tone_note)
        notes.append(self._sheet_note)
        mid = " · ".join(parts)
        if notes:
            mid += "  |  " + " · ".join(notes)
        return {"left": "证件照人物换底 · %s（第 %d/%d 张）"
                         % (it["name"], self.idx + 1, len(self.items)),
                "mid": mid,
                "right": "已出成品 %d / %d 张" % (done, len(self.items))}

    def _push_status(self):
        try:
            self.status.set_text(**self._status_text())
        except Exception:
            pass

    # ------------------------------------------------------------ 导入
    def _on_drop(self, paths):
        imgs = [p for p in paths if p.lower().rsplit(".", 1)[-1] in IMG_EXTS]
        if imgs:
            self.load(imgs)

    def pick(self):
        ps, _ = QFileDialog.getOpenFileNames(
            self, "选择证件照（可多选）", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;所有文件 (*.*)")
        if ps:
            self.load(ps)

    def load(self, paths):
        added = 0
        for p in paths:
            try:
                img = Image.open(p)
                img.load()
                img = img.convert("RGB")
            except Exception:
                continue
            self.items.append({"src": img, "out": None, "sheet": None,
                               "fg": None, "alpha": None, "bg_used": None,
                               "tone": None, "dx": 0.0, "dy": 0.0, "zoom": 1.0,
                               "name": os.path.basename(p)})
            added += 1
        if not added:
            QMessageBox.warning(self, "无法读取", "没有可用的图片。")
            return
        self.idx = len(self.items) - added
        self._render()
        self._sync_footer()
        self.info_update("已导入 %d 张 · 待处理" % len(self.items))

    def clear(self):
        self.items = []
        self.idx = 0
        self._sheet_pages = []
        self.grid.set_items([])
        self.canvas.set_image(None)
        self.canvas.set_caption("")
        self.nav_label.setText("第 0 / 0 张")
        # 清空的同时要把"残留状态"一起收掉，否则会出现：
        #   图片没了，但肤色分析列表还挂着上一批数据、预览窗仍是旧底色板。
        self._clear_analysis()
        self._tone_note = ""
        if hasattr(self, "tone_hint"):
            self.tone_hint.setText("勾选「启用」后按基准统一整批肤色。")
        self._sync_empty_preview()      # 无成品时按当前底色重画空白底板
        self._render()
        self._sync_footer()

    def remove_one(self, i: int):
        if not (0 <= i < len(self.items)):
            return
        name = self.items[i]["name"]
        del self.items[i]
        if self.idx >= len(self.items):
            self.idx = max(0, len(self.items) - 1)
        self._sheet_pages = []
        self._render()
        self._sync_footer()
        self.info_update("已删除 %s（剩 %d 张）" % (name, len(self.items)))

    def _on_grid_pick(self, i: int):
        """点击左栏缩略图 → 右侧预览切到那一张。"""
        if 0 <= i < len(self.items):
            self.idx = i
            self._render()

    # ------------------------------------------------------------ 处理
    def process_one(self):
        """只抠当前选中的那一张，不动其他张。"""
        if not self.items:
            QMessageBox.information(self, "提示", "请先导入照片。")
            return
        i = max(0, min(self.idx, len(self.items) - 1))
        self.process(only_index=i)

    def process(self, auto: bool = False, only_index: int = None):
        """auto=True：参数改动后自动重算（不弹窗、不打断操作）。

        only_index=N：只处理第 N 张（「单张抠图」用），其余保持原样。
        """
        if not self.items:
            if auto:
                return
            QMessageBox.information(self, "提示", "请先导入照片。")
            return
        eng = engine()
        size_mm = self._size_mm()
        bg = self._bg_rgb()
        dpi = self._dpi_or()
        if only_index is not None:
            if not (0 <= only_index < len(self.items)):
                return
            targets = [only_index]
        else:
            targets = list(range(len(self.items)))
        n = len(targets)
        if not auto:
            self.status.start_progress(n, 0)
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        ok, failed = 0, []
        try:
            for slot, i in enumerate(targets):
                it = self.items[i]
                self.info_update("正在处理 %d / %d …" % (slot + 1, n))
                self.status.set_progress(slot, n)
                QApplication.processEvents()
                try:
                    if size_mm is None:   # 原图尺寸：构图比例跟随原图
                        res = eng._idp_photo_replica(
                            it["src"], "hivision", (25, 35), bg, dpi=dpi,
                            target_px=it["src"].size)
                    else:
                        res = eng._idp_photo_replica(
                            it["src"], "hivision", size_mm, bg, dpi=dpi)
                    if res:
                        it["out"] = res[0]
                        it["alpha"] = res[1] if len(res) > 1 else None  # 人像蒙版，供位移/缩放
                        it["fg"] = res[2] if len(res) > 2 else None     # 换底前的前景，供换底即时重合成
                        it["bg_used"] = bg
                        it["dx"] = 0.0      # 人像位移（mm）
                        it["dy"] = 0.0
                        it["zoom"] = 1.0    # 人像缩放倍数
                    else:
                        it["out"] = None
                        it["fg"] = None
                except Exception:
                    it["out"] = None
                if it["out"] is not None:
                    ok += 1
                else:
                    failed.append(it["name"])
                self.status.set_progress(slot + 1, n)
                QApplication.processEvents()
        finally:
            if not auto:
                QApplication.restoreOverrideCursor()
        # 批量排版：成品出好后按版面拼版（与 v8 的 _idp_sheet_build 同一实现）
        self._sheet_pages = []
        if ok and self.chk_sheet.isChecked():
            self._build_sheets()
        if only_index is not None:
            self.idx = only_index
        self.idx = min(self.idx, max(0, len(self.items) - 1))
        # 出完成品：如果开着肤色校准，按新成品重新对齐一遍
        if self.chk_tone.isChecked():
            self._on_tone()
        # 成品已换底：缩略图墙必须强制重建，否则还是导入时的原图
        self._fill_grid(force=True)
        self._render()
        self._sync_footer()
        if ok:
            if auto:
                self.info_update("已按新规格重出成品 %d 张" % ok)
            else:
                self.info_update("处理完成 %d / %d 张" % (ok, n))
                self.status.finish_progress()
        if failed and not auto:
            QMessageBox.warning(
                self, "部分失败",
                "以下照片未能生成成品：\n" + "\n".join(failed[:8]) +
                ("\n…" if len(failed) > 8 else "") +
                "\n\n常见原因：模型文件缺失，或画面中未检测到人脸。")

    def _build_sheets(self):
        """按版面拼版：单人重复 → 每张照片各拼一版；所有人拼版 → 混合铺满。"""
        eng = engine()
        mm = self._sheet_mm()
        pm = self._size_mm()
        if pm is None:
            # 原图尺寸模式下相片比例取自第一张成品
            first = next((it["out"] for it in self.items if it["out"] is not None), None)
            if first is None:
                return
            dpi = self._dpi_or()
            pm = (first.size[0] / dpi * 25.4, first.size[1] / dpi * 25.4)
        try:
            gap = max(0.0, min(20.0, self.gap_field.value(0.2)))
        except Exception:
            gap = 0.2
        mr, mc = eng._idp_fit_count(mm, pm, gap)
        rq = int(self.rows_field.value(0) or 0)
        cq = int(self.cols_field.value(0) or 0)
        r = int(max(1, min(rq or mr, mr)))
        c = int(max(1, min(cq or mc, mc)))
        # 把实际生效的行列回填到框里：
        # 原来只"超上限时夹回"，框里是 0 就一直显示 0，用户以为没联动。
        # 现在启用排版后立即显示真实行列数，改版面也会同步刷新。
        if rq != r:
            self.rows_field.setText(str(r))
        if cq != c:
            self.cols_field.setText(str(c))
        marks = self.chk_marks.isChecked()
        dpi = self._dpi_or()
        outs = [it["out"] for it in self.items if it["out"] is not None]
        if not outs:
            return
        if self.sheet_mode.currentIndex() == 0:      # 单人重复
            for it in self.items:
                if it["out"] is None:
                    continue
                sheet, _r, _c, _cap = eng._idp_sheet_build(
                    [it["out"]], mm, pm, dpi, gap, r, c, marks, cycle=True)
                it["sheet"] = sheet
                self._sheet_pages.append(sheet)
        else:                                        # 所有人拼版
            sheet, _r, _c, _cap = eng._idp_sheet_build(
                outs, mm, pm, dpi, gap, r, c, marks, cycle=False)
            self._sheet_pages = [sheet]
        self._update_sheet_info()

    # ------------------------------------------------------------ 显示
    # ------------------------------------------------------------ 人像调整
    def _sync_adj_label(self, it):
        txt = ("位移 X %+.2f  Y %+.2f mm · 缩放 %.0f%%"
               % (it.get("dx", 0.0), it.get("dy", 0.0),
                  it.get("zoom", 1.0) * 100))
        try:
            self.adj_label.setText(txt)
            self.canvas.set_hint_text(txt)
        except Exception:
            pass

    def _current(self):
        if 0 <= self.idx < len(self.items):
            return self.items[self.idx]
        return None

    def _adj_ready(self):
        it = self._current()
        if it is None or it.get("out") is None:
            return None
        if it.get("alpha") is None and it.get("fg") is None:
            return None
        return it

    def _px_per_mm(self, it) -> float:
        """当前成品里 1mm 对应多少像素（按规格与 DPI 反推，用于拖动换算）。"""
        mm = self._size_mm()
        if not mm:
            return self._dpi_or() / 25.4
        w_px = it["out"].size[0]
        return w_px / float(mm[0]) if mm[0] else (self._dpi_or() / 25.4)

    def _on_person_drag(self, dx_px: float, dy_px: float, phase: str):
        it = self._adj_ready()
        if it is None:
            return
        if phase == "move":
            if self._drag_base is None:
                self._drag_base = (it.get("dx", 0.0), it.get("dy", 0.0))
            k = self._px_per_mm(it)
            it["dx"] = self._drag_base[0] + dx_px / k
            it["dy"] = self._drag_base[1] + dy_px / k
            self._apply_adjust(it, preview_only=True)
            self._sync_adj_label(it)
            return
        # 松手：接近中心自动吸附归零（阈值 0.5mm，按到画布中心的距离判断）
        import math as _m
        if _m.hypot(it.get("dx", 0.0), it.get("dy", 0.0)) < 0.5:
            it["dx"] = 0.0
            it["dy"] = 0.0
        self._drag_base = None
        self._apply_adjust(it)
        self._push_status()

    def _on_person_zoom(self, d: int, fine: bool):
        it = self._adj_ready()
        if it is None:
            return
        step = 0.01 if fine else 0.05          # 5%/格，Ctrl 1% 细调
        z = it.get("zoom", 1.0) * (1.0 + step * (1 if d > 0 else -1))
        it["zoom"] = max(0.3, min(3.0, z))
        self._apply_adjust(it)
        self._sync_adj_label(it)
        self._push_status()

    def _apply_adjust(self, it, preview_only: bool = False):
        """把位移/缩放应用到人像（画布与底色固定，只动人像）。

        拖动/滚轮高频触发，这里只重合成 + 刷新预览这一张图，
        不走 _render()（它会重建整面缩略图墙，那才是卡顿的根源）。
        """
        base = it.get("out_base")
        if base is None:
            it["out_base"] = it["out"]
            base = it["out"]
        try:
            eng = engine()
            res = eng._idp_apply_adj(
                base, it.get("alpha"), self._bg_rgb(),
                it.get("dx", 0.0), it.get("dy", 0.0),
                it.get("zoom", 1.0), self._dpi_or())
            if res is not None:
                it["out"] = res
        except Exception:
            pass
        # 只更新预览窗这一张 + 对应的那一个缩略图格子，
        # 不重建整墙（重建会卡，拖动时每帧都跑不起）
        self.canvas.set_image(self._fit_pix(it.get("out")))
        self.canvas.update()
        self._refresh_thumb(it)

    def _reset_adjust(self):
        it = self._current()
        if it is None:
            return
        it["dx"], it["dy"], it["zoom"] = 0.0, 0.0, 1.0
        if it.get("out_base") is not None:
            it["out"] = it["out_base"]
        self._render()
        self._sync_adj_label(it)
        self._push_status()

    def _sync_empty_preview(self):
        """还没成品时，预览窗直接显示当前底色与规格的纸张（先看到效果）。"""
        try:
            rgb = self._bg_rgb()
            mm = self._size_mm()
            ratio = (mm[0], mm[1]) if mm else (25, 35)
            self.canvas.set_white_fill(
                rgb, "白底稿 · %s · %s" % (self._bg_name(),
                                         self._size_name_short()))
            self.canvas.set_white_empty(ratio)
        except Exception:
            pass

    def _size_name_short(self) -> str:
        i = self.size_combo.currentIndex()
        if i == 0:
            return "原图尺寸"
        if 1 <= i <= len(self.sizes):
            return self.sizes[i - 1][0]
        return "%.0f×%.0fmm" % self.custom_mm

    def _render(self):
        if not self.items:
            self._fill_grid()
            self.canvas.set_image(None)
            self._sync_empty_preview()
            self.canvas.set_caption("")
            self.nav_label.setText("第 0 / 0 张")
            return
        self.idx = max(0, min(self.idx, len(self.items) - 1))
        it = self.items[self.idx]
        out = self._fit_pix(self._shown(it))
        self.canvas.set_image(out)
        if out is None:
            self._sync_empty_preview()      # 没成品：直接显示当前底色/规格
            self.canvas.set_caption("成品预览 · %s（待处理）" % it["name"])
        elif it.get("sheet") is not None:
            self.canvas.set_caption("排版 · %s · 第 %d / %d 张"
                                    % (it["name"], self.idx + 1, len(self.items)))
        else:
            self.canvas.set_caption("成品 · %s · 第 %d / %d 张"
                                    % (it["name"], self.idx + 1, len(self.items)))
        self.nav_label.setText("第 %d / %d 张" % (self.idx + 1, len(self.items)))
        self._sync_adj_label(it)
        self._fill_grid()
        self._push_status()

    @staticmethod
    def _shown(it):
        """右侧预览该显示哪张：拼版优先 → 肤色校准结果 → 单张成品。"""
        if it.get("sheet") is not None:
            return it["sheet"]
        return it.get("tone") or it.get("out")

    # ------------------------------------------------------------ 肤色校准
    def _on_tone(self, *_a):
        """开关/基准/分区变化：重算整批肤色并刷新预览。"""
        if not self.items:
            self._tone_note = "还没导入照片。"
            self.tone_hint.setText("还没导入照片，先点「导入图片」。")
            self._push_status()
            return
        on = self.chk_tone.isChecked()
        for it in self.items:
            it["tone"] = None
        if not on:
            self._tone_note = "肤色校准已关闭，成品保持原色。"
            self.tone_hint.setText("未启用 · 成品保持原色。")
            self._push_status()
            self._render()
            return
        eng = engine()
        band = self.chk_band.isChecked()
        auto = self.tone_mode.currentIndex() == 0
        # 收集每张的肤色统计（只统计有成品的）
        stats = []
        for it in self.items:
            if it.get("out") is None:
                stats.append(None)
                continue
            try:
                stats.append(eng._idp_skin_stats(it["out"]))
            except Exception:
                stats.append(None)
        valid = [i for i, s in enumerate(stats) if s is not None]
        if not valid:
            self._tone_note = "肤色校准：还没有成品，先点「开始处理」。"
            self.tone_hint.setText("已启用，但还没有成品 —— 点右下「开始处理」后自动校准。")
            self._push_status()
            self._render()
            return
        if auto:
            # 全批中位：取皮肤均值的中位数作为目标
            import numpy as _np
            means = _np.array([stats[i][0] for i in valid])
            ref_i = valid[int(_np.argmin(
                [float(_np.abs(m - _np.median(means, axis=0)).sum()) for m in means]))]
        else:
            ref_i = self.idx if self.idx in valid else valid[0]
        ref = self.items[ref_i]
        done, dev_max = 0, 0.0
        for i in valid:
            if i == ref_i:
                continue
            it = self.items[i]
            try:
                if band:
                    it["tone"] = eng._idp_tone_apply_bands(
                        it["out"], None, ref["out"], None)
                else:
                    tgt = stats[ref_i]
                    it["tone"] = eng._idp_tone_apply(it["out"], None, tgt[0], tgt[1])
                done += 1
                try:
                    a, b = stats[i][0], stats[ref_i][0]
                    dev_max = max(dev_max, float(abs(sum(a) - sum(b))))
                except Exception:
                    pass
            except Exception:
                it["tone"] = None
        self._tone_note = (
            "肤色校准：已对齐 %d 张到「%s」· 肤色偏差 %.1f"
            % (done, os.path.basename(ref["name"]), max(0.0, dev_max))
            if done else "肤色校准：本批肤色已一致，无需调整。")
        self.tone_hint.setText(
            ("已启用 · 对齐 %d 张到「%s」· 偏差 %.1f"
             % (done, os.path.basename(ref["name"])[:12], max(0.0, dev_max)))
            if done else "已启用 · 本批肤色已一致，无需调整。")
        # 校准结果要同步到缩略图：否则缩略图还是未校准的样子，看起来像"没反应"
        self._fill_grid(force=True)
        self._render()
        self._push_status()

    def _clear_analysis(self):
        """清空「肤色分析」卡片：列表 + 结论文字都回到初始态。"""
        try:
            if hasattr(self, "ana_list") and self.ana_list is not None:
                self.ana_list.clear()
            if hasattr(self, "ana_head") and self.ana_head is not None:
                self.ana_head.setText("点「肤色校准」里的「分析」，逐张列出 Y/Cb/Cr 与偏差。")
        except Exception:
            pass

    def analyze_skin(self):
        """批量肤色分析（照 v8 移植，改为卡片列表）：逐张给出 Y/Cb/Cr 与相对中位偏差。"""
        import numpy as _np
        self.ana_list.clear()
        if not self.items:
            self.ana_head.setText("还没有导入照片。")
            return
        eng = engine()
        rows = []
        for it in self.items:
            img = it.get("out") or it.get("src")
            try:
                st = eng._idp_skin_stats(img) if img is not None else None
            except Exception:
                st = None
            rows.append((it["name"], st))
        good = [r for _n, r in rows if r is not None]
        if not good:
            self.ana_head.setText("未检出肤色区域，换一张正面清晰的照片试试。")
            return
        med = _np.median(_np.array([g[0] for g in good]), axis=0)
        for i, (name, st) in enumerate(rows):
            short = (name[:16] + "…") if len(name) > 17 else name
            if st is None:
                txt = "%-18s 未检出肤色" % short
            else:
                m = st[0]
                dev = float(_np.abs(_np.array(m) - med).sum())
                flag = "●" if dev >= 12 else "○"
                txt = "%s %-18s Y%5.1f Cb%5.1f Cr%5.1f  偏差%5.1f" % (
                    flag, short, m[0], m[1], m[2], dev)
            item = QListWidgetItem(txt)
            item.setToolTip("%s\nY %.1f  Cb %.1f  Cr %.1f"
                            % (name, st[0][0], st[0][1], st[0][2]) if st else name)
            self.ana_list.addItem(item)
        avg = float(_np.mean([float(_np.abs(_np.array(r[0]) - med).sum())
                              for _n, r in rows if r is not None]))
        self.ana_head.setText(
            "基准 Y%.1f Cb%.1f Cr%.1f · 平均偏差 %.1f · %s"
            % (med[0], med[1], med[2], avg,
               "整批一致，可直接出片" if avg < 12 else "建议启用肤色校准"))
        self._tone_note = ("肤色分析：平均偏差 %.1f · %s"
                           % (avg, "整批一致" if avg < 12 else "建议启用校准"))
        self._push_status()

    def refresh_thumbs(self):
        """手动刷新缩略图墙：重建全部格子，显示当前成品/底色。

        用途：拖动缩略图墙前如果发现某格还是旧图，点一下这里即可全部同步。
        """
        self._fill_grid(force=True)
        self._render()
        self.info_update("缩略图已刷新")

    def _refresh_thumb(self, it):
        """只重画 it 对应那一格缩略图，不重建整墙。

        拖动/缩放人物、换底色都走这里——既保证缩略图跟手，又不会因为
        重建整墙（1251 个依赖 + 全量缩略图转换）把界面拖卡。
        """
        try:
            i = self.items.index(it)
        except ValueError:
            return
        if not (0 <= i < len(self.grid._cells)):
            return
        cell = self.grid._cells[i]
        box = getattr(self.grid, "_cur_box", 120)
        cell._pix = self._thumb_of(it.get("tone") or it.get("out") or it["src"],
                                   (box, box))
        cell.update()

    def _fill_grid(self, force: bool = False):
        """刷新缩略图墙。张数没变且非强制时，只改选中态，不重建缩略图。"""
        n = len(self.items)
        if not force and getattr(self, "_grid_n", -1) == n and self.grid._cells:
            self.grid.set_selected(self.idx)
            return
        self._grid_n = n
        # 缩略图优先显示成品（已换底的人像），没成品时回退原图——
        # 与 v8 一致：处理完一眼就能看出每张换成了什么底色。
        entries = [(self._thumb_of(it.get("tone") or it.get("out") or it["src"],
                                   (120, 120)), it["name"], "")
                   for it in self.items]
        self.grid.set_items(entries)
        self.grid.set_selected(self.idx)

    @staticmethod
    def _thumb_of(img, size=(120, 120)):
        if hasattr(img, "convert"):
            img = img.convert("RGB")
        w, h = img.size
        k = min(size[0] / w, size[1] / h)
        show = img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)
        return pil_to_pix(show.convert("RGB"))

    @staticmethod
    def _fit_pix(img):
        """缩到 1200px 以内再显示：预览清晰又不吃内存。"""
        if img is None:
            return None
        w, h = img.size
        k = min(1.0, 1200.0 / max(w, h))
        show = img
        if k < 1.0:
            show = img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)
        return pil_to_pix(show.convert("RGB"))

    def _goto(self, i):
        if not self.items:
            return
        i = max(0, min(i, len(self.items) - 1))
        if i != self.idx:
            self.idx = i
            self._render()

    def _sync_footer(self):
        done = sum(1 for it in self.items if it["out"] is not None)
        if not self.items:
            self._btn_hint = "请先导入照片"
            self.set_action_ready(False, "")
        elif done:
            self.set_action_ready(True, "已出成品 %d / %d 张" % (done, len(self.items)))
        else:
            self.set_action_ready(True, "待处理 %d 张 · 点击「开始处理」" % len(self.items))
        self._push_status()

    # ------------------------------------------------------------ 导出
    def export(self):
        fmt = FMT_ITEMS[self._fmt_index()]
        # 导出用成品；开了肤色校准的用校准后的那张
        pairs = [(it["name"], it.get("tone") or it["out"]) for it in self.items
                 if it["out"] is not None]
        if not pairs:
            QMessageBox.information(self, "提示",
                                    "还没有成品可导出，请先点击「开始处理」。")
            return
        d = self.state.export_dir
        if not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return
        dpi = self._dpi_or()
        mm = self._size_mm()
        saved = 0
        for name, img in pairs:
            if img is None:
                continue
            # 顶栏 DPI 变了就按规格毫米重算像素（与 v8 一致：mm 不变，像素随 DPI 走）
            img = self._resize_for_dpi(img, mm, dpi)
            base = os.path.splitext(name)[0] + "_证件照"
            saved += self._save_one(img, d, base, fmt, dpi)
        # 启用批量排版时，额外导出拼版页（加 _排版 后缀，不覆盖单张）
        for i, sheet in enumerate(self._sheet_pages):
            if sheet is None:
                continue
            base = "排版_%02d" % (i + 1)
            saved += self._save_one(sheet, d, base, fmt, dpi)
        cm = getattr(self.state, "color_mode", "RGB")
        self.status.set_text(left="已导出 %d 个文件到 %s" % (saved, d),
                             mid="%s · %s · %sdpi" % (
                                 "TIFF" if cm == "CMYK" else fmt, cm,
                                 self._dpi() or "原图"))
        QMessageBox.information(
            self, "完成",
            "已导出 %d 个文件（%s，%s，%sdpi）：\n%s"
            % (saved, "TIFF" if cm == "CMYK" else fmt, cm,
               self._dpi() or "原图", d))

    @staticmethod
    def _resize_for_dpi(img, mm, dpi: int):
        """按「规格 mm × 目标 DPI」重算像素。

        mm 为 None（原图尺寸档）时保持原像素，只改 DPI 标注。
        这样顶栏 150/300/600 切一下，导出的实际像素真的跟着变。
        """
        if not mm or dpi <= 0:
            return img
        tw = max(1, int(round(mm[0] / 25.4 * dpi)))
        th = max(1, int(round(mm[1] / 25.4 * dpi)))
        if (tw, th) == img.size:
            return img
        return img.resize((tw, th), Image.LANCZOS)

    def _fmt_index(self) -> int:
        """导出格式统一取顶栏下拉（本页支持 PDF + 各种图片）。"""
        t = getattr(self.state, "export_fmt", "JPG")
        return FMT_ITEMS.index(t) if t in FMT_ITEMS else FMT_DEFAULT

    def _save_one(self, img, directory, base, fmt, dpi) -> int:
        """按顶栏「颜色」写盘：RGB 原样；CMYK 转 CMYK（PNG/BMP 存不了，自动转 TIFF）。"""
        fmt = (fmt or "JPG").upper()
        cmyk = getattr(self.state, "color_mode", "RGB") == "CMYK"
        if cmyk:
            if img.mode in ("RGBA", "LA"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, (0, 0), img)
                img = bg
            img = img.convert("CMYK")
            if fmt in ("PNG", "BMP", "WEBP", "JPG", "JPEG", "PDF"):
                fmt = "TIFF"        # 这些格式不支持 CMYK，统一转 TIFF
        if fmt == "PDF":
            out = self._unique(directory, base + ".pdf")
            try:
                img.convert("RGB").save(out, "PDF", resolution=dpi)
                return 1
            except Exception:
                return 0
        ext = {"JPEG": "jpg"}.get(fmt, fmt.lower())
        out = self._unique(directory, "%s.%s" % (base, ext))
        try:
            img.save(out, dpi=(dpi, dpi))
            return 1
        except Exception:
            return 0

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
