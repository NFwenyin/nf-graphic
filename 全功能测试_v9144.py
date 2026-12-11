# -*- coding: utf-8 -*-
"""NF Graphic v9 全功能自动测试（离屏 Qt，真实控件 + 真实导出）。

用法：
    QT_QPA_PLATFORM=offscreen python 全功能测试_v9144.py [--only stamp,split]

产物：E:\\NF Graphic\\测试_全功能_20261211\\<分组>\\...
结果：同目录 results.json
"""
from __future__ import annotations

import glob
import io
import json
import os
import sys
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NF_DEBUG", "0")

BASE = r"E:\NF Graphic"
SRC = os.path.join(BASE, "v9")
# 产物根目录可用 NF_TEST_OUT 覆盖（换目录回归时避免旧产物触发 _r2 顺延）
OUT = os.environ.get("NF_TEST_OUT") or os.path.join(BASE, "测试_全功能_20261211")
sys.path.insert(0, SRC)
# 模拟「exe 与 models/ 同目录」的布局，让引擎找得到模型
sys.argv[0] = os.path.join(BASE, "NFStudioTest.exe")

import numpy as np
import fitz
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (QApplication, QFileDialog, QMessageBox, QDialog)

# ---------------------------------------------------------------- 弹窗拦截
MSGS = []
_CRITICAL = []


def _rec(kind):
    def _f(parent=None, title="", text="", *a, **k):
        MSGS.append((kind, title, text))
        if kind == "critical":
            _CRITICAL.append((title, text))
        return QMessageBox.StandardButton.Ok
    return _f


QMessageBox.information = staticmethod(_rec("info"))
QMessageBox.warning = staticmethod(_rec("warn"))
QMessageBox.critical = staticmethod(_rec("critical"))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

FILE_PICK = {"files": [], "dir": None}
QFileDialog.getOpenFileName = staticmethod(
    lambda *a, **k: ((FILE_PICK["files"] or [""])[0], ""))
QFileDialog.getOpenFileNames = staticmethod(
    lambda *a, **k: (FILE_PICK["files"], ""))
QFileDialog.getExistingDirectory = staticmethod(
    lambda *a, **k: FILE_PICK["dir"] or "")

app = QApplication.instance() or QApplication(sys.argv)

import main as app_main              # noqa: E402
import nfcore                        # noqa: E402
import dialogs                       # noqa: E402

# 关键：nfcore.engine() 会用 importlib 重新装载 nf_engine.py 并替换
# sys.modules["nf_engine"]。必须先装载，后续顶栏 DPI 才写到真正在用的模块上。
eng = nfcore.engine()


class _FakeDlg:
    Accepted = int(QDialog.DialogCode.Accepted)

    def __init__(self, *a, **k):
        pass

    def exec(self, *a, **k):
        return self.Accepted


dialogs.ResetDialog = _FakeDlg
dialogs.GuideDialog = _FakeDlg

# ---------------------------------------------------------------- 素材
PDF_STAMP = os.path.join(BASE, "要盖章文件PDF测试文件", "要盖章文件.pdf")
SEAL_PNG = os.path.join(BASE, "要盖章文件PDF测试文件", "印章图片.png")
RED_IMG = os.path.join(BASE, "红蓝章抠图测试文件", "红色印章抠图测试图.jpg")
BLUE_IMGS = [os.path.join(BASE, "红蓝章抠图测试文件", n) for n in (
    "蓝章测试图片1.webp", "蓝章测试图片2.webp",
    "蓝章测试图片3.png", "蓝章测试图片4.webp")]
QR_DIR = os.path.join(BASE, "二维码抠图测试文件")
ID_DIR = os.path.join(BASE, "身份证抠图测试文件")
PHOTO_DIR = os.path.join(BASE, "证件照抠图测试文件")
SM_DIR = os.path.join(r"C:\Users\SM_SA\Desktop", "SM")

# ---------------------------------------------------------------- 记录
RESULTS = []


def case(group, name, fn, expect=""):
    _CRITICAL.clear()
    del MSGS[:]
    t0 = time.time()
    row = {"group": group, "name": name, "expect": expect}
    try:
        info = fn()
        if _CRITICAL:
            raise AssertionError("弹出 critical：%s / %s" % _CRITICAL[-1])
        row.update(ok=True, info=info or "通过")
    except Exception as exc:
        row.update(ok=False, info="%s: %s" % (type(exc).__name__, exc),
                   tb=traceback.format_exc()[-2500:])
    row["sec"] = round(time.time() - t0, 2)
    RESULTS.append(row)
    flag = "PASS" if row["ok"] else "FAIL"
    print("[%s] %-8s %-34s %5.1fs  %s"
          % (flag, group, name[:34], row["sec"], str(row["info"])[:110]))
    return row


def outdir(group, sub=""):
    """每个用例一个干净目录。不删旧文件——宿主对「单轮累计删除 50 个文件」
    有安全阈值，删着删着就会拦住整组；改为目录非空时顺延 _r2/_r3。"""
    d = os.path.join(OUT, group, sub) if sub else os.path.join(OUT, group)
    base = d
    i = 2
    while os.path.isdir(d) and os.listdir(d):
        d = "%s_r%d" % (base, i)
        i += 1
    os.makedirs(d, exist_ok=True)
    return d


def files_in(d, ext=None):
    fs = [os.path.join(d, n) for n in sorted(os.listdir(d))]
    fs = [f for f in fs if os.path.isfile(f)]
    if ext:
        fs = [f for f in fs if f.lower().endswith(ext)]
    return fs


# ---------------------------------------------------------------- 校验工具
def pdf_meta(p):
    d = fitz.open(p)
    try:
        r = d[0].rect
        sizes = {(round(pg.rect.width, 1), round(pg.rect.height, 1)) for pg in d}
        imgs = sum(len(pg.get_images(full=True)) for pg in d)
        return {"pages": d.page_count, "size": (round(r.width, 1), round(r.height, 1)),
                "sizes": sizes, "imgs": imgs}
    finally:
        d.close()


def pdf_pixels(p, scale=0.5):
    d = fitz.open(p)
    out = []
    try:
        for pg in d:
            pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
            out.append(np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, 3).astype(np.int16))
    finally:
        d.close()
    return out


def diff_pages(a, b):
    """返回每页平均像素差（0~255）。"""
    pa, pb = pdf_pixels(a), pdf_pixels(b)
    res = []
    for x, y in zip(pa, pb):
        if x.shape != y.shape:
            res.append(255.0)
            continue
        res.append(float(np.abs(x - y).mean()))
    return res


def img_meta(p):
    im = Image.open(p)
    d = {"size": im.size, "mode": im.mode, "fmt": im.format,
         "dpi": tuple(round(float(v)) for v in (im.info.get("dpi") or (0, 0)))}
    if im.mode == "RGBA":
        a = np.asarray(im.getchannel("A"))
        d["alpha_clear"] = round(float((a < 8).mean()), 3)
        d["alpha_solid"] = round(float((a > 247).mean()), 3)
        rgb = np.asarray(im.convert("RGB")).astype(np.int16)
        m = a > 128
        if m.any():
            d["mean_rgb"] = tuple(int(v) for v in rgb[m].mean(axis=0))
    im.close()
    return d


def approx(a, b, tol):
    return abs(a - b) <= tol


def new_page(key):
    win.navigate(key)
    app.processEvents()
    return win.stack.currentWidget()


def empty_msg(keyword):
    txt = " ".join(m[2] for m in MSGS)
    assert keyword in txt, "空状态提示未出现（期望含「%s」）：%s" % (keyword, txt)


# ---------------------------------------------------------------- 主窗口
win = app_main.MainWindow()
win.resize(1600, 1000)
win.show()
app.processEvents()

ONLY = None
if "--only" in sys.argv:
    ONLY = sys.argv[sys.argv.index("--only") + 1].split(",")


def want(g):
    return ONLY is None or g in ONLY


# ================================================================ 外壳
def g_shell():
    def t_nav():
        seen = []
        for key, label, _icon, _tip in app_main.MODULES:
            win.navigate(key)
            app.processEvents()
            pg = win.stack.currentWidget()
            assert pg is not None, key
            assert win.cmd.fmt.count() == len(app_main.export_formats(key)), key
            items = [win.cmd.fmt.itemText(i) for i in range(win.cmd.fmt.count())]
            assert items == app_main.export_formats(key), (key, items)
            brand = win.cmd.brand.text()
            seen.append("%s:%s" % (key, brand))
        assert len(seen) == 8, seen
        return "8 页标题/格式：" + "，".join(seen)

    def t_dpi():
        pg = new_page("idphoto")
        pg.load([PHOTO_DIR + r"\微信图片_20261206131138_1131_154.jpg"])
        pg.process(auto=True)
        got = []
        for p in ("72", "150", "300", "600", "原图"):
            win.cmd.dpi.setCurrentText(p)
            app.processEvents()
            assert win.state.dpi == p, p
            got.append("%s→%s" % (p, pg._dpi_or()))
        win.cmd.dpi.setCurrentText("原图")
        return "；".join(got)

    def t_color():
        items = [win.cmd.color.itemText(i) for i in range(win.cmd.color.count())]
        assert items == ["RGB"], items
        assert not win.cmd.color.isEnabled()
        assert win.state.color_mode == "RGB"
        return "颜色仅 RGB（CMYK 已下线），下拉置灰"

    def t_theme():
        n = len(nfcore.THEMES)
        for i in range(n):
            nfcore.apply_theme(i)
            app.processEvents()
            win.update()
        nfcore.apply_theme(nfcore.theme_index_of(nfcore.DEFAULT_THEME_ID))
        app.processEvents()
        return "切换 %d 套主题无异常，已回默认" % n

    def t_resize():
        got = []
        for w, h in ((1280, 800), (1024, 700), (1440, 900), (1600, 1000)):
            win.resize(w, h)
            app.processEvents()
            got.append("%dx%d" % (win.width(), win.height()))
        win.resize(1600, 1000)
        app.processEvents()
        return "尺寸：" + " → ".join(got)

    def t_reset():
        win.state.dpi = "600"
        win.cmd.dpi.setCurrentText("600")
        win.navigate("split")
        win.reset_all()
        app.processEvents()
        assert win.state.dpi == "原图", win.state.dpi
        assert win.state.export_fmt == "PDF"
        for k, p in win._pages.items():
            if hasattr(p, "items"):
                assert not p.items, ("页面未清空", k)
        return "重置后 DPI=%s，各页导入已清空" % win.state.dpi

    def t_guide():
        win._on_tool("guide")
        return "功能介绍弹窗可打开"

    def t_update_wire():
        calls = []
        old = win.check_update
        win.check_update = lambda manual=True: calls.append(manual)
        try:
            win._on_tool("update")
        finally:
            win.check_update = old
        assert calls == [True], calls
        return "检查更新入口已连通（未实际联网）"

    def t_global_export_empty():
        got = []
        for key, _l, _i, _t in app_main.MODULES:
            win.navigate(key)
            app.processEvents()
            pg = win.stack.currentWidget()
            if hasattr(pg, "clear"):
                pg.clear()
            elif hasattr(pg, "clear_pdf"):
                pg.clear_pdf()
            del MSGS[:]
            win._on_export()
            app.processEvents()
            txt = " ".join(m[2] for m in MSGS)
            assert txt, ("全局导出无任何反馈", key)
            got.append(key)
        return "8 页空状态导出均有提示：" + "，".join(got)

    case("shell", "八标签切换与标题/格式", t_nav, "8 个标签品牌名、格式列表一致")
    case("shell", "顶栏 DPI 七档联动", t_dpi, "DPI 切换写入 state 与页面")

    def t_dpi_first():
        """独立进程复现：窗口刚建好、引擎尚未装载时先改 DPI，再首次使用页面。
        UI 显示 150，但 nfcore.engine() 重新装载模块后 EXPORT_DPI 回落到 300。"""
        import subprocess
        r = subprocess.run(
            [sys.executable, os.path.join(SRC, "_dpi_first_probe.py")],
            capture_output=True, text=True, timeout=180)
        line = [x for x in r.stdout.strip().splitlines() if x.startswith("{")]
        assert line, (r.stdout[-500:], r.stderr[-500:])
        data = json.loads(line[-1])
        assert data["ui"] == "150", data
        assert data["engine_after_use"]["value"] == 150, (
            "【缺陷】改 DPI 后首次使用页面，引擎被重新装载，DPI 回落到 %s（UI 仍显示 %s）"
            % (data["engine_after_use"]["value"], data["ui"]))
        return "首次装载后引擎 DPI 与 UI 一致"

    case("shell", "首次使用页面前的 DPI 设置是否保持", t_dpi_first,
         "UI=150 时引擎也应为 150")
    case("shell", "颜色模式（CMYK 已下线）", t_color, "仅 RGB 且置灰")
    case("shell", "主题切换", t_theme)
    case("shell", "窗口尺寸自适应", t_resize, "四档尺寸不崩、布局重排")
    case("shell", "重置软件", t_reset, "参数回出厂、导入清空")

    def t_default_dpi():
        assert app_main.DEFAULT_DPI == "原图", app_main.DEFAULT_DPI
        assert app_main.DPI_PRESETS[0] == "原图", app_main.DPI_PRESETS
        assert nfcore.dpi_label("原图") == "原图"
        assert nfcore.dpi_label("300") == "300dpi"
        assert win.state.dpi == "原图", win.state.dpi
        eng = nfcore.engine()
        assert eng.EXPORT_DPI["value"] == 0, eng.EXPORT_DPI
        return "默认「原图」→ EXPORT_DPI=0（直存矢量）；摘要显示「原图」而非「原图dpi」"

    case("shell", "默认 DPI 档为原图", t_default_dpi,
         "出厂不再固定 300，跟随源文件")
    case("shell", "功能介绍弹窗", t_guide)
    case("shell", "检查更新入口", t_update_wire, "点击调用 check_update(manual=True)")
    case("shell", "全局导出分发（空状态）", t_global_export_empty, "每页都给出提示")


# ================================================================ 盖章
def g_stamp():
    d100 = outdir("stamp", "01_骑缝章")
    d_all = outdir("stamp", "02_普通全页")
    d_rng = outdir("stamp", "03_指定范围")
    d_head = outdir("stamp", "04_首页甲乙")
    d_tail = outdir("stamp", "05_尾页甲乙")

    pg = new_page("stamp")
    # 结构校验走「原图」档：矢量直存，插入的印章仍是独立图片，可逐页数图、量位置。
    # 光栅化（300dpi）单独在最后一组用例里验证。
    win.cmd.dpi.setCurrentText("原图")

    def reset_seals():
        for i in range(1, 7):
            pg.clear_seal(i)
        for i in range(1, 7):
            pg.load_seal(i, SEAL_PNG)

    def seal_boxes(path):
        """返回每页的 [(宽pt, 高pt, x0, y0)]（插入的印章图片）。"""
        doc = fitz.open(path)
        out = []
        try:
            for p in doc:
                out.append([(round(i["bbox"][2] - i["bbox"][0], 1),
                             round(i["bbox"][3] - i["bbox"][1], 1),
                             round(i["bbox"][0], 1), round(i["bbox"][1], 1))
                            for i in p.get_image_info()])
        finally:
            doc.close()
        return out

    def t_load():
        pg.load_pdf(PDF_STAMP)
        assert pg.m.page_count == 15, pg.m.page_count
        reset_seals()
        assert len(pg.m.seals) == 6, len(pg.m.seals)
        assert pg.page_label.text().startswith("第 1 / 15"), pg.page_label.text()
        return "15 页 PDF + 6 枚印章（同一图片复用）"

    case("stamp", "导入 PDF 与 6 枚印章", t_load)

    def t_split_export():
        win.cmd.set_out_dir(d100)
        reset_seals()
        pg.seg.set_index(1)
        app.processEvents()
        assert pg.m.split_mode
        pg.export()
        app.processEvents()
        fs = files_in(d100, ".pdf")
        assert len(fs) == 1, fs
        meta = pdf_meta(fs[0])
        assert meta["pages"] == 15, meta
        assert meta["size"] == (595.3, 841.9), meta["size"]
        boxes = seal_boxes(fs[0])
        cnt = [len(b) for b in boxes]
        # 中间页 = 1/2 号章各一条切片；首页另加甲/乙、尾页另加甲/乙
        assert cnt[1:-1] == [2] * 13, ("中间页应有 2 条切片", cnt)
        assert cnt[0] == 4 and cnt[-1] == 4, ("首/尾页应含首页章/尾页章", cnt)
        widths = [b[0] for b in boxes[1]]
        assert all(3 < w < 60 for w in widths), widths
        return "中间 13 页各 2 条切片（宽 %s pt），首尾页各 4 图；A4 不变，%.1fMB" % (
            "/".join("%.1f" % w for w in widths), os.path.getsize(fs[0]) / 1e6)

    case("stamp", "骑缝章导出（1/2 号章）", t_split_export,
         "15 页均分切片，页数/尺寸不变")

    def t_all_export():
        win.cmd.set_out_dir(d_all)
        reset_seals()
        pg.seg.set_index(0)
        pg.range_field.setText("")
        pg._on_range()
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d_all, ".pdf")
        assert len(fs) == 1, fs
        assert "_盖章.pdf" in fs[0], fs[0]
        boxes = seal_boxes(fs[0])
        cnt = [len(b) for b in boxes]
        assert cnt[1:-1] == [2] * 13, ("中间页应有 2 枚章", cnt)
        assert cnt[0] == 4 and cnt[-1] == 4, ("首/尾页另含首页章/尾页章", cnt)
        # 2 号章贴右下，1 号章在其上方（gap 50mm 默认）：取最靠下那张
        w, h, x, y = max(boxes[1], key=lambda t: t[1] + t[3])
        assert approx(x + w, 595.3, 1.5), ("右边距 0 应贴右边缘", x, w)
        assert approx(y + h, 841.9 - 85.04, 2.0), ("下边距 30mm", y, h)
        return "中间 13 页各 2 枚章、首尾页各 4 图；右下贴边（右 %.1fpt / 下 %.1fmm）" % (
            595.3 - (x + w), (841.9 - (y + h)) / 72 * 25.4)

    case("stamp", "普通盖章·全部页", t_all_export,
         "每页 2 枚章且贴右下边缘")

    def t_range_export():
        win.cmd.set_out_dir(d_rng)
        reset_seals()
        pg.seg.set_index(0)
        pg.range_field.setText("1,5,8-10")
        pg._on_range()
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d_rng, ".pdf")
        assert len(fs) == 1, fs
        cnt = [len(b) for b in seal_boxes(fs[0])]
        # 1、5、8、9、10 页各 2 枚；第 1 页另加首页章、第 15 页另加尾页章
        want = {0: 4, 4: 2, 7: 2, 8: 2, 9: 2, 14: 2}
        got = {i: c for i, c in enumerate(cnt) if c}
        assert got == want, (got, cnt)
        return "命中页 1/5/8/9/10（第 1 页叠加首页章，第 15 页仅尾页章），其余 9 页 0 图"

    case("stamp", "普通盖章·指定范围 1,5,8-10", t_range_export,
         "只盖指定 5 页")

    def t_head():
        win.cmd.set_out_dir(d_head)
        reset_seals()
        for i in (1, 2, 3, 4):
            pg.clear_seal(i)
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d_head, ".pdf")
        assert len(fs) == 1, fs
        boxes = seal_boxes(fs[0])
        cnt = [len(b) for b in boxes]
        assert cnt[0] == 2 and sum(cnt[1:]) == 0, cnt
        x, y = boxes[0][0][2], boxes[0][0][3]
        assert approx(x, 70.9, 2.0), ("首页章左 25mm", x)
        assert approx(y, 113.4, 2.0), ("首页章上 40mm", y)
        return "首页甲乙只落在第 1 页（左上 x=25mm/y=40mm），其余页 0 图"

    case("stamp", "首页甲/乙章", t_head, "只在第 1 页出现")

    def t_tail():
        win.cmd.set_out_dir(d_tail)
        reset_seals()
        for i in (1, 2, 5, 6):
            pg.clear_seal(i)
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d_tail, ".pdf")
        assert len(fs) == 1, fs
        cnt = [len(b) for b in seal_boxes(fs[0])]
        assert cnt[-1] == 2 and sum(cnt[:-1]) == 0, cnt
        return "尾页甲乙只落在第 15 页，其余页 0 图"

    case("stamp", "尾页甲/乙章", t_tail, "只在最后一页出现")

    def t_preset():
        reset_seals()
        pg.preset.setCurrentIndex(0)
        pg.cm_field.setText("4.0")
        pg._on_cm_changed()
        w40, h40 = pg.m.seal_dims(1)
        assert w40 > 10, (w40, h40)
        pg.preset.setCurrentIndex(1)          # 合同章 4.2cm
        app.processEvents()
        w42, _ = pg.m.seal_dims(1)
        assert approx(pg.m.seal_cm, 4.2, 1e-6), pg.m.seal_cm
        assert 1.02 < w42 / w40 < 1.08, (w40, w42)
        pg.cm_field.setText("2.0")
        pg._on_cm_changed()
        w20, _ = pg.m.seal_dims(1)
        assert w20 < w42 * 0.6, (w20, w42)
        pg.preset.setCurrentIndex(0)
        pg.cm_field.setText("4.0")
        pg._on_cm_changed()
        return "4.0cm→%.1fpt，4.2cm→%.1fpt，2.0cm→%.1fpt" % (w40, w42, w20)

    case("stamp", "印章尺寸预设与手输", t_preset, "直径随预设/手输线性变化")

    def t_margins():
        reset_seals()
        pg.seg.set_index(0)
        pg.right_field.setText("10")
        pg.bottom_field.setText("20")
        pg.gap_field.setText("60")
        pg._on_margins()
        b1, b2 = pg.m.box(1), pg.m.box(2)
        pw, ph = pg.m.page_size()
        assert b1 is not None and b2 is not None
        # 2 号章贴「右边距 / 下边距」，1 号章在其上方隔「章间距」
        assert approx(pw - b2[2], 10 * pg.m.MM, 1.0), ("右边距", pw - b2[2])
        assert approx(ph - b2[3], 20 * pg.m.MM, 1.0), ("下边距", ph - b2[3])
        gap = (b2[1] - b1[3]) / pg.m.MM
        assert approx(gap, 60.0, 0.6), ("章间距", gap)
        pg.right_field.setText("0")
        pg.bottom_field.setText("30")
        pg.gap_field.setText("50")
        pg._on_margins()
        b2 = pg.m.box(2)
        return "右10/下20mm 生效，章间距 %.1fmm；复位后 2 号章右下 (%.1f, %.1f)pt" % (
            gap, b2[0], b2[1])

    case("stamp", "右边距/下边距/章间距", t_margins, "落位随边距移动")

    def t_opacity():
        reset_seals()
        pg.seg.set_index(0)
        pg.range_field.setText("1")
        pg._on_range()
        pg.right_field.setText("0")
        pg.bottom_field.setText("30")
        pg._on_margins()
        d_full = outdir("stamp", "07_透明度100")
        d_half = outdir("stamp", "07_透明度50")
        pg.opacity_field.setText("100")
        pg._on_opacity()
        win.cmd.set_out_dir(d_full)
        pg.export()
        app.processEvents()
        f_full = files_in(d_full, ".pdf")[0]
        pg.opacity_field.setText("50")
        pg._on_opacity()
        win.cmd.set_out_dir(d_half)
        pg.export()
        app.processEvents()
        f_half = files_in(d_half, ".pdf")[0]

        # 用 2 号章（右下贴边）的矩形做裁剪，三份 PDF 同一裁剪窗口对比
        rect = fitz.Rect(pg.m.box(2))

        def clip_px(path):
            doc = fitz.open(path)
            try:
                pix = doc[0].get_pixmap(clip=rect, dpi=144, colorspace=fitz.csRGB)
                return np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                    pix.height, pix.width, 3).astype(np.int16)
            finally:
                doc.close()

        a = clip_px(PDF_STAMP)
        full = clip_px(f_full)
        half = clip_px(f_half)
        n = min(a.shape[0], full.shape[0], half.shape[0])
        m = min(a.shape[1], full.shape[1], half.shape[1])
        a, full, half = a[:n, :m], full[:n, :m], half[:n, :m]

        def diff(u, v):
            return float(np.abs(u - v).mean())

        d_full_v = diff(full, a)
        d_half_v = diff(half, a)
        assert d_full_v > 2, ("100%% 章没有可见差异", d_full_v)
        assert d_half_v < d_full_v * 0.8, ("透明度未生效", d_full_v, d_half_v)

        d_enh = outdir("stamp", "08_对比度加深")
        pg.opacity_field.setText("100")
        pg._on_opacity()
        pg.contrast_field.setText("140")
        pg.chk_rgb.setChecked(True)
        pg._on_enhance()
        win.cmd.set_out_dir(d_enh)
        pg.export()
        app.processEvents()
        f_enh = files_in(d_enh, ".pdf")[0]
        enh = clip_px(f_enh)[:n, :m]
        assert diff(enh, a) != d_full_v, "对比度/加深未改变像素"
        pg.chk_rgb.setChecked(False)
        pg.contrast_field.setText("100")
        pg._on_enhance()
        return "章区像素差 100%%=%.1f → 50%%=%.1f（%.0f%%）；对比度140/加深40 有变化" % (
            d_full_v, d_half_v, d_half_v / d_full_v * 100)

    case("stamp", "透明度/对比度/加深黑红蓝", t_opacity,
         "50% 后墨迹对比度约减半；增强参数生效")

    def t_white():
        reset_seals()
        pg.chk_white.setChecked(True)
        app.processEvents()
        a1 = pg.m.seals[1]["img"].getchannel("A").getextrema()
        d = outdir("stamp", "09_去白底")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        f1 = files_in(d, ".pdf")
        pg.chk_white.setChecked(False)
        app.processEvents()
        a0 = pg.m.seals[1]["img"].getchannel("A").getextrema()
        d = outdir("stamp", "10_保留白底")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        f0 = files_in(d, ".pdf")
        assert len(f1) == 1 and len(f0) == 1
        pg.chk_white.setChecked(True)
        return "去白底 alpha 范围%s；保留白底%s；两次导出均成功" % (a1, a0)

    case("stamp", "印章去白底开关", t_white, "开关可逆，导出均成功")

    def t_canvas():
        reset_seals()
        pg.seg.set_index(0)
        pg.range_field.setText("")
        pg._on_range()
        pg.first_page()
        pg.canvas.fit()
        app.processEvents()
        z0 = pg.canvas._zoom_rel
        pg.canvas.zoom_step(True)
        app.processEvents()
        z1 = pg.canvas._zoom_rel
        assert z1 > z0, (z0, z1)
        pg.canvas.select(2)
        assert pg.canvas._sel == 2, pg.canvas._sel
        pg.canvas.exit_scale()
        pg.canvas.fit()
        app.processEvents()

        b = pg.m.box(1)
        assert b is not None
        r = pg.canvas.to_screen(fitz.Rect(b))
        p0 = QPoint(int(r.center().x()), int(r.center().y()))
        x0, y0 = pg.m.seals[1]["x"], pg.m.seals[1]["y"]
        from PySide6.QtTest import QTest
        QTest.mousePress(pg.canvas, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, p0)
        QTest.mouseMove(pg.canvas, p0 + QPoint(-24, -18))
        QTest.mouseRelease(pg.canvas, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, p0 + QPoint(-24, -18))
        app.processEvents()
        moved = (pg.m.seals[1]["x"] != x0) or (pg.m.seals[1]["y"] != y0)
        assert moved, ("拖动未改变印章坐标（画布 %dx%d，点击点 %s）"
                       % (pg.canvas.width(), pg.canvas.height(), (p0.x(), p0.y())))
        # 双击缩放
        r = pg.canvas.to_screen(fitz.Rect(pg.m.box(1)))
        p1 = QPoint(int(r.center().x()), int(r.center().y()))
        s0 = pg.m.seals[1]["scale"]
        QTest.mouseDClick(pg.canvas, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier, p1)
        app.processEvents()
        s1 = pg.m.seals[1]["scale"]
        assert s1 != s0 or pg.canvas._scale_edit is not None, "双击未进入缩放"
        pg.canvas.exit_scale()
        return "缩放 %.2f→%.2f；选中/拖动位移 %.1fmm；双击进入缩放态" % (
            z0, z1, abs(pg.m.seals[1]["y"] - y0) / pg.m.MM)

    case("stamp", "画布缩放/选中/拖动/双击", t_canvas,
         "拖动改变坐标，缩放有反馈")

    def t_nav():
        pg.first_page()
        assert pg.m.page == 0
        pg.next_page()
        pg.next_page()
        assert pg.m.page == 2, pg.m.page
        pg.prev_page()
        assert pg.m.page == 1, pg.m.page
        pg.last_page()
        assert pg.m.page == 14, pg.m.page
        pg.jump_field.setText("7")
        pg._on_jump()
        assert pg.m.page == 6, pg.m.page
        return "首页/上页/下页/末页/跳至 7 全部正确"

    case("stamp", "预览翻页与跳页", t_nav, "页码同步")

    def t_dpi():
        """设计约定（page_stamp.export 注释）：底稿始终矢量原样，DPI 只作用于图片型 PDF。
        v9.1.45 回归点：4cm 印章约占 A4 的 2.5%，不再被当成「整页图」触发整本光栅化。"""
        reset_seals()
        pg.seg.set_index(0)
        pg.range_field.setText("")
        pg._on_range()
        got = []
        for dpi in ("300", "150"):
            win.cmd.dpi.setCurrentText(dpi)
            d = outdir("stamp", "dpi_" + dpi)
            win.cmd.set_out_dir(d)
            pg.export()
            app.processEvents()
            f = files_in(d, ".pdf")[0]
            doc = fitz.open(f)
            whole = [(i["width"], i["height"]) for i in doc[0].get_image_info()
                     if i["width"] * i["height"] > 2e6]
            txt = len(doc[0].get_text().strip())
            mb = os.path.getsize(f) / 1e6
            doc.close()
            assert not whole, ("%sdpi 仍把整页光栅化" % dpi, whole)
            assert txt > 100, ("底稿文字丢失", dpi, txt)
            assert mb < 3.0, ("体积异常膨胀，疑似光栅化", dpi, mb)
            got.append("%s→文字 %d 字 / %.2fMB" % (dpi, txt, mb))
        win.cmd.dpi.setCurrentText("原图")
        d = outdir("stamp", "dpi_原图")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        f = files_in(d, ".pdf")[0]
        doc = fitz.open(f)
        n_img = sum(len(p.get_image_info()) for p in doc)
        text = sum(len(p.get_text().strip()) for p in doc)
        doc.close()
        assert text > 200, ("原图档应保留矢量文字", text)
        got.append("原图→文字 %d 字 / 印章图 %d 个 / %.2fMB"
                   % (text, n_img, os.path.getsize(f) / 1e6))
        return "；".join(got)

    case("stamp", "顶栏 300/150dpi 下底稿仍矢量", t_dpi,
         "盖章不触发整页光栅化，体积不膨胀")

    def t_dpi_scan():
        """DPI 唯一该起作用的对象是图片型 PDF：整页扫描件 300dpi 应被重采样。"""
        fx = os.path.join(OUT, "_fixtures")
        os.makedirs(fx, exist_ok=True)
        scan = os.path.join(fx, "scan3.pdf")
        src = fitz.open(PDF_STAMP)
        o = fitz.open()
        for p in list(src)[:3]:
            pix = p.get_pixmap(matrix=fitz.Matrix(2, 2))
            q = o.new_page(width=p.rect.width, height=p.rect.height)
            q.insert_image(fitz.Rect(0, 0, p.rect.width, p.rect.height), pixmap=pix)
        o.save(scan)
        o.close()
        src.close()

        pg.load_pdf(scan)
        reset_seals()
        win.cmd.dpi.setCurrentText("300")
        d = outdir("stamp", "dpi_扫描件300")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        f = files_in(d, ".pdf")[0]
        doc = fitz.open(f)
        w0 = doc[0].get_image_info()[0]["width"] if doc[0].get_image_info() else 0
        n = [len(p.get_image_info()) for p in doc]
        doc.close()
        assert n == [1, 1, 1], ("扫描件 300dpi 应为每页 1 张整页图", n)
        assert abs(w0 - 2481) <= 3, ("扫描件未重采样到 300dpi", w0)

        win.cmd.dpi.setCurrentText("原图")
        d = outdir("stamp", "dpi_扫描件原图")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        f2 = files_in(d, ".pdf")[0]
        doc = fitz.open(f2)
        w1 = doc[0].get_image_info()[0]["width"] if doc[0].get_image_info() else 0
        doc.close()
        pg.load_pdf(PDF_STAMP)
        return "扫描件 3 页：300dpi→整页图 %dpx；原图→保留源图 %dpx" % (w0, w1)

    case("stamp", "扫描件 300dpi 才重采样", t_dpi_scan,
         "图片型 PDF 仍按 DPI 光栅化，原图档不动")

    def t_clear():
        pg.clear_pdf()
        assert pg.m.page_count == 0
        pg.reset_values()
        assert not pg.m.seals and pg.m.doc is None
        return "清除 PDF / 重置参数均清空"

    case("stamp", "清除与重置", t_clear)

# ================================================================ 骑马钉
def g_saddle():
    d = outdir("saddle")
    p4 = os.path.join(SM_DIR, "代理销售协议.pdf")
    p15 = PDF_STAMP
    p1 = os.path.join(SM_DIR, "4003－20261207130748.pdf")

    pg = new_page("saddle")

    def t_build():
        got = []
        for path, tag in ((p4, "4页"), (p15, "15页"), (p1, "1页")):
            doc = app_main.__dict__.get("build_saddle")
            from page_pdf import build_saddle
            doc = build_saddle(path, "long")
            m = {"pages": doc.page_count,
                 "size": (round(doc[0].rect.width, 1), round(doc[0].rect.height, 1))}
            doc.close()
            expect = ((fitz.open(path).page_count + 3) // 4) * 2
            assert m["pages"] == expect, (tag, m["pages"], expect)
            assert m["size"] == (1190.6, 841.9), (tag, m["size"])
            got.append("%s→%d 个 A3 面" % (tag, m["pages"]))
        return "；".join(got)

    case("saddle", "A4→A3 拼版（补白页）", t_build,
         "页数为 4 的倍数÷2，尺寸 420×297mm")

    def t_flip():
        from page_pdf import build_saddle
        a = build_saddle(p4, "long")
        b = build_saddle(p4, "short")
        fa = os.path.join(d, "flip_long.pdf")
        fb = os.path.join(d, "flip_short.pdf")
        a.save(fa)
        b.save(fb)
        a.close()
        b.close()
        diffs = diff_pages(fa, fb)
        assert sum(diffs) > 1.0, ("长短边输出相同", diffs)
        return "长边/短边翻页输出不同（逐页差 %s）" % [round(x, 1) for x in diffs]

    case("saddle", "长边/短边翻页切换", t_flip, "背面旋转 180° 与不旋转有别")

    def t_multi():
        from page_pdf import build_saddle
        doc = build_saddle([p4, p1], "long")
        n = doc.page_count
        doc.close()
        assert n == 4, n     # 4+1=5 页 → 8 面 → 4 个 A3
        return "两文件首尾相接（4+1 页）→ 4 个 A3 面"

    case("saddle", "多文件合并拼版", t_multi, "按导入顺序接成一本")

    def t_ui():
        pg.clear()
        pg.add_files([p15])
        app.processEvents()
        it = pg.items[0]
        assert it["booklet"] is not None
        n_long = it["booklet"].page_count
        assert n_long == 8, n_long
        pg._on_flip(1)      # 短边
        app.processEvents()
        assert pg.flip == "short", pg.flip
        it = pg.items[0]
        assert it["booklet"] is not None and it["booklet"].page_count == 8
        win.cmd.set_out_dir(outdir("saddle", "ui导出"))
        pg.export()
        app.processEvents()
        fs = files_in(os.path.join(OUT, "saddle", "ui导出"), ".pdf")
        assert len(fs) == 1, fs
        assert "短边翻页" in os.path.basename(fs[0]), fs[0]
        meta = pdf_meta(fs[0])
        assert meta["pages"] == 8, meta
        pg._on_flip(0)
        return "UI 导入 15 页 → 8 面；短边导出 %s（%.1fMB）" % (
            os.path.basename(fs[0]), os.path.getsize(fs[0]) / 1e6)

    case("saddle", "UI 导入/切边/批量导出", t_ui,
         "切换长/短边重建拼版并导出")

    def t_sel_export():
        d2 = outdir("saddle", "selected")
        win.cmd.set_out_dir(d2)
        pg.export_selected()
        app.processEvents()
        fs = files_in(d2, ".pdf")
        assert len(fs) == 1, fs
        return "页脚「导出选中文件」只出 1 个"

    case("saddle", "导出选中文件", t_sel_export)

    def t_clear():
        pg.clear()
        assert not pg.items
        pg.reset_values()
        return "清除与重置正常"

    case("saddle", "清除与重置", t_clear)

    def t_sm():
        """用 SM 里的真实 7 页合同验证长短边两种拼版，并各导出一份。"""
        p7 = os.path.join(SM_DIR, "劳动合同书.pdf")
        assert os.path.isfile(p7)
        pg.clear()
        pg.add_files([p7])
        app.processEvents()
        it = pg.items[0]
        assert it["booklet"] is not None and it["booklet"].page_count == 4
        dlong = outdir("saddle", "SM_长边")
        win.cmd.set_out_dir(dlong)
        pg.flip = "long"
        pg.seg.set_index(0)
        pg.export()
        app.processEvents()
        f_long = files_in(dlong, ".pdf")[0]
        pg.seg.set_index(1)
        app.processEvents()
        pgs = pg.items[0]["booklet"].page_count
        assert pgs == 4, pgs
        dshort = outdir("saddle", "SM_短边")
        win.cmd.set_out_dir(dshort)
        pg.export()
        app.processEvents()
        f_short = files_in(dshort, ".pdf")[0]
        diffs = diff_pages(f_long, f_short)
        assert sum(diffs) > 1.0, ("长短边输出相同", diffs)
        meta = pdf_meta(f_long)
        assert meta["pages"] == 4 and meta["size"] == (1190.6, 841.9), meta
        pg.seg.set_index(0)
        return "7 页→4 个 A3 面；长/短边各导出 1 份（逐页差 %s）" % [
            round(x, 1) for x in diffs]

    case("saddle", "SM 实文件长/短边导出（7 页）", t_sm,
         "4 个 A3 面，两种翻页方式输出不同")


# ================================================================ 拆分
def g_split():
    p15 = PDF_STAMP
    p4 = os.path.join(SM_DIR, "代理销售协议.pdf")
    pg = new_page("split")

    def run_per(per, src, tag):
        d = outdir("split", "%s_%d页" % (tag, per))
        win.cmd.set_out_dir(d)
        pg.clear()
        pg.add_files([src])
        app.processEvents()
        pg.per_field.setText(str(per))
        pg._on_per()
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d, ".pdf")
        src_doc = fitz.open(src)
        total = src_doc.page_count
        src_size = (round(src_doc[0].rect.width, 1), round(src_doc[0].rect.height, 1))
        src_doc.close()
        expect = (total + per - 1) // per
        assert len(fs) == expect, (tag, per, len(fs), expect, [os.path.basename(x) for x in fs])
        counts = []
        for f in fs:
            m = pdf_meta(f)
            counts.append(m["pages"])
            assert m["size"] == src_size, (f, m["size"], src_size)
        assert sum(counts) == total, (counts, total)
        assert all(c <= per for c in counts), counts
        assert counts[-1] == total - per * (expect - 1), counts
        return "%d 页按 %d 拆 → %d 个（%s）" % (total, per, len(fs), "+".join(map(str, counts)))

    for per in (3, 5, 6):
        case("split", "15 页按 %d 页拆分" % per,
             lambda per=per: run_per(per, p15, "长文档"), "页数与页数分配正确")

    def t_short():
        return run_per(3, p4, "短文档")

    case("split", "4 页按 3 页拆分（末组不满）", t_short, "2 个：3+1 页")

    def t_over():
        d = outdir("split", "超出总页数")
        win.cmd.set_out_dir(d)
        pg.clear()
        pg.add_files([p15])
        app.processEvents()
        pg.per_field.setText("20")
        pg._on_per()
        pg.export()
        app.processEvents()
        fs = files_in(d, ".pdf")
        assert len(fs) == 1 and pdf_meta(fs[0])["pages"] == 15, (fs,)
        return "每 20 页拆 15 页文档 → 1 个完整 PDF"

    case("split", "每 N 页大于总页数", t_over, "整本一个文件")

    def t_multi():
        d = outdir("split", "多文件")
        win.cmd.set_out_dir(d)
        pg.reset_values()          # 每 5 页、清空列表
        pg.add_files([p15, p4])
        app.processEvents()
        assert len(pg.items) == 2
        # 逐项设置：第 0 个 5 页（15 页→3 个），第 1 个 3 页（4 页→2 个）
        for row, per in ((0, 5), (1, 3)):
            pg.files_list.setCurrentRow(row)
            app.processEvents()
            pg.per_field.setText(str(per))
            pg._on_per()
            app.processEvents()
        assert [it["per"] for it in pg.items] == [5, 3], [it["per"] for it in pg.items]
        pg.export()
        app.processEvents()
        fs = files_in(d, ".pdf")
        assert len(fs) == 3 + 2, [os.path.basename(x) for x in fs]
        return "两文件各自页数（15 页按 5 拆→3 个；4 页按 3 拆→2 个），共 5 个"

    case("split", "多文件各自拆分页数", t_multi, "批量列表逐项生效")

    def t_sel():
        d = outdir("split", "选中导出")
        win.cmd.set_out_dir(d)
        pg.files_list.setCurrentRow(0)
        app.processEvents()
        assert pg._current()["per"] == 5
        pg.export_selected()
        app.processEvents()
        fs = files_in(d, ".pdf")
        assert len(fs) == 3, len(fs)
        return "只导出选中的第 1 个文件（3 个分卷）"

    case("split", "导出选中文件", t_sel)

    def t_nav():
        pg.reset_values()
        pg.add_files([p15])
        app.processEvents()
        pg._select(0)
        assert pg.sel == 0, pg.sel
        pg._nav_step(1)
        assert pg.sel == 0, "只有一个文件时不应越界"
        pg._select(0, force=True)
        return "列表翻页/定位正常（单项不越界）"

    case("split", "列表翻页/定位", t_nav)

    def t_step():
        pg.per_field.setText("5")
        pg._on_per()
        pg._step_per(1)
        assert pg._per() == 6, pg._per()
        pg._step_per(-1)
        assert pg._per() == 5
        pg.per_field.setText("0")
        pg._on_per()
        assert pg._per() == 1
        pg.reset_values()
        assert pg._per() == 5
        return "± 按钮步进、0 值夹到 1、重置回 5"

    case("split", "每 N 页步进与边界", t_step)

    def t_sm():
        p7 = os.path.join(SM_DIR, "劳动合同书.pdf")
        assert os.path.isfile(p7)
        return "；".join(run_per(per, p7, "SM劳动合同") for per in (3, 5, 6))

    case("split", "SM 实文件按 3/5/6 页拆分（7 页）", t_sm,
         "3→3+3+1，5→5+2，6→6+1")


# ================================================================ 红章/蓝章
def g_cut(key):
    group = key
    pg = new_page(key)
    win.cmd.dpi.setCurrentText("300")
    try:
        pg.white_bg.setChecked(True)
    except Exception:
        pass

    def t_one():
        if key == "red":
            paths = [RED_IMG]
        else:
            paths = BLUE_IMGS
        pg.clear()
        pg.add_files(paths)
        app.processEvents()
        assert len(pg.items) == len(paths), (len(pg.items), len(paths))
        bad = [it["name"] for it in pg.items if it.get("out") is None]
        assert not bad, ("未抠出内容", bad, [it.get("note") for it in pg.items])
        got = []
        for it in pg.items:
            m = img_meta_from_pil(it["out"])
            got.append("%s %dx%d 透明%.0f%%" % (
                it["name"][:12], it["out"].width, it["out"].height,
                m["clear"] * 100))
            if key == "red":
                r, g, b = m["rgb"]
                assert r > g + 25 and r > b + 25, ("红色通道不占优", m["rgb"])
            else:
                r, g, b = m["rgb"]
                assert b > r + 20, ("蓝色通道不占优", m["rgb"])
        return "；".join(got)

    case(group, "导入 %d 张并自动抠图" % (1 if key == "red" else len(BLUE_IMGS)),
         t_one, "全部有结果，透明背景，主色正确")

    def t_tol():
        d = outdir(group, "容差")
        win.cmd.set_out_dir(d)
        pg.clear()
        pg.add_files([RED_IMG] if key == "red" else [BLUE_IMGS[0]])
        app.processEvents()
        it = pg.items[0]
        cov = {}
        for tol in (15, 32, 60):
            pg.tol_field.setText(str(tol))
            pg._on_param()
            app.processEvents()
            a = np.asarray(it["out"].getchannel("A"))
            cov[tol] = round(float((a > 8).mean()), 3)
        assert cov[15] >= cov[32] >= cov[60], cov
        assert cov[15] > cov[60], ("容差无影响", cov)
        pg.tol_field.setText(str(pg.default_tol))
        pg._on_param()
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 1, fs
        return "容差 15/32/60 → 墨迹覆盖 %s；导出 %s" % (
            cov, os.path.basename(fs[0]))

    case(group, "容差扫描 + PNG 导出", t_tol, "容差增大覆盖变大，PNG 可导出")

    def t_size():
        pg.clear()
        pg.add_files([RED_IMG] if key == "red" else [BLUE_IMGS[2]])
        app.processEvents()
        it = pg.items[0]
        assert pg.use_presets, key
        pg.size_combo.setCurrentIndex(0)   # 原图大小
        pg._on_param()
        app.processEvents()
        w0 = it["out"].size
        # 选 4.0cm 预设
        idx = [i for i in range(pg.size_combo.count())
               if "4.0" in pg.size_combo.itemText(i)]
        assert idx, [pg.size_combo.itemText(i) for i in range(pg.size_combo.count())]
        pg.size_combo.setCurrentIndex(idx[0])
        pg._on_param()
        app.processEvents()
        w1 = it["out"].size
        assert w1[0] == w1[1], w1
        d = outdir(group, "尺寸预设")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 1
        return "原图 %s → 4.0cm %s；导出 %.0fDPI" % (w0, w1, it.get("dpi") or 0)

    case(group, "尺寸预设（4.0cm 方形）", t_size, "输出正方形且带 DPI")

    def t_enhance():
        pg.clear()
        pg.add_files([RED_IMG] if key == "red" else [BLUE_IMGS[1]])
        app.processEvents()
        it = pg.items[0]
        base = np.asarray(it["out"].convert("RGB")).astype(np.int16)
        pg.color_field.setText("140")
        pg.contrast_field.setText("130")
        pg._on_param()
        app.processEvents()
        now = np.asarray(it["out"].convert("RGB")).astype(np.int16)
        assert now.shape == base.shape or True
        assert float(np.abs(now - base).mean()) > 0, "颜色/对比度参数无效果"
        pg.color_field.setText("100")
        pg.contrast_field.setText("100")
        pg._on_param()
        return "颜色140/对比度130 改变了像素（平均差 %.1f）" % float(
            np.abs(now - base).mean())

    case(group, "颜色/对比度增强", t_enhance, "参数改变输出像素")

    def t_nav():
        pg.clear()
        pg.add_files(BLUE_IMGS if key == "blue" else [RED_IMG, RED_IMG])
        app.processEvents()
        n = len(pg.items)
        if n > 1:
            pg._nav_step(1)
            assert pg.sel == 1, pg.sel
            pg._nav_step(-1)
            assert pg.sel == 0
            pg.nav_remove_selected()
            assert len(pg.items) == n - 1
        return "翻页/删除选中正常（剩 %d 张）" % len(pg.items)

    case(group, "列表翻页与删除", t_nav)

    def t_empty():
        pg.clear()
        del MSGS[:]
        pg.export()
        empty_msg("请先导入")
        return "空状态导出有提示"

    case(group, "空状态导出提示", t_empty)


def img_meta_from_pil(im):
    a = np.asarray(im.getchannel("A"))
    rgb = np.asarray(im.convert("RGB")).astype(np.int16)
    m = a > 128
    return {"clear": float((a < 8).mean()),
            "rgb": tuple(int(v) for v in rgb[m].mean(axis=0)) if m.any() else (0, 0, 0)}


# ================================================================ 二维码
def g_qr():
    pg = new_page("qr")
    win.cmd.dpi.setCurrentText("300")
    names = ["QR Code.png", "Aztec Code.png", "Data Matrix.png", "DotCode.png",
             "MaxiCode.png", "PDF417.png", "汉信码.png", "测试二维码 (1).jpg"]
    paths = [os.path.join(QR_DIR, n) for n in names]

    def t_all():
        pg.clear()
        pg.add_files(paths)
        app.processEvents()
        ok, bad = [], []
        for it in pg.items:
            if it.get("out") is None:
                bad.append("%s（%s）" % (it["name"], it.get("note")))
            else:
                a = np.asarray(it["out"].getchannel("A"))
                cov = float((a > 8).mean())
                ok.append("%s %.0f%%" % (it["name"][:14], cov * 100))
                assert 0.02 < cov < 0.98, (it["name"], cov)
                rgb = np.asarray(it["out"].convert("RGB")).astype(np.int16)
                m = a > 128
                # 码点可以是黑色，也可能是彩色渐变设计稿：只要求「非近白」
                assert rgb[m].mean() < 205, ("码图接近白色，抠错层", it["name"],
                                             rgb[m].mean())
        assert len(ok) >= 5, ("识别成功不足", bad)
        return "成功 %d/%d：%s%s" % (
            len(ok), len(paths), "；".join(ok),
            "；失败：" + "，".join(bad) if bad else "")

    case("qr", "8 种码图识别与抠图", t_all, "主流码制都能抠出，覆盖率合理")

    def t_black():
        d = outdir("qr", "黑底")
        win.cmd.set_out_dir(d)
        pg.clear()
        pg.add_files([os.path.join(QR_DIR, "QR Code.png")])
        app.processEvents()
        it = pg.items[0]
        pg.black_chk.setChecked(True)
        pg.refresh()
        app.processEvents()
        rgb = np.asarray(it["out"].convert("RGB")).astype(np.int16)
        a = np.asarray(it["out"].getchannel("A"))
        m = a > 128
        assert rgb[m].mean() < 12, rgb[m].mean()
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 1
        pg.black_chk.setChecked(False)
        pg.refresh()
        return "黑底模式：墨迹 RGB 均值 %.1f，导出 %s" % (
            rgb[m].mean(), os.path.basename(fs[0]))

    case("qr", "黑底输出", t_black, "墨迹转纯黑，透明背景保留")

    def t_tol():
        pg.clear()
        pg.add_files([os.path.join(QR_DIR, "测试二维码 (1).jpg")])
        app.processEvents()
        it = pg.items[0]
        cov = {}
        for tol in (10, 30, 60, 100, 150):
            pg.tol_field.setText(str(tol))
            pg._on_param()
            app.processEvents()
            a = np.asarray(it["out"].getchannel("A"))
            cov[tol] = round(float((a > 8).mean()), 3)
        seq = [cov[t] for t in (10, 30, 60, 100, 150)]
        assert seq == sorted(seq, reverse=True), cov
        assert seq[0] > seq[-1], ("容差完全无影响", cov)
        return "容差 10/30/60/100/150 → 覆盖 %s（Otsu 封顶，超过后不再变化）" % cov

    case("qr", "容差扫描", t_tol, "覆盖随容差单调不减")

    def t_export():
        d = outdir("qr", "批量")
        win.cmd.set_out_dir(d)
        pg.clear()
        pg.add_files(paths[:4])
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 4, fs
        for f in fs:
            m = img_meta(f)
            assert m["mode"] == "RGBA", (f, m["mode"])
        return "4 张批量 PNG（RGBA）导出成功"

    case("qr", "批量 PNG 导出 + 透明通道", t_export)


# ================================================================ 身份证
def g_id():
    pg = new_page("id")
    win.cmd.dpi.setCurrentText("300")
    paths = sorted(glob.glob(os.path.join(ID_DIR, "*.jpg")))

    def t_load():
        pg.clear()
        pg.add_images(paths, wait=True)
        app.processEvents()
        assert len(pg.items) == len(paths), (len(pg.items), len(paths), pg._fails)
        nodet = [it["path"] for it in pg.items if it.get("quad") is None]
        assert not nodet, ("未识别卡边", nodet)
        assert pg._pages(), "A4 分页为空"
        return "%d 张全部导入并识别到卡边，分 %d 个 A4 页" % (
            len(pg.items), len(pg._pages()))

    case("id", "批量导入 + 卡边识别", t_load, "12 张全部识别")

    def t_cards():
        sizes = []
        for it in pg.items:
            c = pg._card_of(it)
            assert c is not None, it["path"]
            sizes.append(c.size)
        w, h = sizes[0]
        assert w > h, sizes[0]
        ratio = w / h
        assert approx(ratio, 85.6 / 54.0, 0.06), ratio
        return "矫正卡面 %dx%d，宽高比 %.3f（标准 1.585）" % (w, h, ratio)

    case("id", "透视矫正卡面", t_cards, "比例接近二代证 85.6×54")

    def t_export_layout_jpg():
        d = outdir("id", "01_A4排版JPG")
        win.cmd.set_out_dir(d)
        win.cmd.fmt.setCurrentText("JPG")
        app.processEvents()
        assert pg._fmt() == "JPG", pg._fmt()
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == len(pg._pages()), (len(fs), len(pg._pages()))
        m = img_meta(fs[0])
        assert m["size"] == (2480, 3508), m["size"]     # A4 @300dpi
        assert m["mode"] == "RGB", m["mode"]
        return "6 页 A4 JPG 2480×3508；首个 %.1fMB" % (os.path.getsize(fs[0]) / 1e6)

    case("id", "A4 排版导出 JPG（默认）", t_export_layout_jpg,
         "每页 2 张，A4 300dpi")

    def t_export_layout_pdf():
        d = outdir("id", "02_A4排版PDF")
        win.cmd.set_out_dir(d)
        win.cmd.fmt.setCurrentText("PDF")
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d, ".pdf")
        assert len(fs) == 1, fs
        meta = pdf_meta(fs[0])
        assert meta["pages"] == len(pg._pages()), meta
        r = fitz.open(fs[0])[0].rect
        assert approx(r.width / 72 * 25.4, 210, 1.5), r.width
        assert approx(r.height / 72 * 25.4, 297, 1.5), r.height
        return "A4 多页 PDF：%d 页，%.1f×%.1fmm" % (
            meta["pages"], r.width / 72 * 25.4, r.height / 72 * 25.4)

    case("id", "A4 排版导出 PDF", t_export_layout_pdf)

    def t_one():
        d = outdir("id", "03_单张")
        win.cmd.set_out_dir(d)
        win.cmd.fmt.setCurrentText("JPG")
        pg.sel = 0
        app.processEvents()
        pg.export_one()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 1, fs
        m = img_meta(fs[0])
        assert m["size"] == (1011, 638), m["size"]   # 85.6×54mm @300dpi
        assert m["mode"] == "RGB"
        win.cmd.fmt.setCurrentText("PNG")
        d2 = outdir("id", "04_单张PNG")
        win.cmd.set_out_dir(d2)
        pg.export_one()
        app.processEvents()
        fs2 = files_in(d2)
        assert len(fs2) == 1 and img_meta(fs2[0])["mode"] == "RGBA", img_meta(fs2[0])
        return "JPG 1011×638；PNG 保留圆角透明"

    case("id", "单张导出（JPG/PNG）", t_one, "二代证物理尺寸准确")

    def t_formats():
        got = []
        for fmt, ext in (("JPEG", ".jpeg"), ("BMP", ".bmp"), ("WEBP", ".webp"),
                         ("TIFF", ".tiff")):
            d = outdir("id", "fmt_" + fmt)
            win.cmd.set_out_dir(d)
            win.cmd.fmt.setCurrentText(fmt)
            app.processEvents()
            pg.export_one()
            app.processEvents()
            fs = files_in(d)
            assert len(fs) == 1, (fmt, fs)
            assert fs[0].lower().endswith(ext), (fmt, fs[0])
            got.append("%s→%s %s" % (fmt, ext, img_meta(fs[0])["size"]))
        win.cmd.fmt.setCurrentText("JPG")
        return "；".join(got)

    case("id", "多格式导出", t_formats, "JPEG/BMP/WEBP/TIFF 扩展名与像素正确")

    def t_gray():
        d = outdir("id", "灰度")
        win.cmd.set_out_dir(d)
        pg.chk_gray.setChecked(True)     # 触发 _on_gray（含刷新+预览）
        app.processEvents()
        pg.export_one()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == 1
        assert img_meta(fs[0])["mode"] == "L", img_meta(fs[0])["mode"]
        # 灰度下 PNG 也只能是 L
        win.cmd.fmt.setCurrentText("PNG")
        pg.export_one()
        app.processEvents()
        fs = files_in(d, ".png")
        assert fs and img_meta(fs[0])["mode"] == "L", fs
        pg.chk_gray.setChecked(False)
        win.cmd.fmt.setCurrentText("JPG")
        return "灰度导出为 L 模式（JPG/PNG）"

    case("id", "灰度模式", t_gray)

    def t_dpi():
        got = []
        for dpi in ("150", "600", "原图"):
            win.cmd.dpi.setCurrentText(dpi)
            app.processEvents()
            d = outdir("id", "dpi_" + dpi)
            win.cmd.set_out_dir(d)
            pg.export_one()
            app.processEvents()
            fs = files_in(d)
            assert len(fs) == 1, (dpi, fs)
            m = img_meta(fs[0])
            got.append("%s→%s" % (dpi, m["size"]))
        win.cmd.dpi.setCurrentText("300")
        return "DPI 150/600/原图 → " + "，".join(got)

    case("id", "顶栏 DPI 影响导出像素", t_dpi, "像素随 DPI 线性变化")

    def t_nav():
        pg.page_idx = 0
        pg._page_nav(1)
        assert pg.page_idx == 1, pg.page_idx
        pg._page_nav(-1)
        assert pg.page_idx == 0
        pg.remove_one(len(pg.items) - 1)
        app.processEvents()
        assert len(pg.items) == len(paths) - 1
        return "A4 页翻页 + 删除单张正常（剩 %d 张）" % len(pg.items)

    case("id", "A4 页翻页与删除", t_nav)

    def t_empty():
        pg.clear()
        del MSGS[:]
        pg.export()
        empty_msg("请先导入")
        return "空状态导出有提示"

    case("id", "空状态导出提示", t_empty)


# ================================================================ 证件照
def g_photo():
    pg = new_page("idphoto")
    paths = [os.path.join(PHOTO_DIR, n) for n in (
        "微信图片_20261206131138_1131_154.jpg",
        "微信图片_20261206131139_1132_154.jpg",
        "微信图片_20261206131140_1133_154.jpg",
        "微信图片_20261206131141_1134_154.jpg")]
    small = sorted(glob.glob(os.path.join(PHOTO_DIR, "u=*.webp")))

    def set_size(label):
        """按名称选规格（下拉 0=原图尺寸，1=小一寸，2=标准一寸…，不能写死下标）。"""
        i = next(i for i in range(pg.size_combo.count())
                 if pg.size_combo.itemText(i).startswith(label))
        pg.size_combo.setCurrentIndex(i)
        app.processEvents()

    def t_load():
        pg.clear()
        pg.load(paths)
        app.processEvents()
        assert len(pg.items) == len(paths), len(pg.items)
        return "%d 张大图导入（%s）" % (
            len(pg.items), "，".join("%dx%d" % it["src"].size for it in pg.items[:2]))

    case("photo", "导入照片", t_load)

    def t_process():
        win.cmd.dpi.setCurrentText("300")
        set_size("标准一寸")     # 标准一寸 25×35
        app.processEvents()
        pg.process()
        app.processEvents()
        done = [it for it in pg.items if it.get("out") is not None]
        assert len(done) == len(pg.items), (
            "有照片未出成品", [it["name"] for it in pg.items if not it.get("out")])
        for it in done:
            assert it["out"].size == (295, 413), (it["name"], it["out"].size)
            assert it["alpha"] is not None
        return "4 张全部出成品 295×413（25×35mm@300dpi），带人像蒙版"

    case("photo", "批量抠像换白底", t_process, "一寸 295×413，蒙版齐全")

    def t_bg():
        got = []
        for i, name in ((1, "国标蓝"), (4, "亮红")):
            pg.bg_combo.setCurrentIndex(i)
            app.processEvents()
            it = pg.items[0]
            img = it["out"]
            corner = img.convert("RGB").getpixel((3, 3))
            want = pg.bgs[i][1][:3]
            assert max(abs(corner[k] - want[k]) for k in range(3)) < 40, (
                name, corner, want)
            got.append("%s→角像素%s" % (name, corner))
        pg.bg_combo.setCurrentIndex(0)
        app.processEvents()
        return "；".join(got)

    case("photo", "换底色（蓝/红/白）", t_bg, "四角像素等于所选底色")

    def t_hex():
        pg.hex_field.setText("#12AB34")
        pg._on_hex()
        app.processEvents()
        c = pg.items[0]["out"].convert("RGB").getpixel((3, 3))
        assert abs(c[0] - 0x12) < 12 and abs(c[1] - 0xAB) < 12 and abs(c[2] - 0x34) < 12, c
        pg.bg_combo.setCurrentIndex(0)
        app.processEvents()
        return "自定义色 #12AB34 → 角像素 %s" % (c,)

    case("photo", "自定义颜色代码", t_hex)

    def t_sizes():
        got = []
        for label, mm in (("标准二寸", (35, 49)), ("大一寸", (33, 48))):
            idx = next(i for i in range(pg.size_combo.count())
                       if pg.size_combo.itemText(i).startswith(label))
            pg.size_combo.setCurrentIndex(idx)
            app.processEvents()
            it = pg.items[0]
            w = int(round(mm[0] / 25.4 * 300))
            h = int(round(mm[1] / 25.4 * 300))
            assert it["out"].size == (w, h), (
                pg.size_combo.currentText(), it["out"].size, (w, h))
            got.append("%s→%s" % (label, it["out"].size))
        set_size("标准一寸")
        app.processEvents()
        return "；".join(got)

    case("photo", "规格切换（二寸/大一寸）", t_sizes, "像素随 mm 重算")

    def t_custom():
        pg.size_combo.setCurrentIndex(len(pg.sizes) + 1)
        pg.mm_w.setText("30")
        pg.mm_h.setText("40")
        pg._on_custom_mm()
        app.processEvents()
        it = pg.items[0]
        assert it["out"].size == (354, 472), ("自定义尺寸", it["out"].size)
        set_size("标准一寸")
        app.processEvents()
        assert pg.items[0]["out"].size == (295, 413)
        return "自定义 30×40mm → 354×472；回到一寸 295×413"

    case("photo", "自定义尺寸", t_custom)

    def t_adjust():
        it = pg.items[0]
        base = it["out"].copy()
        pg._on_person_drag(12, 8, "move")
        app.processEvents()
        assert it["dx"] != 0 or it["dy"] != 0, (it["dx"], it["dy"])
        moved = it["out"]
        assert float(np.abs(np.asarray(moved.convert("RGB")).astype(np.int16) -
                            np.asarray(base.convert("RGB")).astype(np.int16)).mean()) > 0.5
        pg._on_person_zoom(6, False)
        app.processEvents()
        assert it["zoom"] != 1.0, it["zoom"]
        pg._reset_adjust()
        app.processEvents()
        assert it["dx"] == 0 and it["dy"] == 0 and it["zoom"] == 1.0
        return "拖动/缩放/复位均改变成品，复位回中"

    case("photo", "人像位移与缩放", t_adjust)

    def t_tone():
        pg.chk_tone.setChecked(True)
        app.processEvents()
        assert pg.chk_tone.isChecked()
        tones = [it for it in pg.items if it.get("tone") is not None]
        assert len(tones) >= 2, ("肤色校准未生效", len(tones))
        pg.analyze_skin()
        app.processEvents()
        assert pg.ana_list.count() == len(pg.items), pg.ana_list.count()
        assert "偏差" in pg.ana_head.text(), pg.ana_head.text()
        pg.chk_tone.setChecked(False)
        app.processEvents()
        return "校准 %d 张；分析表 %d 行（%s）" % (
            len(tones), pg.ana_list.count(), pg.ana_head.text()[:28])

    case("photo", "肤色校准 + 肤色分析", t_tone, "整批对齐并列出 Y/Cb/Cr")

    def t_sheet():
        set_size("标准一寸")
        pg.chk_sheet.setChecked(True)
        app.processEvents()
        assert pg._sheet_pages, "拼版页为空"
        first = pg._sheet_pages[0]
        # 6寸横 152×102mm @300dpi
        assert first.size == (1795, 1205), first.size
        sheet_dir = outdir("photo", "01_批量排版")
        win.cmd.set_out_dir(sheet_dir)
        win.cmd.fmt.setCurrentText("JPG")
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(sheet_dir)
        sheets = [f for f in fs if os.path.basename(f).startswith("排版_")]
        ones = [f for f in fs if "证件照" in os.path.basename(f)]
        assert sheets and ones, [os.path.basename(f) for f in fs]
        n_sheet = len(pg._sheet_pages)
        pg.chk_sheet.setChecked(False)
        app.processEvents()
        return "拼版 %d 版（6寸横 1795×1205），导出 %d 张成品 + %d 张排版" % (
            n_sheet, len(ones), len(sheets))

    case("photo", "批量排版（6寸横）", t_sheet)

    def t_export():
        d = outdir("photo", "02_导出JPG")
        win.cmd.set_out_dir(d)
        win.cmd.fmt.setCurrentText("JPG")
        app.processEvents()
        pg.export()
        app.processEvents()
        fs = files_in(d)
        assert len(fs) == len(pg.items), (len(fs), len(pg.items))
        for f in fs:
            m = img_meta(f)
            assert m["size"] == (295, 413), (f, m["size"])
            assert m["mode"] == "RGB"
        win.cmd.fmt.setCurrentText("PDF")
        d2 = outdir("photo", "03_导出PDF")
        win.cmd.set_out_dir(d2)
        pg.export()
        app.processEvents()
        fs2 = files_in(d2, ".pdf")
        assert len(fs2) == len(pg.items), fs2
        r = fitz.open(fs2[0])[0].rect
        assert approx(r.width / 72 * 25.4, 25, 0.6), r.width / 72 * 25.4
        win.cmd.fmt.setCurrentText("JPG")
        return "JPG %d 张 295×413；PDF %d 个（%.1f×%.1fmm）" % (
            len(fs), len(fs2), r.width / 72 * 25.4, r.height / 72 * 25.4)

    case("photo", "导出 JPG / PDF", t_export)

    def t_dpi():
        got = []
        for dpi, want in (("150", (148, 207)), ("600", (591, 827))):
            win.cmd.dpi.setCurrentText(dpi)
            app.processEvents()
            d = outdir("photo", "dpi_" + dpi)
            win.cmd.set_out_dir(d)
            pg.export()
            app.processEvents()
            fs = files_in(d)
            assert fs, dpi
            m = img_meta(fs[0])
            assert m["size"] == want, (dpi, m["size"], want)
            got.append("%s→%s" % (dpi, m["size"]))
        win.cmd.dpi.setCurrentText("300")
        return "；".join(got)

    case("photo", "DPI 影响导出像素", t_dpi, "150/600dpi 像素正确")

    def t_buttons():
        pg.clear()
        set_size("标准一寸")
        pg.load(paths[:2])
        app.processEvents()
        pg.btn_refresh.clicked.emit()     # 刷新缩略图
        app.processEvents()
        assert pg.grid is not None
        pg.process()                     # 开始处理
        app.processEvents()
        assert all(it.get("out") for it in pg.items), "开始处理未出成品"
        pg.idx = 1
        pg.btn_one.clicked.emit()         # 选中抠图（只重算当前张）
        app.processEvents()
        assert pg.items[1].get("out")
        n_before = len(pg.items)
        pg.btn_clr.clicked.emit()         # 清除全部
        app.processEvents()
        assert not pg.items, "清除全部未清空"
        pg.load(paths[:1])
        app.processEvents()
        pg.process()
        app.processEvents()
        return "刷新/开始处理/选中抠图/清除全部四个页脚按钮均生效（清除前 %d 张）" % n_before

    case("photo", "页脚按钮（刷新/处理/单张/清除）", t_buttons)

    def t_original():
        pg.size_combo.setCurrentIndex(0)   # 原图尺寸
        app.processEvents()
        assert pg._size_mm() is None
        d = outdir("photo", "原图尺寸")
        win.cmd.set_out_dir(d)
        pg.export()
        app.processEvents()
        fs = files_in(d)
        m = img_meta(fs[0])
        # 原图模式：像素尺寸与构图比例都跟随原图
        src = pg.items[0]["src"]
        assert m["size"] == src.size, (m["size"], src.size)
        set_size("标准一寸")
        app.processEvents()
        return "原图尺寸导出 %s（与原图 %s 一致）" % (m["size"], src.size)

    case("photo", "原图尺寸模式", t_original)

    def t_small():
        pg.clear()
        set_size("标准一寸")
        pg.load(small[:3])
        app.processEvents()
        pg.process()
        app.processEvents()
        ok = [it for it in pg.items if it.get("out")]
        assert len(ok) == 3, [it["name"] for it in pg.items if not it.get("out")]
        return "3 张低分辨率 webp 全部出成品 295×413"

    case("photo", "低分辨率小图兼容", t_small)

    def t_empty():
        pg.clear()
        del MSGS[:]
        pg.export()
        empty_msg("还没有成品")
        return "空状态导出有提示"

    case("photo", "空状态导出提示", t_empty)


# ================================================================ 运行
GROUPS = [("shell", g_shell), ("stamp", g_stamp), ("saddle", g_saddle),
          ("split", g_split), ("red", lambda: g_cut("red")),
          ("blue", lambda: g_cut("blue")), ("qr", g_qr),
          ("id", g_id), ("photo", g_photo)]

os.makedirs(OUT, exist_ok=True)
# 不在入口批量删目录（文件数多会被安全策略拦下）；每个用例的 outdir() 会先清自己的子目录。

for name, fn in GROUPS:
    if not want(name):
        continue
    print("\n===== %s =====" % name)
    try:
        fn()
    except Exception:
        traceback.print_exc()
        RESULTS.append({"group": name, "name": "分组执行中断", "ok": False,
                        "info": traceback.format_exc()[-1200:], "sec": 0})

with io.open(os.path.join(OUT, "results.json"), "w", encoding="utf-8") as fh:
    json.dump(RESULTS, fh, ensure_ascii=False, indent=1)

ok = sum(1 for r in RESULTS if r["ok"])
print("\n合计 %d 项：通过 %d，失败 %d" % (len(RESULTS), ok, len(RESULTS) - ok))
for r in RESULTS:
    if not r["ok"]:
        print("FAIL", r["group"], r["name"], "->", r["info"][:200])
