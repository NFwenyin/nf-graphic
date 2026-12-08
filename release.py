"""
NF Graphic 一键发布脚本（完整安装包版）

流程：升版本 → PyInstaller 打包 → Inno 安装包 → 创建 GitHub Release → 上传完整安装包
      → 推送仓库英文名文件（源码 / spec / iss / 图标 / README / 本脚本）

用法（在 E:\\NF Graphic 目录下）：
    python release.py                # 补丁位 +1（7.0.0 -> 7.0.1），打包并发布
    python release.py --part minor   # 次版本 +1（7.0.0 -> 7.1.0）
    python release.py --no-bump      # 版本号不变，重新打包发布
    python release.py --no-build     # 跳过打包，用现有安装包发布
    python release.py --check        # 只检查源码与安装包是否同步，不打包不发版

硬规则：源码有改动就必须重新打包。安装包时间早于源码时，--no-build 会被直接拒绝。

Token（classic，勾选 repo 权限）保存在本目录 .token，也可用环境变量 GITHUB_TOKEN 覆盖。
"""

import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE_GLOB = "NF Graphic v* 源码.py"
SOURCE = None  # 启动时由 pick_source() 解析，始终跟随安装包版本号
TOKEN_FILE = ROOT / ".token"
OWNER, REPO = "NFwenyin", "nf-graphic"
ASSET = "NF-Graphic-Setup.exe"
ISCC = r"C:\Program Files\Inno Setup 7\ISCC.exe"
API = "https://api.github.com"


def die(msg):
    print("错误：" + msg)
    sys.exit(1)


def ver_key(p):
    """按版本号数值排序，避免 v7.0.10 排到 v7.0.9 前面。"""
    m = re.search(r"v(\d+)\.(\d+)\.(\d+)", p.name)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def pick_source():
    """源码名跟随安装包：NF Graphic v<版本> 源码.py，取版本号最大的一份。"""
    cands = sorted(ROOT.glob(SOURCE_GLOB), key=ver_key)
    if not cands:
        die("未找到源码文件：" + SOURCE_GLOB)
    return cands[-1]


def source():
    """当前源码路径（首次调用时解析并缓存）。"""
    global SOURCE
    if SOURCE is None:
        SOURCE = pick_source()
    return SOURCE


def token():
    t = os.environ.get("GITHUB_TOKEN", "").strip()
    if not t and TOKEN_FILE.exists():
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not t:
        die("缺少 GitHub Token（写入 .token 或设置 GITHUB_TOKEN）")
    return t


def app_version():
    m = re.search(r'^APP_VERSION = "([^"]+)"', source().read_text(encoding="utf-8"), re.M)
    if not m:
        die("源码中未找到 APP_VERSION")
    return m.group(1)


def bump(ver, part):
    a, b, c = (list(map(int, ver.split("."))) + [0, 0])[:3]
    if part == "major":
        a, b, c = a + 1, 0, 0
    elif part == "minor":
        b, c = b + 1, 0
    else:
        c += 1
    return "%d.%d.%d" % (a, b, c)


def api(method, url, data=None, ctype="application/json"):
    h = {"Authorization": "Bearer " + token(),
         "Accept": "application/vnd.github+json", "User-Agent": "nf-release"}
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        h["Content-Type"] = ctype
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            raw = r.read()
            return r.status, (json.loads(raw.decode()) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def put_file(repo_name, local_name, msg):
    st, d = api("GET", f"{API}/repos/{OWNER}/{REPO}/contents/{urllib.parse.quote(repo_name)}")
    data = {"message": msg,
            "content": base64.b64encode((ROOT / local_name).read_bytes()).decode()}
    if st == 200:
        data["sha"] = d["sha"]
    st, _ = api("PUT", f"{API}/repos/{OWNER}/{REPO}/contents/{urllib.parse.quote(repo_name)}", data)
    print(("OK  " if st in (200, 201) else "ERR "), repo_name, st)


def main():
    global SOURCE
    args = sys.argv[1:]
    SOURCE = source()
    ver = app_version()
    if "--check" in args:
        # 只检查源码与安装包是否同步，不打包、不发版
        setup = ROOT / f"NF Graphic v{ver} 安装版.exe"
        if not setup.exists():
            print("未打包：%s 不存在" % setup.name)
            sys.exit(1)
        if setup.stat().st_mtime < SOURCE.stat().st_mtime:
            print("已过期：%s 早于 %s，必须重新打包" % (setup.name, SOURCE.name))
            sys.exit(1)
        print("一致：%s 已包含 %s 的全部改动" % (setup.name, SOURCE.name))
        sys.exit(0)
    if "--bump" not in args and "--no-bump" not in args:
        part = "patch"
        if "--part" in args:
            part = args[args.index("--part") + 1]
        new = bump(ver, part)
        text = re.sub(r'^APP_VERSION = "[^"]+"', 'APP_VERSION = "%s"' % new,
                      SOURCE.read_text(encoding="utf-8"), count=1, flags=re.M)
        target = ROOT / ("NF Graphic v%s 源码.py" % new)
        target.write_text(text, encoding="utf-8")
        if target != SOURCE:
            SOURCE.unlink()  # 升版本后旧名源码随即移除，避免出现两份源码
            print("源码改名：", SOURCE.name, "->", target.name)
        SOURCE = target
        ver = new
    print("版本：", ver)

    spec = ROOT / f"NF Graphic v{ver}.spec"
    iss = ROOT / f"NF Graphic v{ver} 安装脚本.iss"
    old = sorted(ROOT.glob("NF Graphic v*.spec"), key=ver_key)
    if not spec.exists() and old:
        spec.write_text(old[-1].read_text(encoding="utf-8").replace(
            re.search(r"v(\d+\.\d+\.\d+)", old[-1].name).group(1), ver), encoding="utf-8")
    old = sorted(ROOT.glob("NF Graphic v* 安装脚本.iss"), key=ver_key)
    if not iss.exists() and old:
        iss.write_text(old[-1].read_text(encoding="utf-8").replace(
            re.search(r"v(\d+\.\d+\.\d+)", old[-1].name).group(1), ver), encoding="utf-8")

    # spec 里的源码路径必须指向当前源码，否则会静默打包到旧版本
    txt = spec.read_text(encoding="utf-8")
    if SOURCE.name not in txt:
        txt = re.sub(r"(Analysis\(\s*\[)'[^']*\.py'",
                     lambda m: m.group(1) + "'%s'" % str(SOURCE).replace("\\", "/"),
                     txt, count=1)
        spec.write_text(txt, encoding="utf-8")
        print("spec 源码路径已修正：", SOURCE.name)

    setup = ROOT / f"NF Graphic v{ver} 安装版.exe"
    # 硬规则：源码有改动就必须重新打包，禁止用旧安装包发布
    if "--no-build" in args and setup.exists() and setup.stat().st_mtime < SOURCE.stat().st_mtime:
        die("源码已修改，安装包已过期：请去掉 --no-build 重新打包（%s 早于 %s）"
            % (setup.name, SOURCE.name))
    if "--no-build" not in args:
        p = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", spec.name],
                           cwd=str(ROOT))
        if p.returncode != 0:
            die("PyInstaller 打包失败")
        p = subprocess.run([ISCC, iss.name], cwd=str(ROOT))
        if p.returncode != 0:
            die("Inno Setup 编译失败")
    if not setup.exists():
        die("安装包不存在：%s" % setup)
    if setup.stat().st_mtime < SOURCE.stat().st_mtime:
        die("安装包仍早于源码，打包未生效：%s" % setup.name)

    st, rel = api("POST", f"{API}/repos/{OWNER}/{REPO}/releases", {
        "tag_name": "v" + ver, "name": "NF Graphic v" + ver,
        "body": "## NF Graphic v%s\n\n完整安装包发布。\n" % ver,
        "draft": False, "prerelease": False})
    if st not in (200, 201):
        die("创建 Release 失败：%s" % rel)
    rid = rel["id"]
    print("Release:", rel["html_url"])

    url = (f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases/{rid}/assets"
           f"?name={ASSET}")
    body = setup.read_bytes()
    st, d = api("POST", url, body, "application/octet-stream")
    print("资产上传:", st, d.get("name") or d)

    put_file("NF_Graphic_source.py", SOURCE.name, "feat: v%s 源码" % ver)
    put_file(f"NF-Graphic-v{ver}.spec", spec.name, "build: v%s spec" % ver)
    put_file(f"NF-Graphic-v{ver}-setup.iss", iss.name, "build: v%s 安装脚本" % ver)
    put_file("NF-Graphic-icon.ico", "NF Graphic图标.ico", "assets: icon")
    put_file("release.py", "release.py", "chore: 发布脚本")
    put_file("README.md", "README.md", "docs: v%s" % ver)
    print("发布完成")


if __name__ == "__main__":
    main()
