"""
NF Graphic 一键发布脚本（完整安装包版）

流程：升版本 → PyInstaller 打包 → Inno 安装包 → 创建 GitHub Release → 上传完整安装包
      → 推送仓库英文名文件（源码 / spec / iss / 图标 / README / 本脚本）

用法（在 E:\\NF Graphic 目录下）：
    python release.py                # 补丁位 +1（6.41.0 -> 6.41.1），打包并发布
    python release.py --part minor   # 次版本 +1（6.41.0 -> 6.42.0）
    python release.py --no-bump      # 版本号不变，重新打包发布
    python release.py --no-build     # 跳过打包，用现有安装包发布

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
SOURCE = ROOT / "NF_Graphic_源码.py"
TOKEN_FILE = ROOT / ".token"
OWNER, REPO = "NFwenyin", "nf-graphic"
ASSET = "NF-Graphic-Setup.exe"
ISCC = r"C:\Program Files\Inno Setup 7\ISCC.exe"
API = "https://api.github.com"


def die(msg):
    print("错误：" + msg)
    sys.exit(1)


def token():
    t = os.environ.get("GITHUB_TOKEN", "").strip()
    if not t and TOKEN_FILE.exists():
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not t:
        die("缺少 GitHub Token（写入 .token 或设置 GITHUB_TOKEN）")
    return t


def app_version():
    m = re.search(r'^APP_VERSION = "([^"]+)"', SOURCE.read_text(encoding="utf-8"), re.M)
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
    args = sys.argv[1:]
    ver = app_version()
    if "--bump" not in args and "--no-bump" not in args:
        part = "patch"
        if "--part" in args:
            part = args[args.index("--part") + 1]
        new = bump(ver, part)
        SOURCE.write_text(
            re.sub(r'^APP_VERSION = "[^"]+"', 'APP_VERSION = "%s"' % new,
                   SOURCE.read_text(encoding="utf-8"), count=1, flags=re.M),
            encoding="utf-8")
        ver = new
    print("版本：", ver)

    spec = ROOT / f"NF Graphic v{ver}.spec"
    iss = ROOT / f"NF Graphic v{ver} 安装脚本.iss"
    old = sorted(ROOT.glob("NF Graphic v*.spec"))
    if not spec.exists() and old:
        spec.write_text(old[-1].read_text(encoding="utf-8").replace(
            re.search(r"v(\d+\.\d+\.\d+)", old[-1].name).group(1), ver), encoding="utf-8")
    old = sorted(ROOT.glob("NF Graphic v* 安装脚本.iss"))
    if not iss.exists() and old:
        iss.write_text(old[-1].read_text(encoding="utf-8").replace(
            re.search(r"v(\d+\.\d+\.\d+)", old[-1].name).group(1), ver), encoding="utf-8")

    setup = ROOT / f"NF Graphic v{ver} 安装版.exe"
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

    put_file("NF_Graphic_source.py", "NF_Graphic_源码.py", "feat: v%s 源码" % ver)
    put_file(f"NF-Graphic-v{ver}.spec", spec.name, "build: v%s spec" % ver)
    put_file(f"NF-Graphic-v{ver}-setup.iss", iss.name, "build: v%s 安装脚本" % ver)
    put_file("NF-Graphic-icon.ico", "NF Graphic图标.ico", "assets: icon")
    put_file("release.py", "release.py", "chore: 发布脚本")
    put_file("README.md", "README.md", "docs: v%s" % ver)
    print("发布完成")


if __name__ == "__main__":
    main()
