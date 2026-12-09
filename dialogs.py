# -*- coding: utf-8 -*-
"""两个弹窗：功能介绍（分类表格）/ 重置软件（清空确认）。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from nfcore import T, FlatButton, f, style_box
from guide import GUIDE


def _hline(color: str) -> QFrame:
    ln = QFrame()
    ln.setFixedHeight(1)
    ln.setStyleSheet("background:%s;border:none;" % color)
    return ln


class GuideDialog(QDialog):
    """功能介绍：分类卡片 + 两列表格（功能名 | 说明）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("NF Graphic · 功能介绍")
        self.setModal(True)
        self.resize(720, 760)
        style_box(self, "background:%s;" % T.APP_BG)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # 标题区
        head = QWidget()
        style_box(head, "background:%s;" % T.SURFACE)
        hv = QVBoxLayout(head)
        hv.setContentsMargins(22, 18, 22, 14)
        hv.setSpacing(3)
        t1 = QLabel("NF Graphic")
        t1.setFont(f(17, 700))
        t1.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
        hv.addWidget(t1)
        t2 = QLabel("功能模块与使用说明")
        t2.setFont(f(11))
        t2.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        hv.addWidget(t2)
        v.addWidget(head)
        v.addWidget(_hline(T.BORDER))

        # 大标题下的置顶说明：启动采用懒加载，先出界面再按需加载引擎与模型
        banner = QWidget()
        style_box(banner, "background:%s;border-bottom:1px solid %s;"
                          % (T.SURFACE_2, T.BORDER))
        bh = QHBoxLayout(banner)
        bh.setContentsMargins(22, 11, 22, 11)
        bh.setSpacing(10)
        dot = QFrame()
        dot.setFixedSize(3, 30)
        dot.setStyleSheet("background:%s;border-radius:1px;" % T.INK)
        bh.addWidget(dot)
        bt = QLabel(
            "<b>启动即用</b>：双击后先出界面，引擎与模型不在启动阶段加载。"
            "只有真正导入 PDF 或点「开始处理」时才按需静默加载，"
            "不弹窗、不打断操作；同一页面二次进入直接复用。")
        bt.setFont(f(11))
        bt.setWordWrap(True)
        bt.setTextFormat(Qt.TextFormat.RichText)
        bt.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        bt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bh.addWidget(bt, 1)
        v.addWidget(banner)

        # 可滚动内容
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        style_box(sc, "background:%s;border:none;" % T.APP_BG)
        body = QWidget()
        style_box(body, "background:%s;" % T.APP_BG)
        bv = QVBoxLayout(body)
        bv.setContentsMargins(18, 16, 18, 16)
        bv.setSpacing(12)

        for title, rows in GUIDE:
            card = QWidget()
            style_box(card, "background:%s;border:1px solid %s;border-radius:%dpx;"
                      % (T.SURFACE, T.BORDER, T.R_CARD))
            cv = QVBoxLayout(card)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(0)

            # 分类标题：左侧主色竖条 + 标题
            th = QWidget()
            th.setStyleSheet("background:transparent;")
            th.setFixedHeight(40)
            hh = QHBoxLayout(th)
            hh.setContentsMargins(12, 0, 12, 0)
            hh.setSpacing(9)
            bar = QFrame()
            bar.setFixedSize(3, 15)
            bar.setStyleSheet("background:%s;border-radius:1px;" % T.INK)
            hh.addWidget(bar)
            lb = QLabel(title)
            lb.setFont(f(12, 600))
            lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
            hh.addWidget(lb)
            hh.addStretch(1)
            cv.addWidget(th)
            cv.addWidget(_hline(T.BORDER))

            for i, (k, desc) in enumerate(rows):
                rw = QWidget()
                bg = "transparent" if i % 2 == 0 else T.SURFACE_2
                rw.setStyleSheet("background:%s;" % bg)
                rh = QHBoxLayout(rw)
                rh.setContentsMargins(12, 8, 12, 8)
                rh.setSpacing(14)
                a = QLabel(k)
                a.setFont(f(11, 600))
                a.setFixedWidth(84)
                a.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                a.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
                rh.addWidget(a)
                b = QLabel(desc)
                b.setFont(f(11))
                b.setWordWrap(True)
                b.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
                b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                rh.addWidget(b, 1)
                cv.addWidget(rw)
            bv.addWidget(card)

        bv.addStretch(1)
        sc.setWidget(body)
        v.addWidget(sc, 1)
        v.addWidget(_hline(T.BORDER))

        # 底部关闭
        foot = QWidget()
        style_box(foot, "background:%s;border:none;" % T.SURFACE)
        fh = QHBoxLayout(foot)
        fh.setContentsMargins(18, 11, 18, 11)
        fh.addStretch(1)
        b = FlatButton("关闭", height=34)
        b.setFixedWidth(120)
        b.clicked.connect(self.accept)
        fh.addWidget(b)
        v.addWidget(foot)


class ResetDialog(QDialog):
    """重置软件确认：说明将清空哪些内容。"""

    ITEMS = (
        "清空所有已导入的文件（PDF、印章图片、待抠图片、身份证、证件照）",
        "清空全部处理结果与预览（抠图结果、矫正结果、成品照片）",
        "各模块参数回出厂默认（容差、浓淡、对比度、印章直径、边距、规格、底色…）",
        "全局设置回默认：导出目录回桌面、DPI 回 300、颜色模式回 RGB",
        "界面主题回「浅色·冷灰」，并删除界面记忆文件",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("重置软件")
        self.setModal(True)
        self.setFixedWidth(520)
        style_box(self, "background:%s;" % T.SURFACE)

        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(10)

        t1 = QLabel("确定要全部重置吗？")
        t1.setFont(f(14, 700))
        t1.setStyleSheet("color:%s;background:transparent;" % T.TEXT)
        v.addWidget(t1)
        t2 = QLabel("软件将回到首次使用前的状态：")
        t2.setFont(f(11))
        t2.setStyleSheet("color:%s;background:transparent;" % T.TEXT_SUB)
        v.addWidget(t2)

        for s in self.ITEMS:
            row = QWidget()
            row.setStyleSheet("background:transparent;")
            h = QHBoxLayout(row)
            h.setContentsMargins(2, 1, 0, 1)
            h.setSpacing(8)
            dot = QLabel("·")
            dot.setFont(f(12, 700))
            dot.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
            dot.setFixedWidth(8)
            h.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            lb = QLabel(s)
            lb.setFont(f(11))
            lb.setWordWrap(True)
            lb.setStyleSheet("color:%s;background:transparent;" % T.TEXT_2)
            h.addWidget(lb, 1)
            v.addWidget(row)

        warn = QLabel("此操作不可撤销。")
        warn.setFont(f(11, 600))
        warn.setStyleSheet("color:#C8302A;background:transparent;")
        v.addWidget(warn)
        v.addSpacing(4)

        hb = QHBoxLayout()
        hb.setSpacing(8)
        hb.addStretch(1)
        cancel = FlatButton("取消", height=34)
        cancel.setFixedWidth(104)
        cancel.clicked.connect(self.reject)
        hb.addWidget(cancel)
        ok = FlatButton("确认重置", primary=True, height=34)
        ok.setFixedWidth(124)
        ok.clicked.connect(self.accept)
        hb.addWidget(ok)
        v.addLayout(hb)
