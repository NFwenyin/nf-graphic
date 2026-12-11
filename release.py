# -*- coding: utf-8 -*-
"""NF Studio 发布工具：按改动面决定增量还是全量，生成清单并打包。

用法（在 v9 目录下）：
    python release.py build              只打包，产出到 out_release/[版本]/
    python release.py build --full       强制全量（换依赖/换模型时）
    python release.py push               build + 推 GitHub Release
    python release.py manifest          只看当前指纹，不出包

核心判断：
    _internal 指纹变了 → 只能全量（exe 与新依赖错配必崩，文档 16.7(1)）
    _internal 指纹没变 → 可以只发包里的 exe（约 7MB）
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PKG_DIR = r"E:\NF Graphic\preview_9.1.44"          # 已打包好的 onedir 交付目录（9.1.44 重构版）
OUT_DIR = os.path.join(HERE, "out_release")
STATE = os.path.join(HERE, "release_state.json")   # 记录上一版指纹，用于判断能否增量
TOKEN_FILE = r"E:\NF Graphic\.token"

OWNER, REPO = "NFwenyin", "nf-graphic"
SETUP_ASSET = "NF-Graphic-Setup.exe"    # 固定别名：v8 更新器只认这个名字
INSTALLER_DIR = os.path.join(HERE, "out_installer")
API = "https://api.github.com/repos/%s/%s" % (OWNER, REPO)


# ---------------------------------------------------------------- 版本
def read_version() -> str:
    with open(os.path.join(HERE, "updater.py"), encoding="utf-8") as fh:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', fh.read())
    return m.group(1) if m else "0.0.0"


def token() -> str:
    with open(TOKEN_FILE, encoding="utf-8") as fh:
        return fh.read().strip()


# ---------------------------------------------------------------- 指纹
def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def internal_fingerprint(pkg: str) -> str:
    """_internal 的「路径 + 大小」指纹。

    不读内容：1.6GB 全量哈希要十几秒，而依赖/模型只要被替换，大小必然变化。
    """
    h = hashlib.sha256()
    base = os.path.join(pkg, "_internal")
    n = 0
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for name in sorted(filenames):
            p = os.path.join(dirpath, name)
            rel = os.path.relpath(p, base).replace("\\", "/")
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            h.update(("%s:%d\n" % (rel, sz)).encode("utf-8"))
            n += 1
    return h.hexdigest(), n


def find_setup(ver: str):
    """在 out_installer 下找本次版本的 Inno 安装包（ISCC 的产物）。"""
    if not os.path.isdir(INSTALLER_DIR):
        return None
    cands = [os.path.join(INSTALLER_DIR, n) for n in os.listdir(INSTALLER_DIR)
             if n.lower().endswith(".exe") and ver in n]
    if not cands:
        return None
    return max(cands, key=os.path.getmtime)


def load_state() -> dict:
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_state(d: dict):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 打包
def build(force_full: bool = False) -> dict:
    ver = read_version()
    exe = os.path.join(PKG_DIR, "NF Graphic.exe")
    if not os.path.isfile(exe):
        raise SystemExit("找不到已打包的 exe：%s\n请先跑 PyInstaller。" % exe)

    fp, nfiles = internal_fingerprint(PKG_DIR)
    st = load_state()
    prev_fp = st.get("internal_fingerprint", "")
    prev_ver = st.get("version", "")

    # 判定通道
    if force_full or not prev_fp:
        mode = "full"
        why = "首次发布或强制全量" if force_full else "首次发布，无上一版指纹"
    elif fp != prev_fp:
        mode = "full"
        why = "_internal 有变化（换依赖或换模型），必须全量"
    elif ver == prev_ver:
        raise SystemExit("版本号没变（%s）。要发新版请先改 updater.py 的 APP_VERSION。" % ver)
    else:
        mode = "patch"
        why = "_internal 未变，只发 exe 增量"

    out = os.path.join(OUT_DIR, ver)
    os.makedirs(out, exist_ok=True)
    exe_size = os.path.getsize(exe)
    exe_sha = _sha(exe)

    # 补丁包：只放 exe
    patch_name = "NFGraphic-Patch-%s.zip" % ver
    patch_path = os.path.join(out, patch_name)
    with zipfile.ZipFile(patch_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(exe, os.path.basename(exe))
    patch_size = os.path.getsize(patch_path)

    man = {
        "version": ver,
        "base_version": prev_ver,
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "reason": why,
        "exe": os.path.basename(exe),
        "exe_sha256": exe_sha,
        "exe_size": exe_size,
        "internal_fingerprint": fp[:16],
        "internal_files": nfiles,
        # 补丁只在「_internal 未变」时才提供：依赖变了还只换 exe，
        # 会出现 exe 与新依赖错配（见更新方案文档 16.7(1)）。
        # 全量通道一律不给补丁，更新器会自然走安装包。
        "patch": ({"name": patch_name, "size": patch_size, "sha256": _sha(patch_path)}
                  if mode == "patch" else None),
        "installer": None,
        # Inno 安装包（v8 老用户的升级入口，资产名固定 NF-Graphic-Setup.exe）
        "setup": None,
    }

    # 安装包每次都要带：跨版本 / 指纹变化 / v8 老用户都靠它，
    # 只有补丁时才不用下它。缺了它，非 base_version 的用户就无法自动更新。
    setup = find_setup(ver)

    # 全量 zip 只是「安装包没编出来」时的兜底分发包。
    # 更新器优先走 Inno 安装包（setup），有安装包时再传一份 1GB+ 的 zip
    # 纯属浪费带宽，还会让 Release 页多一个没人下的资产。
    if mode == "full" and setup is None:
        full_zip = os.path.join(out, "NFGraphic-Full-%s.zip" % ver)
        print("打包全量包（约 1.1GB，1-2 分钟）…")
        t = time.time()
        with zipfile.ZipFile(full_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for dirpath, dirnames, filenames in os.walk(PKG_DIR):
                dirnames.sort()
                for name in sorted(filenames):
                    p = os.path.join(dirpath, name)
                    rel = os.path.relpath(p, PKG_DIR).replace("\\", "/")
                    z.write(p, rel)
        print("  完成 %.1f MB  %.0fs" % (os.path.getsize(full_zip) / 1048576,
                                       time.time() - t))
        man["installer"] = {"name": os.path.basename(full_zip),
                            "size": os.path.getsize(full_zip),
                            "sha256": _sha(full_zip)}

    if setup:
        man["setup"] = {"name": SETUP_ASSET,
                        "size": os.path.getsize(setup),
                        "sha256": _sha(setup),
                        "path": setup}
    else:
        print("  !! 未找到 %s 的安装包，跨版本用户将无法自动更新" % ver)
        print("     请先编译：ISCC.exe \"NF Graphic v9.1.42 安装脚本.iss\"")

    man_path = os.path.join(out, "NFGraphic-Manifest.json")
    with open(man_path, "w", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)

    save_state({"version": ver, "internal_fingerprint": fp})

    print("\n=== v%s 发布包 ===" % ver)
    print("通道    %s（%s）" % (mode, why))
    print("exe     %.2f MB  sha=%s…" % (exe_size / 1048576, exe_sha[:16]))
    if man.get("patch"):
        print("补丁    %s  %.2f MB" % (patch_name, patch_size / 1048576))
    else:
        print("补丁    无（依赖级更新，直发安装包）")
    if man["installer"]:
        print("全量    %s  %.1f MB" % (man["installer"]["name"],
                                      man["installer"]["size"] / 1048576))
    if man.get("setup"):
        print("安装包  %s  %.1f MB（v8 老用户升级入口）"
              % (SETUP_ASSET, man["setup"]["size"] / 1048576))
    print("清单    %s" % os.path.basename(man_path))
    print("目录    %s" % out)
    return {"manifest": man, "dir": out, "mode": mode}


# ---------------------------------------------------------------- 推送
def _gh(method: str, url: str, data=None, raw=None):
    import urllib.request
    body = None
    headers = {"Authorization": "Bearer %s" % token(),
               "Accept": "application/vnd.github+json",
               "User-Agent": "NFStudio-Release"}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        body = raw
        headers["Content-Type"] = "application/octet-stream"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            txt = r.read().decode("utf-8", "replace")
            return json.loads(txt) if txt.strip().startswith(("{", "[")) else {}
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        raise SystemExit("GitHub %s %s -> %s\n%s" % (method, url, e.code, msg[:500]))


def upload_asset(upload_url: str, path: str, name: str = None):
    """上传单个资产。name 可强制指定资产名。

    为什么用 curl 而不是 urllib：565MB 的安装包走 urllib 时，
    http.client 在写 socket 阶段会超时（代理环境尤其明显），
    且一次性读进内存开销大。curl 原生流式发送 + 自动重试，稳得多。

    name 必传的原因：GitHub 会把中文/空格规范化成点号
    （"NF Graphic v9.0.5 安装版.exe" → "NF.Graphic.v9.0.5.exe"），
    v8 更新器按 NF-Graphic-Setup.exe 找资产，必须显式指定别名。
    """
    name = name or os.path.basename(path)
    url = upload_url.split("{")[0] + "?name=" + urllib.parse.quote(name)
    cmd = ["curl", "-sS", "--fail", "--retry", "3", "--retry-delay", "2",
           "-X", "POST",
           "-H", "Authorization: Bearer %s" % token(),
           "-H", "Content-Type: application/octet-stream",
           "-H", "User-Agent: NFStudio-Release",
           "--data-binary", "@" + path,
           "-w", "\n%{http_code}",
           url]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=3600)
    except subprocess.TimeoutExpired:
        raise SystemExit("上传超时（>60 分钟）：%s" % name)
    body = (out.stdout or "").strip()
    code = body.rsplit("\n", 1)[-1].strip() if body else ""
    if out.returncode != 0 or code not in ("200", "201"):
        raise SystemExit("上传失败 %s（curl=%s http=%s）\n%s\n%s"
                         % (name, out.returncode, code,
                            (out.stderr or "")[:300], body[:300]))
    return True


def push(rel: dict):
    ver = rel["manifest"]["version"]
    out = rel["dir"]
    tag = "v%s" % ver
    print("\n=== 推送 %s ===" % tag)

    # 1. 建 Release（已存在则复用）
    try:
        r = _gh("GET", "%s/releases/tags/%s" % (API, tag))
        print("Release %s 已存在，复用" % tag)
    except SystemExit:
        r = _gh("POST", "%s/releases" % API, {
            "tag_name": tag,
            "name": "NF Studio v%s" % ver,
            "body": rel["manifest"]["reason"],
            "draft": False,
            "prerelease": False,
        })
        print("Release %s 已创建" % tag)

    existing = {a["name"]: a["id"] for a in r.get("assets") or []}

    # 2. 上传资产（同名先删）
    files = [os.path.join(out, "NFGraphic-Manifest.json")]
    if rel["manifest"].get("patch"):
        files.append(os.path.join(out, rel["manifest"]["patch"]["name"]))
    if rel["manifest"].get("installer"):
        files.append(os.path.join(out, rel["manifest"]["installer"]["name"]))
    # 安装包以固定别名上传：v8 更新器按 NF-Graphic-Setup.exe 找资产
    setup_pairs = []
    if rel["manifest"].get("setup"):
        setup_pairs.append((rel["manifest"]["setup"]["path"], SETUP_ASSET))
    for p, forced in [(f, None) for f in files] + setup_pairs:
        nm = forced or os.path.basename(p)
        if nm in existing:
            _gh("DELETE", "%s/releases/assets/%d" % (API, existing[nm]))
            print("  旧资产 %s 已删除" % nm)
        print("  上传 %s (%.2f MB)…" % (nm, os.path.getsize(p) / 1048576))
        upload_asset(r["upload_url"], p, nm)
        print("    完成")

    print("\n发布完成：https://github.com/%s/%s/releases/tag/%s" % (OWNER, REPO, tag))


# ---------------------------------------------------------------- CLI
if __name__ == "__main__":
    import urllib.parse  # noqa: F401  (upload_asset 里用到)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "manifest":
        fp, n = internal_fingerprint(PKG_DIR)
        st = load_state()
        print("当前指纹  %s… (%d 个文件)" % (fp[:16], n))
        print("上一版    %s… (v%s)" % ((st.get("internal_fingerprint") or "无")[:16],
                                     st.get("version") or "-"))
        print("判定      %s" % ("可增量" if fp == st.get("internal_fingerprint")
                              else "需全量"))
    elif cmd == "build":
        build(force_full="--full" in sys.argv)
    elif cmd == "push":
        push(build(force_full="--full" in sys.argv))
    else:
        print(__doc__)
