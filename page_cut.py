# -*- coding: utf-8 -*-
"""抠图页：红章 / 蓝章 / 二维码（同一骨架，按规格参数化）。

批量模式（与「PDF 拆分 / 骑马钉排版」同一套交互）：
  · 右栏「抠图参数」「导出尺寸」卡始终作用在**当前列表选中**的那一张上；
    每张图各自保存一套参数（去白底 / 容差 / 浓度 / 对比度 / 尺寸），互不影响。
  · 右栏下方是批量文件列表，撑满剩余高度；点列表切换、改参数只改选中那张。
  · 新导入的文件默认套用当前参数（「批量导入使用默认调整参数」）。
  · 导出走右上角全局「导出文件」；DPI 与颜色模式由顶栏控制。
    导出格式固定 PNG（唯一能保留透明通道的常用格式），因此不再显示格式下拉。
"""
from __future__ import annotations

import os

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QListWidget, QListWidgetItem, QMessageBox, QSizePolicy,
)

from nfcore import (
    T, Section as Card, CheckRow, ComboField, FlatButton, Hint, NumField, Row, TextField,
    TwoUpCanvas, btn_row, engine, f, pil_to_pix,
)
from page_id import ThumbGrid
from page_pdf import DocToolPage

# 首项「原图大小」：导入后就按原图像素输出，不改尺寸（默认项）
ORIGINAL_IDX = 0
SIZE_PRESETS = [
    ("原图大小", 0.0),
    ("合同章、企业公章（4.2cm）", 42.0),
    ("个体企业、财务章（3.8cm）", 38.0),
    ("有限公司、发票章（4.0cm）", 40.0),
    ("法人私章（2.0cm）", 20.0),
]
IMG_EXTS = ("png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff")
CUSTOM_IDX = 5


class CutPage(DocToolPage):
    def __init__(self, state, status, key: str, parent=None):
        super().__init__(state, status, parent)
        self.key = key
        spec = engine().SealStamper._CUT_SPECS[key]
        self.title = spec[0]
        self.tag, self.channel, self.default_tol, self.extra = spec[1]
        self.use_presets = self.extra.get("use_presets", True)

        # 批量列表：每项 {"path","name","src","out","dpi","note","src_dpi",
        #                "white","tol","color","contrast","size_idx","custom_cm"}
        self.items = []
        self.sel = -1
        self.files_list = None
        self._loading = False      # 回填控件时屏蔽参数回调

        self.setAcceptDrops(True)

        # 左侧：上方缩略图墙（点击切换当前图），下方双联画布（原图 / 抠图结果）。
        # 之前只有画布，导入后没法点着切换，只能靠右栏列表，交互不到位。
        # 格子按 104 绘制，但 cell 自身含文件名行约 196px 高，
        # 高度上限设太小会把格子挤没（表现为缩略图墙一片空白）。
        self.grid = ThumbGrid((104, 104), reorderable=False, cols=6)
        self.grid.setFixedHeight(218)   # 容纳 cell(196) + 上下内边距
        self.grid.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Fixed)
        self.grid.setVisible(False)
        self.grid.setToolTip("单击切换当前图片；DELETE 删除")
        self.grid.picked.connect(self._on_grid_pick)
        self.grid.import_requested.connect(self.pick)
        self.grid.delete_requested.connect(self._on_grid_delete)
        self._lv.addWidget(self.grid)

        self.canvas = TwoUpCanvas("原图", "抠图结果")
        self.canvas.files_dropped.connect(self._on_drop)
        # 左侧原图窗口空着时，点一下就是选图导入
        self.canvas.import_requested.connect(self.pick)
        self._lv.addWidget(self.canvas, 1)

        self.add_card(self._card_source())
        self.add_card(self._card_params())
        if self.use_presets:
            self.add_card(self._card_size())

    # ------------------------------------------------------------ 卡片
    def _card_source(self) -> Card:
        card = Card("文件")
        self.path_field = TextField("尚未导入图片", align="left")
        self.path_field.setReadOnly(True)
        self.path_field.setToolTip("可一次导入多张；每张各自保存一套抠图参数")
        card.add(Row("待抠图片", self.path_field))
        b = FlatButton("导入（可多选）", icon="plus")
        b.clicked.connect(self.pick)
        b2 = FlatButton("清除全部")
        b2.clicked.connect(self.clear)
        card.add(btn_row(b, b2))

        # 批量列表：撑满剩余高度（与拆分/骑马钉页一致）
        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(150)
        self.files_list.setSizePolicy(QSizePolicy.Policy.Expanding,
                                      QSizePolicy.Policy.Expanding)
        self.files_list.setFont(f(11))
        self.files_list.setWordWrap(False)
        self.files_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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

        self.info = Hint("导入后按默认参数自动抠图；点列表切换，改参数只影响选中那张。")
        card.add(self.info)
        return card

    def _card_params(self) -> Card:
        card = Card("抠图参数")
        white_label = "二维码去白底" if self.channel == "D" else "印章去白底"
        self.white_bg = CheckRow(white_label, True)
        self.white_bg.toggled.connect(self._on_param)
        card.add_header(self.white_bg)

        self.tol_field = NumField(str(self.default_tol), "")
        self.tol_field.editingFinished.connect(self._on_param)
        card.add(Row("%s容差" % self.tag, self.tol_field))

        if self.channel == "D":
            self.black_chk = CheckRow("覆盖为纯黑", False)
            self.black_chk.toggled.connect(self._on_param)
            card.add_header(self.black_chk)
        else:
            self.black_chk = None

        self.color_field = NumField("100", "%")
        self.color_field.editingFinished.connect(self._on_param)
        self.contrast_field = NumField("100", "%")
        self.contrast_field.editingFinished.connect(self._on_param)
        card.add(Row("%s浓度" % self.tag, self.color_field))
        card.add(Row("对比度", self.contrast_field))
        card.add(Hint("参数作用于当前选中的图片；容差 0–120，越小抠得越干净。"))
        return card

    def _card_size(self) -> Card:
        card = Card("导出尺寸")
        self.size_combo = ComboField([x[0] for x in SIZE_PRESETS] + ["自定义"],
                                     ORIGINAL_IDX)
        self.size_combo.currentIndexChanged.connect(self._on_param)
        card.add(Row("预设尺寸", self.size_combo))
        self.custom_cm = NumField("4.0", "cm")
        self.custom_cm.editingFinished.connect(self._on_param)
        card.add(Row("自定义", self.custom_cm))
        card.add(Hint("抠图结果按内容边界裁成正方形，并标定打印尺寸。"))
        return card

    # ------------------------------------------------------------ 参数模型
    def _defaults(self) -> dict:
        """新导入文件的默认参数（= 当前界面上显示的这套）。"""
        return {
            "white": self.white_bg.isChecked(),
            "tol": self._int(self.tol_field, 0, 120, self.default_tol),
            "color": self._int(self.color_field, 0, 200, 100),
            "contrast": self._int(self.contrast_field, 50, 200, 100),
            "size_idx": self.size_combo.currentIndex() if self.use_presets
                        else ORIGINAL_IDX,
            "custom_cm": self.custom_cm.value(4.0) if self.use_presets else 4.0,
        }

    def _apply_to_ui(self, it):
        """把某一项的参数回填到右侧控件（屏蔽回调，避免连锁重算）。"""
        self._loading = True
        try:
            self.white_bg.setChecked(bool(it["white"]))
            self.tol_field.setText(str(it["tol"]))
            self.color_field.setText(str(it["color"]))
            self.contrast_field.setText(str(it["contrast"]))
            if self.use_presets:
                self.size_combo.setCurrentIndex(int(it["size_idx"]))
                self.custom_cm.setText("%.1f" % float(it["custom_cm"]))
        finally:
            self._loading = False

    def _save_from_ui(self, it):
        """把右侧控件当前值写回某一项。"""
        it["white"] = self.white_bg.isChecked()
        it["tol"] = self._int(self.tol_field, 0, 120, self.default_tol)
        it["color"] = self._int(self.color_field, 0, 200, 100)
        it["contrast"] = self._int(self.contrast_field, 50, 200, 100)
        if self.use_presets:
            it["size_idx"] = self.size_combo.currentIndex()
            cm = self.custom_cm.value(4.0)
            it["custom_cm"] = cm if 0.5 <= cm <= 15.0 else 4.0

    def _int(self, field, lo, hi, default=100):
        try:
            v = int(field.value(default))
        except Exception:
            v = default
        return v if lo <= v <= hi else default

    def _mm_of(self, it):
        """某一项的目标毫米数；0 表示「原图大小」。"""
        if not self.use_presets:
            return 0.0, "原图"
        i = int(it.get("size_idx", ORIGINAL_IDX))
        if i == CUSTOM_IDX:
            cm = float(it.get("custom_cm", 4.0))
            if not (0.5 <= cm <= 15.0):
                cm = 4.0
            return cm * 10.0, "自定义"
        if 0 <= i < len(SIZE_PRESETS):
            return SIZE_PRESETS[i][1], SIZE_PRESETS[i][0]
        return 0.0, "原图大小"

    def _mm(self):
        """当前选中项的目标毫米数（兼容旧接口）。"""
        it = self._current()
        return self._mm_of(it) if it is not None else (0.0, "原图大小")

    # ------------------------------------------------------------ 列表
    def _current(self):
        if 0 <= self.sel < len(self.items):
            return self.items[self.sel]
        return None

    def _refresh_list(self):
        if self.files_list is None:
            return
        self.files_list.blockSignals(True)
        self.files_list.clear()
        for i, it in enumerate(self.items):
            ok = it.get("out") is not None
            text = "%s%s" % (it["name"], "" if ok else "  ·  未抠到")
            item = QListWidgetItem(text)
            item.setToolTip("%s\n%d×%d px%s"
                            % (it["path"], it["src"].size[0], it["src"].size[1],
                               "" if ok else "\n未检测到目标像素"))
            self.files_list.addItem(item)
        self.files_list.setCurrentRow(self.sel if self.sel >= 0 else -1)
        self.files_list.blockSignals(False)
        self.files_list.setVisible(len(self.items) > 0)
        self.path_field.setText(self._summary_text())
        self._fill_grid()      # 缩略图墙与列表同源，一起刷新

    def _summary_text(self) -> str:
        if not self.items:
            return ""
        if len(self.items) == 1:
            return self.items[0]["name"]
        return "%s 等 %d 个文件" % (self.items[0]["name"], len(self.items))

    def _select(self, row: int, rerender: bool = True):
        if not self.items:
            self.sel = -1
            return
        row = max(0, min(row, len(self.items) - 1))
        self.sel = row
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.setCurrentRow(row)
            self.files_list.blockSignals(False)
        if self.grid is not None:
            self.grid.set_selected(row)
        it = self.items[row]
        self._apply_to_ui(it)
        if rerender:
            self._show(it)

    def _on_pick_row(self, row: int):
        if row >= 0:
            self._select(row)

    # ------------------------------------------------------------ 缩略图墙
    def _fill_grid(self):
        """重建左侧缩略图墙：优先显示抠图结果，没有则显示原图。"""
        if self.grid is None:
            return
        if not self.items:
            self.grid.setVisible(False)
            self.grid.set_items([])
            return
        self.grid.setVisible(True)
        entries = []
        for it in self.items:
            img = it.get("out") or it.get("src")
            entries.append((self._thumb(img, (104, 104)), it["name"], it.get("note") or ""))
        self.grid.set_items(entries)
        self.grid.set_selected(self.sel)

    @staticmethod
    def _thumb(img, size=(104, 104)):
        if img is None:
            return None
        try:
            im = img.convert("RGB")
        except Exception:
            im = img
        w, h = im.size
        k = min(size[0] / float(w), size[1] / float(h))
        show = im.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)
        return pil_to_pix(show)

    def _on_grid_pick(self, i: int):
        if 0 <= i < len(self.items):
            self._select(i)

    def _on_grid_delete(self, i: int):
        if not (0 <= i < len(self.items)):
            return
        try:
            self.items.pop(i)
        except Exception:
            return
        self._fill_grid()
        if self.items:
            self._select(min(i, len(self.items) - 1))
        else:
            self.clear()

    # ------------------------------------------------------------ 导入
    def _on_drop(self, paths):
        imgs = [p for p in paths if p.lower().rsplit(".", 1)[-1] in IMG_EXTS]
        if imgs:
            self.add_files(imgs)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        self._on_drop([p for p in paths if p])

    def pick(self):
        ps, _ = QFileDialog.getOpenFileNames(
            self, "选择图片（可多选）", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;所有文件 (*.*)")
        if ps:
            self.add_files(ps)

    def load(self, paths):
        """兼容旧调用名：单张或多张。"""
        self.add_files(paths if isinstance(paths, (list, tuple)) else [paths])

    def add_files(self, paths):
        defaults = self._defaults()       # 批量导入统一套用当前这套参数
        added = 0
        first_new = len(self.items)
        for p in paths:
            try:
                img = Image.open(p)
                img.load()
                img = img.convert("RGB")
            except Exception:
                continue
            it = {"path": p, "name": os.path.basename(p), "src": img,
                  "out": None, "dpi": None, "note": "", "src_dpi": self._src_dpi(img)}
            it.update(defaults)
            self._cut_one(it)             # 导入即按默认参数抠好
            self.items.append(it)
            added += 1
        if not added:
            QMessageBox.warning(self, "无法读取", "没有可用的图片。")
            return
        self._refresh_list()
        self._select(first_new)
        self.info.setText("已导入 %d 张 · 点列表切换，改参数只影响选中那张" % len(self.items))
        self._push_status()

    @staticmethod
    def _src_dpi(img) -> float:
        try:
            got = img.info.get("dpi")
            if got and len(got) >= 1 and got[0] and float(got[0]) > 1:
                return float(got[0])
        except Exception:
            pass
        return 300.0

    def clear(self):
        self.items = []
        self.sel = -1
        self.path_field.clear()
        if self.files_list is not None:
            self.files_list.blockSignals(True)
            self.files_list.clear()
            self.files_list.setVisible(False)
            self.files_list.blockSignals(False)
        self.canvas.set_images(None, None)
        self._fill_grid()
        self.info.setText("导入后按默认参数自动抠图；点列表切换，改参数只影响选中那张。")
        self._push_status()

    def reset_values(self):
        self.clear()
        self.white_bg.setChecked(True)
        self.tol_field.setText(str(self.default_tol))
        if self.black_chk is not None:
            self.black_chk.setChecked(False)
        self.color_field.setText("100")
        self.contrast_field.setText("100")
        if self.use_presets:
            self.size_combo.setCurrentIndex(ORIGINAL_IDX)
            self.custom_cm.setText("4.0")

    # ------------------------------------------------------------ 处理
    def _cut_one(self, it):
        """按 it 自己那套参数抠一张，结果写回 it["out"]/["dpi"]/["note"]。"""
        eng = engine()
        src = it["src"]
        w, h = src.size
        if not it["white"]:
            cut = src.copy()
            it["dpi"] = None
            it["note"] = ""
        else:
            tol = int(it["tol"])
            if self.channel == "D":
                cut, note = eng.keep_qr_only(src, tol)
                it["note"] = note
            else:
                cut = eng.keep_color_only(src, tol, self.channel)
                it["note"] = ""
            hist = cut.getchannel("A").histogram()
            if w * h - hist[0] == 0:
                it["out"] = None
                it["dpi"] = None
                it["note"] = "未检测到%s像素，请调小容差或更换图片" % self.tag
                return
            cut = eng.enhance_color(
                cut,
                int(it["color"]),
                int(it["contrast"]),
            )
            if self.channel == "D" and self.black_chk and self.black_chk.isChecked():
                alpha = cut.getchannel("A")
                black = Image.new("L", cut.size, 0)
                cut = Image.merge("RGBA", (black, black, black, alpha))
            mm, _n = self._mm_of(it)
            if self.use_presets and mm > 0:
                cut, it["dpi"] = eng.square_mm(cut, mm)
            else:
                trimmed = eng.trim_transparent(cut)
                if trimmed.width <= 1 or trimmed.height <= 1:
                    trimmed = cut
                cut, it["dpi"] = trimmed, None
        it["out"] = cut
        it["note"] = it.get("note", "")

    def refresh(self):
        """参数改动：只重算当前选中那张。"""
        it = self._current()
        if it is None:
            return
        self._cut_one(it)
        self._refresh_list()
        self._show(it)
        self._push_status()

    def _on_param(self):
        if self._loading:
            return
        it = self._current()
        if it is None:
            return
        self._save_from_ui(it)
        self.refresh()

    # ------------------------------------------------------------ 显示
    def _show(self, it):
        if it is None:
            self.canvas.set_images(None, None)
            return
        self.canvas.set_images(self._board(it["src"]), self._board(it.get("out")))

    def _board(self, img):
        """合成到棋盘格，标示透明区域。"""
        if img is None:
            return None
        eng = engine()
        w, h = img.size
        k = min(1.0, 1200.0 / max(w, h))
        if k < 1.0:
            img = img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)
        board = eng._checkerboard(img.size[0], img.size[1], 12).convert("RGB")
        if img.mode == "RGBA":
            board.paste(img, (0, 0), img)
        else:
            board.paste(img.convert("RGB"), (0, 0))
        return pil_to_pix(board)

    # ------------------------------------------------------------ 底部信息栏
    def _status_text(self):
        chan = "二维码" if self.channel == "D" else "%s通道" % self.tag
        it = self._current()
        if it is None:
            return {"left": "%s · 就绪" % self.title,
                    "mid": "导入图片后自动按%s抠图 · 可一次导入多张" % chan,
                    "right": "0 张"}
        ok = sum(1 for x in self.items if x.get("out") is not None)
        w, h = it["src"].size
        if it.get("out") is None:
            mid = "%s · %d×%d px" % (it.get("note") or "未检测到目标像素", w, h)
        else:
            cw, ch = it["out"].size
            mm, nm = self._mm_of(it)
            if it.get("dpi"):
                mid = ("原图 %d×%d px · 输出 %d×%d px · %s · %s"
                       % (w, h, cw, ch, nm, "%.0f DPI" % it["dpi"]))
            else:
                mid = "原图 %d×%d px · 输出 %d×%d px · %s（保持原尺寸）" % (
                    w, h, cw, ch, nm)
        return {"left": "%s · %s（第 %d/%d 张）"
                         % (self.title, it["name"], self.sel + 1, len(self.items)),
                "mid": mid,
                "right": "已抠 %d / %d 张" % (ok, len(self.items))}

    def _push_status(self):
        try:
            self.status.set_text(**self._status_text())
        except Exception:
            pass

    def on_show(self):
        self._push_status()

    # ------------------------------------------------------------ 导出
    def _dpi_value(self):
        """顶栏 DPI → 整数。「原图」或非法值返回 0（表示不重算像素）。"""
        t = (self.state.dpi or "").strip()
        if not t or not t.isdigit():
            return 0
        return int(t)

    def _colorize(self, img):
        """按顶栏「颜色」把导出图转成对应模式。

        RGB：原样（PNG 保留透明）。
        CMYK：转 CMYK——PNG 不能存 CMYK，改存 TIFF（无损）。
        """
        if self.state.color_mode != "CMYK":
            return img, ".png"
        if img.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, (0, 0), img)
            img = bg
        return img.convert("CMYK"), ".tif"

    def _export_one(self, it, d) -> tuple:
        """导出单项，返回 (是否成功, 输出路径或错误说明)。"""
        img = it.get("out")
        if img is None:
            return False, "%s：无抠图内容" % it["name"]
        dv = self._dpi_value()
        mm, _nm = self._mm_of(it)
        out_dpi = None
        if dv > 0 and self.use_presets and mm > 0:
            s2 = max(1, round(mm / 25.4 * dv))
            img = img.resize((s2, s2), Image.LANCZOS)
            out_dpi = (dv, dv)
        elif dv > 0 and self.use_presets and mm <= 0:
            src_dpi = it.get("src_dpi") or 300.0
            if src_dpi <= 1:
                src_dpi = 300.0
            k = dv / src_dpi
            if abs(k - 1.0) > 1e-3:
                nw = max(1, int(round(img.width * k)))
                nh = max(1, int(round(img.height * k)))
                img = img.resize((nw, nh), Image.LANCZOS)
            out_dpi = (dv, dv)
        if out_dpi is None and it.get("dpi"):
            out_dpi = (it["dpi"], it["dpi"])

        img, ext = self._colorize(img)
        base = os.path.splitext(it["name"])[0]
        out = self._unique(d, base + "_抠图", ext)
        try:
            if img.mode == "CMYK":
                img.save(out, dpi=out_dpi) if out_dpi else img.save(out)
            elif out_dpi:
                img.save(out, dpi=out_dpi)
            else:
                img.save(out)
        except Exception as e:
            return False, "%s：%s" % (it["name"], e)
        return True, out

    def export(self):
        """批量导出（右上角全局「导出文件」调用）：列表里全部图片。"""
        if not self.items:
            QMessageBox.information(self, "提示", "请先导入图片。")
            return
        d = self.state.export_dir
        if not os.path.isdir(d):
            QMessageBox.warning(self, "提示", "导出目录不存在：%s" % d)
            return
        ok, fails = 0, []
        for it in self.items:
            good, res = self._export_one(it, d)
            if good:
                ok += 1
            else:
                fails.append(res)
        if ok:
            fmt = "TIFF" if self.state.color_mode == "CMYK" else "PNG"
            self.status.set_text(
                left="已导出 %d 张到 %s" % (ok, d),
                mid="%s · %s" % (fmt, self.state.color_mode),
                right="%d 张" % ok)
        if fails:
            QMessageBox.warning(self, "部分失败", "\n".join(fails[:10]))
            return
        QMessageBox.information(
            self, "导出完成",
            "已导出 %d 张抠图（%s，%s）：\n%s"
            % (ok, "TIFF" if self.state.color_mode == "CMYK" else "PNG",
               self.state.color_mode, d))

    @staticmethod
    def _unique(directory, name, ext=".png"):
        out = os.path.join(directory, name + ext)
        if not os.path.exists(out):
            return out
        for i in range(2, 1000):
            out = os.path.join(directory, "%s_%d%s" % (name, i, ext))
            if not os.path.exists(out):
                return out
        raise RuntimeError("同名文件过多")
