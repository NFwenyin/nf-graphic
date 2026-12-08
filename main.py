# -*- coding: utf-8 -*-
"""NF Graphic · 外壳（图标导航轨 + 命令条 + 工作区 + 状态条）"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from nfcore import (
    DEFAULT_THEME_ID, THEMES, T, ComboField, ElideLabel, FlatButton, IconButton,
    MiniProgress, TextField, ThemeSwatch, apply_theme, c, draw_icon, engine, f,
    fit_label_columns, load_theme_id, reset_ui_config, save_theme_id, style_box,
    theme, theme_bus, theme_index, theme_index_of,
)

MODULES = [
    ("stamp", "盖章", "stamp", "签章与骑缝章"),
    ("saddle", "骑马钉排版", "saddle", "A4→A3 拼版"),
    ("split", "PDF 拆分", "split", "按页数分组导出"),
    ("red", "红章抠图", "seal", "提取红色印章"),
    ("blue", "蓝章抠图", "seal", "提取蓝色印章"),
    ("qr", "二维码抠图", "qr", "提取码图"),
    ("id", "身份证批量抠图", "idcard", "批量识别卡边 + A4 排版"),
    ("idphoto", "证件照人物换底", "portrait", "抠像换底 + 批量排版拼版"),
]

# 首页（默认标签）与首页大标题：首页显示软件名，其余标签显示标签名
HOME_KEY = MODULES[0][0]          # "stamp" 盖章
HOME_BRAND = "南峰图文工具"
APP_BRAND = "南峰图文工具"

# 顶栏「导出格式」下拉：各页只列出自己真正支持的格式。
# 切到某页时，顶栏下拉按这里重建，不支持的格式根本不出现。
_EXPORT_FORMATS = {
    # 纯 PDF 流程：输入输出都是 PDF，没有图片格式可选
    "stamp": ["PDF"],
    "saddle": ["PDF"],
    "split": ["PDF"],
    # 抠图是逐张出图，只有 PNG 能保留透明通道
    "red": ["PNG"],
    "blue": ["PNG"],
    "qr": ["PNG"],
    # 身份证：既能出单张图片，也能出整本 A4 排版 PDF（默认 PDF）
    "id": ["PDF", "JPG", "JPEG", "PNG", "BMP", "WEBP", "TIFF"],
    # 证件照：单张图片或整批 PDF（默认 JPG）
    "idphoto": ["JPG", "PDF", "JPEG", "PNG", "BMP", "WEBP", "TIFF"],
}


def export_formats(key: str):
    """某页支持的导出格式列表（首位为默认）。"""
    return list(_EXPORT_FORMATS.get(key, ["PDF"]))


DEFAULT_EXPORT_DIR = os.path.join(os.path.expanduser("~"), "Desktop")

# 全局 DPI 七档，与 v8 一致：「原图」跟随每张图片自身 DPI（缺省 300），
# 其余档位统一按像素换算；证件照、抠图导出尺寸都读这一处。
DPI_PRESETS = ["原图", "72", "150", "200", "300", "600", "1200"]
DEFAULT_DPI = "300"


class AppState(QObject):
    """跨页共享的全局设置。"""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.export_dir = DEFAULT_EXPORT_DIR
        self.dpi = DEFAULT_DPI
        self.color_mode = "RGB"
        self.export_fmt = "PDF"        # 顶栏「导出格式」：各页只在自己支持的格式里取值


# ------------------------------------------------------------------ 导航轨
class RailItem(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, label: str, icon: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._label = label
        self._icon = icon
        self._active = False
        self._hover = False
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(label)

    def set_active(self, on: bool):
        if self._active != on:
            self._active = on
            self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.key)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0, 0, self.width(), self.height())
        if self._active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c(T.INK))
            p.drawRoundedRect(r, T.R_RAIL, T.R_RAIL)
            fg = T.INK_FG
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c(T.SURFACE_3))
            p.drawRoundedRect(r, T.R_RAIL, T.R_RAIL)
            fg = T.TEXT_2
        else:
            fg = T.TEXT_SUB
        draw_icon(p, self._icon, QRectF((self.width() - 19) / 2, (self.height() - 19) / 2,
                                        19, 19), c(fg), 1.6 if self._active else 1.5)
        p.end()


class Rail(QWidget):
    switched = Signal(str)
    tool_clicked = Signal(str)   # "guide" / "reset"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(T.RAIL_W)
        style_box(self, "background:%s;border-right:1px solid %s;" % (T.RAIL, T.RAIL_BORDER))
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 12, 8, 12)
        v.setSpacing(6)

        # NF 标记
        mark = QLabel("NF")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFont(f(13, 700))
        mark.setFixedSize(40, 32)
        mark.setStyleSheet(
            "background:%s;color:%s;border-radius:9px;letter-spacing:0.5px;" % (T.INK, T.INK_FG)
        )
        v.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        self.mark = mark
        v.addSpacing(8)

        self.items = {}
        for key, label, icon, _sub in MODULES:
            it = RailItem(key, label, icon)
            it.clicked.connect(self._on_click)
            v.addWidget(it, 0, Qt.AlignmentFlag.AlignHCenter)
            self.items[key] = it

        v.addStretch(1)

        # 工具区：功能介绍 / 重置软件（v8 的侧栏底部两项，迁到主题按钮上方）
        self.tool_btns = {}
        for key, icon, tip in (("guide", "help", "功能介绍"),
                               ("update", "update", "检查更新"),
                               ("reset", "reset", "重置软件")):
            b = IconButton(icon, 40, tip, shape="rail")
            b.clicked.connect(lambda _=False, k=key: self.tool_clicked.emit(k))
            v.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.tool_btns[key] = b

        # 主题切换：方形圆角，底色即当前主题色
        self.theme_btn = ThemeSwatch(40)
        self.theme_btn.clicked.connect(self._cycle_theme)
        v.addWidget(self.theme_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        theme_bus.changed.connect(self._on_theme)
        self._paint_mark()

        self._current = "stamp"
        self.items["stamp"].set_active(True)

    def _paint_mark(self):
        self.mark.setStyleSheet(
            "background:%s;color:%s;border-radius:9px;letter-spacing:0.5px;"
            % (T.INK, T.INK_FG))

    def _on_theme(self, _idx: int):
        self._paint_mark()

    def _cycle_theme(self):
        apply_theme(theme_index() + 1)
        save_theme_id(theme()["id"])

    def _on_click(self, key: str):
        if key == self._current:
            return
        self.select(key)
        self.switched.emit(key)

    def select(self, key: str):
        self._current = key
        for k, it in self.items.items():
            it.set_active(k == key)

    def current(self) -> str:
        return self._current


# ------------------------------------------------------------------ 命令条
class CommandBar(QWidget):
    export_clicked = Signal()

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self._page_fmt = {}        # 每页各自记住上次选的导出格式
        self._page_key = None
        self.setFixedHeight(T.BAR_H)
        style_box(self, "background:%s;border-bottom:1px solid %s;" % (T.SURFACE, T.BORDER))
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 16, 0)
        h.setSpacing(12)

        # 大标题：首页显示软件名，切到其它标签时变成该标签名（由 set_brand 切换）
        self.brand = QLabel(APP_BRAND)
        self.brand.setFont(f(24, 700))
        self.brand.setStyleSheet("color:%s;" % T.TEXT)
        h.addWidget(self.brand)

        # 页名小字已按需求取消：大标题右边不放任何小字。
        # 对象仍保留并隐藏，切换页面时写入不报错，将来要用直接 show() 即可。
        self.page_name = QLabel("")
        self.page_name.setFont(f(12))
        self.page_name.setStyleSheet("color:%s;" % T.TEXT_HINT)
        self.page_name.hide()
        h.addStretch(1)

        h.addWidget(self._tag("DPI"))
        self.dpi = ComboField(DPI_PRESETS, DPI_PRESETS.index(DEFAULT_DPI))
        self.dpi.setFixedWidth(90)
        self.dpi.currentTextChanged.connect(self._on_dpi)
        h.addWidget(self.dpi)

        h.addWidget(self._tag("颜色"))
        self.color = ComboField(["RGB", "CMYK"], 0)
        self.color.setFixedWidth(84)
        self.color.currentTextChanged.connect(self._on_color)
        h.addWidget(self.color)

        # 导出格式：内容随页面变化（只列出该页支持的格式，由 set_page 重建）
        h.addWidget(self._tag("格式"))
        self.fmt = ComboField(export_formats(HOME_KEY), 0)
        self.fmt.setFixedWidth(92)
        self.fmt.currentTextChanged.connect(self._on_fmt)
        h.addWidget(self.fmt)

        h.addWidget(self._tag("导出到"))
        self.out = TextField("导出目录", state.export_dir, readonly=True, align="left")
        self.out.setFixedWidth(238)
        h.addWidget(self.out)
        b = FlatButton("选择", icon="folder")
        b.clicked.connect(self._pick_dir)
        h.addWidget(b)

        ex = FlatButton("导出文件", primary=True, icon="export", height=32)
        ex.clicked.connect(self.export_clicked.emit)
        h.addWidget(ex)

    def _tag(self, text: str) -> QLabel:
        lb = QLabel(text)
        lb.setFont(f(11))
        lb.setStyleSheet("color:%s;" % T.TEXT_HINT)
        return lb

    def _on_dpi(self, t: str):
        self.state.dpi = t
        # 同步到引擎：图片型 PDF 导出按此重采样，矢量 PDF 自动跳过
        try:
            import nf_engine
            nf_engine.EXPORT_DPI["value"] = int(t) if str(t).isdigit() else 0
        except Exception:
            pass
        self.state.changed.emit()
        self._refresh_summary()

    def _on_fmt(self, t: str):
        """顶栏切换导出格式：写回全局状态，各页下次导出生效。"""
        if not t:
            return
        self._fmt = t
        self.state.export_fmt = t
        if self._page_key:
            self._page_fmt[self._page_key] = t      # 记住这页自己的选择
        self.state.changed.emit()
        self._refresh_summary()

    def set_page(self, key: str):
        """切页时重建格式下拉：只保留该页支持的格式，其余不出现。

        每页各自记住上次选过的格式；第一次进这页、或上次选的不是本页支持的格式，
        就回到该页默认值（列表首位：身份证 PDF、证件照 JPG、抠图 PNG）。
        不会把上一页的格式串到这一页来。
        """
        items = export_formats(key)
        self._page_key = key
        last = self._page_fmt.get(key)
        pick = last if last in items else items[0]
        self.fmt.blockSignals(True)
        self.fmt.clear()
        self.fmt.addItems(items)
        self.fmt.setCurrentIndex(items.index(pick))
        self.fmt.blockSignals(False)
        self._fmt = pick
        self.state.export_fmt = pick
        self._page_fmt[key] = pick
        # 只有一种格式的页面（盖章/骑马钉/拆分只出 PDF、抠图只出 PNG）就没有可选项，
        # 置灰但保留显示，让人知道这页就是出这个格式。
        self.fmt.setEnabled(len(items) > 1)
        self._refresh_summary()

    def _on_color(self, t: str):
        self.state.color_mode = t
        try:
            import nf_engine
            nf_engine.EXPORT_CMYK["on"] = (t == "CMYK")
        except Exception:
            pass
        self.state.changed.emit()
        self._refresh_summary()

    def _refresh_summary(self):
        """状态条右下的导出摘要：格式 · 颜色 · DPI。"""
        sb = getattr(self.window(), "status", None)
        if sb is not None and hasattr(sb, "set_export_summary"):
            try:
                sb.set_export_summary(
                    "%s · %s · %sdpi" % (self._cur_fmt(), self.state.color_mode,
                                         self.state.dpi))
            except Exception:
                pass

    def _cur_fmt(self) -> str:
        return getattr(self, "_fmt", "PDF")

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择导出目录", self.state.export_dir)
        if d:
            self.state.export_dir = d
            self.out.setText(d)
            self.state.changed.emit()

    def set_out_dir(self, d: str):
        self.state.export_dir = d
        self.out.setText(d)

    def set_brand(self, t: str):
        """大标题文字：首页「南峰图文工具」，其余标签显示标签名。"""
        if self.brand.text() != t:
            self.brand.setText(t)
            # 文字长度变化大时重新量一下，避免按钮区被挤
            self.brand.adjustSize()

    def set_page_name(self, t: str):
        self.page_name.setText(t)


# ------------------------------------------------------------------ 状态条
class StatusBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(T.STATUS_H)
        style_box(self, "background:%s;border-top:1px solid %s;" % (T.SURFACE_2, T.BORDER))
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 16, 0)
        h.setSpacing(18)
        self.left = QLabel("就绪")
        self.left.setFont(f(11))
        self.left.setStyleSheet("color:%s;" % T.TEXT_SUB)
        h.addWidget(self.left)

        # 状态条进度条：处理类任务进行时出现，完成后保留满格
        self.pb = MiniProgress(340, 6)
        self.pb.hide()
        h.addWidget(self.pb)

        # 页脚提示语在状态条里延续显示（按钮上只放一句最短的提示）
        self.hint = ElideLabel("")
        self.hint.setFont(f(11))
        self.hint.setStyleSheet("color:%s;" % T.TEXT_HINT)
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.hint.setMinimumWidth(1)
        h.addWidget(self.hint, 1)

        h.addStretch(1)
        # 「导出摘要」并入状态栏：格式与预计文件数直接显示在这里，
        # 不再单独占一张折叠卡（原卡折叠时既看不见又白占位置）。
        self.out_fmt = QLabel("PDF · RGB · 300dpi")
        self.out_fmt.setFont(f(11))
        self.out_fmt.setStyleSheet("color:%s;" % T.TEXT_2)
        h.addWidget(self.out_fmt)

        sep = QLabel("·")
        sep.setFont(f(11))
        sep.setStyleSheet("color:%s;" % T.TEXT_FAINT)
        h.addWidget(sep)

        self.out_count = QLabel("0 个 PDF")
        self.out_count.setFont(f(11))
        self.out_count.setStyleSheet("color:%s;" % T.TEXT_SUB)
        h.addWidget(self.out_count)

        self.mid = QLabel("")
        self.mid.setFont(f(11))
        self.mid.setStyleSheet("color:%s;" % T.TEXT_HINT)
        h.addWidget(self.mid)
        self.right = QLabel("v9.0")
        self.right.setFont(f(11))
        self.right.setStyleSheet("color:%s;" % T.TEXT_FAINT)
        h.addWidget(self.right)

    def set_hint(self, text: str):
        self.hint.setText(text or "")

    def set_export_summary(self, fmt: str = None, files: str = None):
        """状态栏右侧的导出摘要：格式与预计文件数。"""
        if fmt is not None:
            self.out_fmt.setText(fmt)
        if files is not None:
            self.out_count.setText(files)

    def set_text(self, left: str = None, mid: str = None, right: str = None):
        if left is not None:
            self.left.setText(left)
        if mid is not None:
            self.mid.setText(mid)
        if right is not None:
            self.right.setText(right)

    # ---- 进度条
    def start_progress(self, maximum: int, value: int = 0):
        self.pb.set_range(maximum)
        self.pb.set_value(value)
        self.pb.show()

    def set_progress(self, value: int, maximum: int = None):
        if maximum is not None:
            self.pb.set_range(maximum)
        self.pb.set_value(value)
        if not self.pb.isVisible():
            self.pb.show()

    def finish_progress(self):
        """处理完成后保留满格，让人看到「走完了」而不是进度条突然消失。"""
        self.pb.set_value(self.pb._m)
        self.pb.show()

    def clear_progress(self):
        self.pb.reset()
        self.pb.hide()


# ------------------------------------------------------------------ 主窗口
# 窗口自适应：实测界面最小需求为 1240×616，故 1280×800 作为可行下限。
# 布局里大量元素是固定像素（导航栏 56、下拉框 84~238 等），等比缩放会让小屏挤压、
# 大屏过度拉伸，所以改为「按屏幕档位给尺寸」：取基准窗口与屏幕可用区的较小值，
# 再夹到 [1280×800, 1600×1000] 区间内。
_DESIGN_W, _DESIGN_H = 3440, 1440        # 基准屏幕（21:9）
_BASE_WIN_W, _BASE_WIN_H = 1600, 1000    # 基准屏下的窗口尺寸
_MIN_WIN_W, _MIN_WIN_H = 1280, 800       # 可行下限（实测界面最小需求 1240×616）


def fit_window_size():
    """按当前屏幕可用区域算出合适的窗口尺寸。

    规则：
      1. 上限是基准窗口 1600×1000，不随大屏无限放大（界面元素是固定像素，
         放大只会多出无意义的空白）；
      2. 若屏幕放不下，按可用区比例收缩到能放下为止；
      3. 下限夹到 1280×800，低于此界面会挤压；屏幕本身更小时才允许再降。
    返回 (宽, 高)。
    """
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return _BASE_WIN_W, _BASE_WIN_H

    avail = screen.availableGeometry()       # 已排除任务栏
    aw, ah = avail.width(), avail.height()
    # 离屏/虚拟屏幕可能报告极小尺寸（如 800×800），此时回落基准尺寸，
    # 免得真机上窗口开得只有巴掌大
    if aw < _MIN_WIN_W or ah < _MIN_WIN_H:
        return _BASE_WIN_W, _BASE_WIN_H

    # 预留 7% 边距，避免窗口紧贴屏幕边缘（实测这个比例观感最好）
    usable_w = int(aw * 0.93)
    usable_h = int(ah * 0.93)

    # 默认取基准窗口；放不下时等比收缩
    w, h = _BASE_WIN_W, _BASE_WIN_H
    if w > usable_w or h > usable_h:
        k = min(usable_w / float(_BASE_WIN_W), usable_h / float(_BASE_WIN_H))
        w, h = int(w * k), int(h * k)

    # 夹到可行区间：下限 1280×800，但屏幕本身更小时以屏幕为准
    w = max(w, min(_MIN_WIN_W, usable_w))
    h = max(h, min(_MIN_WIN_H, usable_h))
    w = min(w, usable_w)
    h = min(h, usable_h)
    return w, h


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        try:
            import updater as _upd
            _ver = _upd.APP_VERSION
        except Exception:
            _ver = "9.0.0"
        self.setWindowTitle("NF Graphic v%s" % _ver)
        win_w, win_h = fit_window_size()
        self.resize(win_w, win_h)
        # 最小尺寸跟随屏幕：小屏不强行要 1280 宽，否则窗口比屏幕还大
        self.setMinimumSize(min(_MIN_WIN_W, win_w), min(_MIN_WIN_H, win_h))
        self.state = AppState()
        self._pages = {}

        central = QWidget()
        style_box(central, "background:%s;" % T.APP_BG)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.rail = Rail()
        root.addWidget(self.rail)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        self.cmd = CommandBar(self.state)
        self.cmd.export_clicked.connect(self._on_export)
        rv.addWidget(self.cmd)
        # 启动即把顶栏 DPI / 颜色同步进引擎，避免「界面显示 300、引擎按原图」不一致
        try:
            import nf_engine
            nf_engine.EXPORT_DPI["value"] = (
                int(self.state.dpi) if str(self.state.dpi).isdigit() else 0)
            nf_engine.EXPORT_CMYK["on"] = (self.state.color_mode == "CMYK")
        except Exception:
            pass

        self.stack = QStackedWidget()
        rv.addWidget(self.stack, 1)

        self.status = StatusBar()
        rv.addWidget(self.status)
        root.addWidget(right, 1)

        self.rail.switched.connect(self.navigate)
        self.rail.tool_clicked.connect(self._on_tool)
        theme_bus.changed.connect(self._on_theme_changed)
        self._create_page("stamp")

    # ---- 导航轨底部工具：功能介绍 / 检查更新 / 重置软件
    def _on_tool(self, key: str):
        if key == "guide":
            from dialogs import GuideDialog
            GuideDialog(self).exec()
        elif key == "update":
            self.check_update(manual=True)
        elif key == "reset":
            self.reset_all()

    def reset_all(self):
        from dialogs import ResetDialog
        if ResetDialog(self).exec() != int(ResetDialog.Accepted):
            return
        # 1) 各页面清空导入与处理结果，并把参数控件拨回出厂值
        for page in self._pages.values():
            for name in ("clear_pdf", "clear", "saddle_clear", "split_clear"):
                fn = getattr(page, name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
            try:
                page.reset_values()
            except Exception:
                pass
        # 2) 全局设置回默认
        self.state.export_dir = DEFAULT_EXPORT_DIR
        self.state.dpi = DEFAULT_DPI
        self.state.color_mode = "RGB"
        self.cmd.set_out_dir(DEFAULT_EXPORT_DIR)
        self.cmd.dpi.setCurrentText(DEFAULT_DPI)
        self.cmd.color.setCurrentText("RGB")
        # 3) 主题回出厂并删记忆文件
        reset_ui_config()
        apply_theme(theme_index_of(DEFAULT_THEME_ID))
        self.status.clear_progress()
        self.status.set_hint("")
        self.status.set_text(left="已重置：所有导入与参数已回出厂默认",
                             mid="主题 · %s" % THEMES[theme_index()]["name"])
        page = self.current_page()
        if page is not None and hasattr(page, "on_show"):
            page.on_show()

    def _on_theme_changed(self, idx: int):
        self.status.set_text(mid="主题 · %s" % THEMES[idx]["name"])

    # 页面惰性创建
    def _create_page(self, key: str):
        if key in self._pages:
            return self._pages[key]
        if key == "stamp":
            from page_stamp import StampPage
            page = StampPage(self.state, self.status)
        elif key in ("saddle", "split"):
            from page_pdf import SaddlePage, SplitPage
            page = SaddlePage(self.state, self.status) if key == "saddle" else SplitPage(self.state, self.status)
        elif key in ("red", "blue", "qr"):
            from page_cut import CutPage
            page = CutPage(self.state, self.status, key)
        elif key == "id":
            from page_id import IdPage
            page = IdPage(self.state, self.status)
        else:
            from page_idphoto import IdPhotoPage
            page = IdPhotoPage(self.state, self.status)
        self._pages[key] = page
        self.stack.addWidget(page)
        return page

    def navigate(self, key: str):
        page = self._create_page(key)
        self.stack.setCurrentWidget(page)
        self.rail.select(key)
        mod = next(m for m in MODULES if m[0] == key)
        self.cmd.set_page_name(mod[1])
        # 首页（盖章）显示软件名，其余标签显示标签名
        self.cmd.set_brand(HOME_BRAND if key == HOME_KEY else mod[1])
        # 导出格式下拉按页面重建：不支持的格式不列出来
        self.cmd.set_page(key)
        self.status.clear_progress()
        self.status.set_hint("")
        page.on_show()
        fit_label_columns(page)
        for attr in ("footer_hint", "out_hint"):
            h = getattr(page, attr, None)
            if h is not None and hasattr(h, "text"):
                self.status.set_hint(h.text())
                break

    # ---------------------------------------------------------- 自动更新
    def auto_check_update(self):
        """启动后静默检查：只在状态条留一句话，不弹窗打扰。"""
        self.check_update(manual=False)

    def check_update(self, manual: bool = True):
        """检查更新。manual=False 为启动静默检查，失败不弹窗。

        网络与下载都放到后台线程，界面不卡。
        """
        from PySide6.QtCore import QThread, Signal as _Sig

        if getattr(self, "_upd_busy", False):
            if manual:
                self.status.set_text(left="正在检查更新，请稍候…")
            return
        self._upd_busy = True
        if manual:
            self.status.set_text(left="正在检查更新…")
            self.status.set_hint("")

        class _Worker(QThread):
            done = _Sig(object)

            def run(_self):
                try:
                    import updater
                    _self.done.emit(updater.check())
                except Exception as exc:      # 任何异常都不能让界面崩
                    _self.done.emit({"kind": "error", "version": "",
                                     "reason": str(exc)})

        w = _Worker(self)
        w.done.connect(lambda info: self._on_update_checked(info, manual))
        w.finished.connect(w.deleteLater)
        self._upd_worker = w
        w.start()

    def _on_update_checked(self, info, manual: bool):
        self._upd_busy = False
        kind = (info or {}).get("kind")
        ver = (info or {}).get("version", "")
        reason = (info or {}).get("reason", "")
        if kind == "error":
            if manual:
                QMessageBox.warning(self, "检查更新", reason or "检查失败，请稍后重试")
            self.status.set_text(left="更新检查失败")
            return
        if kind == "current":
            self.status.set_text(left="已是最新版本 v%s" % (ver or ""))
            if manual:
                QMessageBox.information(self, "检查更新", "已是最新版本 v%s。" % ver)
            return

        # 有新版本
        self.status.set_text(left="发现新版本 v%s · %s" % (ver, reason))
        if not manual:
            # 静默检查不打扰：只在状态条提示，用户自己点「检查更新」再走确认
            self.status.set_hint("点左下角「检查更新」可立即升级到 v%s" % ver)
            return
        # 全量更新装到 Program Files 需要管理员权限，先讲清楚，别让 UAC 突然弹出来
        need_admin = info.get("kind") == "full"
        tip = ("\n\n注意：安装到 Program Files 需要管理员权限，"
               "届时系统会弹出权限确认，请选择「是」。") if need_admin else ""
        ask = QMessageBox.question(
            self, "发现新版本",
            "新版本 v%s 可用（%s）。%s\n\n现在下载并安装吗？" % (ver, reason, tip),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if ask == QMessageBox.StandardButton.Yes:
            self._apply_update(info)

    def _apply_update(self, info):
        from PySide6.QtCore import QThread, Signal as _Sig

        self.status.set_text(left="正在下载更新 %s…" % info.get("reason", ""))
        self.status.set_hint("")

        class _Worker(QThread):
            done = _Sig(bool, str)
            prog = _Sig(int, int)      # done, total

            def run(_self):
                try:
                    import updater
                    ok, msg = updater.fetch_and_apply(
                        info, on_progress=lambda d, t: _self.prog.emit(int(d), int(t)))
                    _self.done.emit(ok, msg)
                except Exception as exc:
                    _self.done.emit(False, str(exc))

        w = _Worker(self)
        w.prog.connect(self._on_update_progress)
        w.done.connect(self._on_update_downloaded)
        w.finished.connect(w.deleteLater)
        self._upd_worker = w
        w.start()

    def _on_update_progress(self, done: int, total: int):
        """下载进度：状态条进度条 + 左侧文字（% 与已下载/总量）。"""
        if total > 0:
            pct = int(done * 100 / total)
            self.status.start_progress(100, pct)
            self.status.set_text(left="正在下载更新 %d%% （%.1f / %.1f MB）"
                                      % (pct, done / 1048576, total / 1048576))
        else:
            self.status.set_text(left="正在下载更新… %.1f MB" % (done / 1048576))

    def _on_update_downloaded(self, ok: bool, msg: str):
        if ok:
            self.status.finish_progress()
        else:
            self.status.clear_progress()
        if not ok:
            self.status.set_text(left="更新失败")
            QMessageBox.warning(self, "更新失败", msg)
            return
        self.status.set_text(left=msg)
        # 补丁走 rollout 脚本：本进程必须立刻退出，否则 exe 被锁住覆盖不了
        QMessageBox.information(self, "更新就绪", msg + "\n\n点击「确定」后程序将自动关闭并完成更新。")
        self._quit_for_update()

    def _quit_for_update(self):
        """硬退：不给系统任何「连带结束子进程」的机会（文档 16.3 BUG-2）。"""
        try:
            self.status.set_text(left="正在重启以完成更新…")
            QApplication.processEvents()
        except Exception:
            pass
        os._exit(0)

    def current_page(self):
        return self.stack.currentWidget()

    def _on_export(self):
        page = self.current_page()
        if page is not None and hasattr(page, "export"):
            page.export()


def load_icon_image():
    """程序图标：优先用本目录的 NF Graphic 图标.png（v9 配套图标），
    找不到才回退到引擎里内置的印章图（v7/v8 的老图标）。"""
    try:
        from PIL import Image
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "NF Graphic 图标.png")
        if os.path.isfile(p):
            return Image.open(p)
    except Exception:
        pass
    try:
        from PIL import Image
        eng = engine()
        import base64, io
        return Image.open(io.BytesIO(base64.b64decode(eng._ICON_B64)))
    except Exception:
        return None


def _find_selftest_sample():
    """自检样本图：优先命令行传入，其次 exe 同目录的 sample.jpg。"""
    for i, a in enumerate(sys.argv):
        if a == "--selftest" and i + 1 < len(sys.argv):
            cand = sys.argv[i + 1]
            if os.path.isfile(cand):
                return cand
    for name in ("sample.jpg", "sample.png", "_sample.jpg"):
        cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        if os.path.isfile(cand):
            return cand
    return None


def selftest():
    """交付前自检：模型清单 + 证件照 LiYing/Hivision 两条路线各跑一张。

    结果同时写 stdout 与「_selftest.txt」（放在 exe 同目录），方便没有控制台的
    打包版被外部脚本读到结果。
    """
    lines = []
    try:
        eng = engine()
        lines.append("== 模型搜索目录 ==")
        for d in eng._idp_model_dirs():
            lines.append("  " + d)
        lines.append("== 识别到的人像模型 ==")
        found = eng._idp_engine_files()
        for e in found:
            p = e[2]
            size = os.path.getsize(p) / 1048576.0 if os.path.isfile(p) else 0
            lines.append("  %-28s %-30s %.1f MB" % (e[1], os.path.basename(p), size))
        if len(found) < 3:
            lines.append("  !! 应为 3 个模型（RMBG / RVM / MODNet），实际 %d 个" % len(found))

        sample = _find_selftest_sample()
        if sample:
            from PIL import Image
            img = Image.open(sample).convert("RGB")
            for route in ("liying", "hivision"):
                try:
                    res = eng._idp_photo_replica(img, route, (25, 35), (67, 142, 219), dpi=300)
                    if res and res[0] is not None:
                        out = res[0]
                        px = out.getpixel((3, 3))
                        ok = (abs(px[0] - 67) < 14 and abs(px[1] - 142) < 14
                              and abs(px[2] - 219) < 14)
                        lines.append("  %-9s 出图 %s · 角落 %s · 底色%s"
                                     % (route, out.size, px, "正确" if ok else "异常"))
                    else:
                        lines.append("  %-9s !! 出图失败" % route)
                except Exception as ex:
                    lines.append("  %-9s !! 异常 %s" % (route, ex))
        else:
            lines.append("  （未提供测试样本图，跳过推理；可用 --selftest <图片路径> 指定）")
    except Exception as ex:
        lines.append("!! 自检异常：%s" % ex)

    text = "\n".join(lines)
    try:
        print(text)
    except Exception:
        pass
    try:
        with open(os.path.join(os.getcwd(), "_selftest.txt"), "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except Exception:
        pass
    return 0


def run():
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeMenuBar, True)
    # --selftest：不开界面，检查模型是否就位、证件照能否跑通（交付前自检用）
    if "--selftest" in sys.argv:
        return selftest()
    shot_mode = "--shot" in sys.argv
    app = QApplication([])
    app.setApplicationName("NF Graphic")
    app.setFont(f(12))
    px = load_icon_image()
    if px is not None:
        try:
            from nfcore import pil_to_pix
            from PySide6.QtGui import QIcon
            app.setWindowIcon(QIcon(pil_to_pix(px)))
        except Exception:
            pass
    apply_theme(theme_index_of(load_theme_id()), repaint=False)
    w = MainWindow()
    w.show()
    # 启动 3 秒后静默检查更新：主界面先画完，用户不会看到窗口卡在启动阶段。
    # 源码运行不查（updater.check 内部会判断 sys.frozen），免开发时反复连 GitHub。
    from PySide6.QtCore import QTimer
    QTimer.singleShot(3000, w.auto_check_update)

    # --shot <dir>：自检截图（逐标签离屏渲染，用于验收与回归留档）
    if shot_mode:
        i = sys.argv.index("--shot")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(os.getcwd(), "shot")
        os.makedirs(out, exist_ok=True)
        app.processEvents()
        for idx, (key, label, _ic, _sub) in enumerate(MODULES, 1):
            w.navigate(key)
            for _ in range(6):
                app.processEvents()
            page = w.current_page()
            if page is not None:
                page.resize(w.stack.size())
            app.processEvents()
            p = os.path.join(out, "exe_%02d_%s.png" % (idx, key))
            w.grab().save(p)
            print("SHOT", p)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(run())
