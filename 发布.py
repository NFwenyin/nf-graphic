"""
NF Graphic 一键发布脚本（增量更新版）
升版本 → PyInstaller 打包 → Inno 安装包 → 生成更新清单与增量包 → 推送源码 → 创建 Release → 上传资产

用法（在 E:\\NF Graphic 目录下）：
    python 发布.py                  # 补丁位 +1（6.40.0 -> 6.40.1），打包并发布
    python 发布.py --part minor     # 次版本 +1（6.40.0 -> 6.41.0）
    python 发布.py --part major     # 主版本 +1（6.40.0 -> 7.0.0）
    python 发布.py --no-bump        # 版本号不变，重新打包发布
    python 发布.py --no-build       # 跳过打包，直接用现有安装包/产物推送发布
    python 发布.py --dry-run        # 只显示将要做什么

增量更新原理：
    1. 新版 dist 全量文件生成 update-manifest.json（路径 + 大小 + SHA256）；
    2. 与上一版 dist 比对，只把「新增/内容变化」的文件打进 NF-Graphic-Patch-X.Y.Z.zip，
       并记录需要删除的旧文件；
    3. 程序端比对本地文件，只下载增量包，只覆盖变化文件（含安装环节）。

Token（classic，勾选 repo 权限）保存在本目录 .token，也可用环境变量 GITHUB_TOKEN 覆盖。
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "NF_Graphic_源码.py"
BACKUP_DIR = ROOT / "源码备份"
TOKEN_FILE = ROOT / ".token"
ICON = ROOT / "NF Graphic图标.ico"
DIST = ROOT / "dist"
CUR_DIST = DIST / "NF Graphic"          # PyInstaller 固定输出目录
ASSET_NAME = "NF-Graphic-Setup.exe"     # 完整安装包固定别名
MANIFEST_NAME = "update-manifest.json"
API = "https://api.github.com"
ISCC = r"C:\Program Files\Inno Setup 7\ISCC.exe"


def die(msg):
    print(f"\n[失败] {msg}")
    sys.exit(1)


# ---------------------------------------------------------------- 版本与配置

def read_config():
    text = SOURCE.read_text(encoding="utf-8")
    ver = re.search(r'^APP_VERSION = "([^"]+)"', text, re.M)
    owner = re.search(r'^GITHUB_OWNER = "([^"]+)"', text, re.M)
    repo = re.search(r'^GITHUB_REPO = "([^"]+)"', text, re.M)
    if not ver:
        die("源码里找不到 APP_VERSION")
    if not owner or not repo:
        die("源码里找不到 GITHUB_OWNER / GITHUB_REPO")
    return ver.group(1), owner.group(1).strip(), repo.group(1).strip()


def ver_key(text):
    nums = [int(x) for x in re.findall(r"\d+", str(text))]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def bump_version(ver, part):
    nums = list(ver_key(ver))
    if part == "major":
        nums = [nums[0] + 1, 0, 0]
    elif part == "minor":
        nums = [nums[0], nums[1] + 1, 0]
    else:
        nums[2] += 1
    return ".".join(str(n) for n in nums)


def write_version(ver):
    text = SOURCE.read_text(encoding="utf-8")
    text = re.sub(r'^APP_VERSION = "[^"]+"', f'APP_VERSION = "{ver}"',
                  text, count=1, flags=re.M)
    SOURCE.write_text(text, encoding="utf-8")


def _latest_build_file(pattern, exclude_ver=None):
    files = [p for p in ROOT.glob(pattern) if p.is_file()]
    if exclude_ver:
        files = [p for p in files if exclude_ver not in p.name]
    if not files:
        die(f"找不到打包模板：{pattern}")
    return max(files, key=lambda p: ver_key(p.name))


def ensure_build_files(new_ver, old_ver):
    """为新版本生成 spec / iss：复制上一版模板并替换版本号。"""
    spec = ROOT / f"NF Graphic v{new_ver}.spec"
    iss = ROOT / f"NF Graphic v{new_ver} 安装脚本.iss"
    if not spec.exists():
        tpl = _latest_build_file("NF Graphic v*.spec", exclude_ver=new_ver)
        spec.write_text(tpl.read_text(encoding="utf-8").replace(old_ver, new_ver),
                        encoding="utf-8")
        print(f"  生成 {spec.name}（模板 {tpl.name}）")
    if not iss.exists():
        tpl = _latest_build_file("NF Graphic v* 安装脚本.iss", exclude_ver=new_ver)
        iss.write_text(tpl.read_text(encoding="utf-8").replace(old_ver, new_ver),
                       encoding="utf-8")
        print(f"  生成 {iss.name}（模板 {tpl.name}）")
    return spec, iss


# ---------------------------------------------------------------- 哈希 / 清单 / 增量包

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_dist(root_dir):
    files = []
    for p in sorted(root_dir.rglob("*")):
        if p.is_file():
            files.append({"path": p.relative_to(root_dir).as_posix(),
                          "size": p.stat().st_size,
                          "sha256": sha256_file(p)})
    return files


def prev_dist_dir(ver):
    if not DIST.exists():
        return None
    dirs = [d for d in DIST.glob("NF Graphic v*")
            if d.is_dir() and ver_key(d.name) < ver_key(ver)]
    if not dirs:
        return None
    return max(dirs, key=lambda d: ver_key(d.name))


def snapshot_dist(ver):
    """把固定输出目录改名归档为 dist/NF Graphic vX.Y.Z，供下一版做增量比对。"""
    dst = DIST / f"NF Graphic v{ver}"
    if dst.exists():
        shutil.rmtree(dst)
    os.replace(CUR_DIST, dst)
    return dst


def build_manifest_and_patch(new_dir, prev_dir, ver, setup):
    files = scan_dist(new_dir)
    prev = {}
    if prev_dir and prev_dir.exists():
        prev = {f["path"]: f for f in scan_dist(prev_dir)}
    changed = [f for f in files if f["path"] not in prev
               or prev[f["path"]]["sha256"] != f["sha256"]]
    deleted = sorted(set(prev) - {f["path"] for f in files})

    patch_name = f"NF-Graphic-Patch-{ver}.zip"
    patch_path = ROOT / patch_name
    with zipfile.ZipFile(patch_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in changed:
            zf.write(new_dir / f["path"], f["path"].replace("\\", "/"))

    manifest = {
        "version": ver,
        "exe": "NF Graphic.exe",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "base_version": prev_dir.name.replace("NF Graphic v", "") if prev_dir else "",
        "files": files,
        "delete": deleted,
        "patch": {"name": patch_name, "size": patch_path.stat().st_size,
                  "sha256": sha256_file(patch_path)},
        "installer": {"name": ASSET_NAME, "size": setup.stat().st_size,
                      "sha256": sha256_file(setup)},
    }
    manifest_path = ROOT / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    total = sum(f["size"] for f in changed)
    print(f"  清单：{len(files)} 个文件；变化 {len(changed)} 个（{total / 1048576:.1f} MB），"
          f"删除 {len(deleted)} 个")
    print(f"  增量包：{patch_name}（{patch_path.stat().st_size / 1048576:.1f} MB）")
    return manifest_path, patch_path


# ---------------------------------------------------------------- 打包

def build_all(spec, iss, ver):
    print("  [1/3] PyInstaller 打包（大体积模型，耗时较长）…")
    proc = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", spec.name],
                          cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print((proc.stdout or "")[-4000:])
        print((proc.stderr or "")[-2000:])
        die("PyInstaller 打包失败")
    print("        PyInstaller 完成")

    print("  [2/3] Inno Setup 编译完整安装包（lzma2/max，耗时较长）…")
    proc = subprocess.run([ISCC, str(iss)], cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print((proc.stdout or "")[-4000:])
        die("Inno Setup 编译失败")
    setup = ROOT / f"NF Graphic v{ver} 安装版.exe"
    if not setup.exists():
        die(f"编译结束但未找到安装包：{setup.name}")
    print(f"        安装包 -> {setup.name}（{setup.stat().st_size / 1048576:.1f} MB）")

    print("  [3/3] 生成更新清单与增量包 …")
    prev = prev_dist_dir(ver)
    print(f"        对比基线：{prev.name if prev else '无（仅生成完整清单）'}")
    new_dir = snapshot_dist(ver)
    manifest_path, patch_path = build_manifest_and_patch(new_dir, prev, ver, setup)
    return setup, manifest_path, patch_path


# ---------------------------------------------------------------- GitHub

def load_token():
    env = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env:
        return env.strip()
    if TOKEN_FILE.exists():
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if t:
            return t
    import getpass
    t = getpass.getpass("请粘贴 GitHub Token（需 repo 权限）: ").strip()
    if not t:
        die("未提供 Token")
    TOKEN_FILE.write_text(t, encoding="utf-8")
    print(f"Token 已保存到 {TOKEN_FILE.name}（仅本机）")
    return t


def api_request(method, path, token, payload=None):
    url = path if path.startswith("http") else API + path
    data = None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "nf-graphic-publisher",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return exc.code, {"error": body}


def push_file(repo, token, path, message):
    rel = urllib.parse.quote(path.name)
    status, data = api_request("GET", f"/repos/{repo}/contents/{rel}?ref=main", token)
    payload = {"message": message,
               "content": base64.b64encode(path.read_bytes()).decode("ascii"),
               "branch": "main"}
    if status == 200 and isinstance(data, dict) and data.get("sha"):
        payload["sha"] = data["sha"]
    status, data = api_request("PUT", f"/repos/{repo}/contents/{rel}", token, payload)
    if status not in (200, 201):
        die(f"上传 {path.name} 失败：{str(data.get('error', data))[:400]}")
    print(f"        已同步 {path.name}")


def create_release(repo, token, ver, notes):
    tag = f"v{ver}"
    payload = {"tag_name": tag, "name": tag, "body": notes,
               "draft": False, "prerelease": False, "target_commitish": "main"}
    status, data = api_request("POST", f"/repos/{repo}/releases", token, payload)
    if status == 422 and "already_exists" in str(data.get("error", "")):
        die(f"标签 {tag} 已存在，请换版本号或先删除该 Release")
    if status not in (200, 201):
        die(f"创建 Release 失败：{str(data.get('error', data))[:400]}")
    return data["id"], tag


def upload_asset(repo, token, release_id, path, asset_name):
    url = (f"https://uploads.github.com/repos/{repo}/releases/{release_id}"
           f"/assets?name={asset_name}")
    cmd = ["curl.exe", "-sS", "--fail-with-body", "--retry", "3", "--retry-delay", "10",
           "--no-progress-meter", "-X", "POST",
           "-H", f"Authorization: Bearer {token}",
           "-H", "Accept: application/vnd.github+json",
           "-H", "Content-Type: application/octet-stream",
           "--data-binary", f"@{path}", url]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    if proc.returncode != 0:
        die(f"上传 {asset_name} 失败：{(proc.stderr or out)[:500]}")
    try:
        data = json.loads(out)
    except Exception:
        die(f"上传返回无法解析：{out[:500]}")
    if data.get("state") != "uploaded":
        die(f"上传异常：{data.get('message') or out[:500]}")
    print(f"        已上传 {data.get('name')}（{data.get('size', 0) / 1048576:.1f} MB）")


# ---------------------------------------------------------------- 主流程

def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    no_bump = "--no-bump" in args
    no_build = "--no-build" in args
    part = "patch"
    if "--part" in args:
        try:
            part = args[args.index("--part") + 1]
        except IndexError:
            die("--part 后面需要跟 major / minor / patch")
        if part not in ("major", "minor", "patch"):
            die("--part 只能是 major / minor / patch")

    old_ver, owner, repo = read_config()
    new_ver = old_ver if no_bump else bump_version(old_ver, part)
    tag = f"v{new_ver}"

    print("=" * 62)
    print(f"仓库    : {owner}/{repo}")
    print(f"当前版本: {old_ver}")
    print(f"发布版本: {new_ver}  (tag {tag})")
    print("=" * 62)
    if dry:
        print("[dry-run] 仅预览，未修改任何文件")
        return

    if new_ver != old_ver:
        write_version(new_ver)
        print(f"  版本号已写入源码：{old_ver} -> {new_ver}")
    spec, iss = ensure_build_files(new_ver, old_ver)

    BACKUP_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(SOURCE, BACKUP_DIR / f"NF_Graphic_v{new_ver}_{stamp}.py")
    print(f"  源码已备份到 源码备份\\NF_Graphic_v{new_ver}_{stamp}.py")

    setup = ROOT / f"NF Graphic v{new_ver} 安装版.exe"
    if no_build:
        manifest_path = ROOT / MANIFEST_NAME
        patches = sorted(ROOT.glob(f"NF-Graphic-Patch-{new_ver}.zip"))
        if not setup.exists() or not manifest_path.exists() or not patches:
            die("--no-build 但缺少安装包 / 更新清单 / 增量包")
        patch_path = patches[-1]
        print(f"  跳过打包，使用现有安装包 {setup.name} 与 {patch_path.name}")
    else:
        setup, manifest_path, patch_path = build_all(spec, iss, new_ver)

    token = load_token()
    print("  推送源码到 main …")
    for p in (SOURCE, spec, iss, ROOT / "README.md", ROOT / "发布.py", ICON):
        if p.exists():
            push_file(repo, token, p, f"v{new_ver}: 源码与增量更新配置")

    notes = (
        f"## {tag}\n\n"
        f"- 版本：{new_ver}\n"
        f"- 打包时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- 增量更新：仅下载有变化的文件（清单 `{MANIFEST_NAME}` + 增量包 `{patch_path.name}`）\n"
        f"- 完整安装包：`{ASSET_NAME}`（固定别名，首次安装或增量失败时使用）\n"
    )
    release_id, tag = create_release(repo, token, new_ver, notes)
    upload_asset(repo, token, release_id, setup, ASSET_NAME)
    upload_asset(repo, token, release_id, manifest_path, MANIFEST_NAME)
    upload_asset(repo, token, release_id, patch_path, patch_path.name)

    print("\n完成。发布地址：")
    print(f"  https://github.com/{owner}/{repo}/releases/tag/{tag}")


if __name__ == "__main__":
    main()
