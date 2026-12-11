# -*- coding: utf-8 -*-
"""NF Graphic 自动更新器（增量补丁 + 全量安装包兜底）。

设计原则（详见 推送与自动更新方案选择.md）：
  1. 只改界面 → 补丁只有那一个 7MB 的 exe，不重下 750MB 安装包；
  2. 改了依赖/模型 → 必须走全量，不能让 exe 与 _internal 错配；
  3. 跨版本 → manifest 的 base_version 对不上，自动回退全量；
  4. 所有下载校验 SHA256，校验不过就丢弃，绝不拿半个文件去覆盖可执行体。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile

APP_VERSION = "9.1.46"

GITHUB_OWNER = "NFwenyin"
GITHUB_REPO = "nf-graphic"

# 资产固定别名（全 ASCII）：GitHub 会对中文/空格资产名做规范化，原名下载会 404
MANIFEST_ASSET = "NFGraphic-Manifest.json"
PATCH_PREFIX = "NFGraphic-Patch-"
INSTALLER_ASSET = "NF-Graphic-Setup.exe"

UPDATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(),
                          "NFStudioUpdater")
# 实测钩子：设了才写日志，正常用户环境不写
UPDATE_LOG = os.environ.get("NFSTUDIO_UPDATE_LOG", "")
UPDATE_AUTO = os.environ.get("NFSTUDIO_UPDATE_AUTO", "")

_API = "https://api.github.com/repos/%s/%s" % (GITHUB_OWNER, GITHUB_REPO)
_LATEST = "%s/releases/latest" % _API
_ALIAS = "https://github.com/%s/%s/releases/latest/download" % (GITHUB_OWNER, GITHUB_REPO)
_TIMEOUT = 20


# ---------------------------------------------------------------- 基础
def log(msg: str):
    """写实测日志（只在设了 NFSTUDIO_UPDATE_LOG 时生效）。"""
    if not UPDATE_LOG:
        return
    try:
        with open(UPDATE_LOG, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


_FOLDERID_DESKTOP = "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"
DOWNLOAD_SUBDIR = "NF Graphic 更新"


def desktop_dir() -> str:
    """系统「桌面」的真实路径。

    不能硬拼 %USERPROFILE%\\Desktop 或 expanduser("~/Desktop")：桌面被 OneDrive
    备份、或被组策略迁到别的盘时，那两处只是个空壳目录，安装包丢进去用户
    在桌面上根本看不到。优先问系统的 Known Folder API，它认重定向。
    """
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD),
                            ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]

            guid = _GUID()
            if ctypes.windll.ole32.CLSIDFromString(
                    _FOLDERID_DESKTOP, ctypes.byref(guid)) == 0:
                buf = ctypes.c_wchar_p()
                hr = ctypes.windll.shell32.SHGetKnownFolderPath(
                    ctypes.byref(guid), 0, None, ctypes.byref(buf))
                path = buf.value or ""
                try:
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                except Exception:
                    pass
                if hr == 0 and path and os.path.isdir(path):
                    return path
        except Exception as e:
            log("desktop known-folder failed: %s" % e)

        # 老系统兜底：CSIDL_DESKTOPDIRECTORY(0x10) 同样认重定向
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(
                    None, 0x0010, None, 0, buf) == 0 and os.path.isdir(buf.value):
                return buf.value
        except Exception as e:
            log("desktop SHGetFolderPath failed: %s" % e)

        # 再兜底：注册表里的桌面值（可能是 %USERPROFILE% 形式）
        try:
            import winreg

            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                raw = winreg.QueryValueEx(k, "Desktop")[0]
            p = os.path.expandvars(raw)
            if os.path.isdir(p):
                return p
        except Exception as e:
            log("desktop registry failed: %s" % e)

    p = os.path.join(os.path.expanduser("~"), "Desktop")
    return p if os.path.isdir(p) else os.path.expanduser("~")


def desktop_download_path() -> str:
    """桌面更新目录的路径（只算路径，不建目录）。

    下载前要用它建目录，删除后要用它判断「文件夹还在不在」；
    后者绝不能再触发一次 makedirs，否则刚删掉的空目录又长回来。
    """
    d = desktop_dir()
    return os.path.join(d, DOWNLOAD_SUBDIR) if d else ""


def download_dir() -> str:
    """更新文件的落盘目录 = 桌面上独立子目录（可见、可直接双击安装）。

    用一个子目录而不是直接甩在桌面根：既不和用户自己的文件混在一起，
    清理时也只需动这个自己的文件夹。桌面不可写时退回 LOCALAPPDATA，
    保证更新流程不会因为换目录而失败。
    """
    p = desktop_download_path()
    if p:
        try:
            os.makedirs(p, exist_ok=True)
            probe = os.path.join(p, ".wtest")
            with open(probe, "w") as fh:
                fh.write("1")
            try:
                os.remove(probe)
            except OSError:
                pass
            return p
        except OSError as e:
            log("desktop download dir unusable (%s): %s" % (p, e))
    return UPDATE_DIR


def remove_download_folder() -> bool:
    """删掉桌面上的更新文件夹本身（连同里面的补丁/安装包）。

    更新一旦落地，这个文件夹就没用了。桌面是用户自己的地盘，不能留一个
    「NF Graphic 更新」在那儿占几百 MB，所以更新完成、以及每次启动检查时
    都试着把它整个清掉。只删本程序自己放进去的文件名，然后只在目录已空时
    rmdir——万一用户往里丢了别的东西，宁可留着也不误删。

    返回是否已彻底删掉（文件被占用时返回 False，下次启动会再试）。
    """
    d = desktop_download_path()
    if not d:
        return True
    if os.path.normcase(d) == os.path.normcase(UPDATE_DIR):
        return True
    if not os.path.isdir(d):
        return True
    try:
        for name in os.listdir(d):
            low = name.lower()
            full = os.path.join(d, name)
            if not os.path.isfile(full):
                continue
            if (low.startswith(PATCH_PREFIX.lower()) and low.endswith(".zip")) \
                    or low == INSTALLER_ASSET.lower():
                try:
                    os.remove(full)
                    log("removed download %s" % full)
                except OSError as e:
                    log("remove download failed (%s): %s" % (full, e))
                    return False
        try:
            os.rmdir(d)
            log("removed download folder %s" % d)
            return True
        except OSError as e:
            # 还有别的文件（用户的，或正在被安装器占用）
            log("download folder not empty (%s): %s" % (d, e))
            return False
    except Exception as e:
        log("remove download folder failed: %s" % e)
        return False


_DLCLEAN = r"""@echo off
set "D=__DIR__"
set "P=__PATCH__"
set "S=__SETUP__"
set "T=__EXTRA__"
for /l %%i in (1,1,90) do (
  if not exist "%D%" exit /b 0
  del /f /q "%D%\%P%" >nul 2>&1
  del /f /q "%D%\%S%" >nul 2>&1
  if not "%T%"=="" del /f /q "%D%\%T%" >nul 2>&1
  rd /q "%D%" >nul 2>&1
  ping -n 2 127.0.0.1 >nul
)
exit /b 1
"""


def _short_path(p: str) -> str:
    """尽量转 8.3 短路径：bat 用 mbcs 写，短路径全是 ASCII，中文桌面名不会乱码。"""
    if os.name != "nt":
        return p
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024)
        if 0 < n < 1024:
            return buf.value
    except Exception:
        pass
    return p


def schedule_folder_cleanup(extra_name: str = "") -> bool:
    """全量更新后挂一个隐藏等待器，安装器一放手就删掉桌面文件夹。

    安装包正在被 Inno 执行，父进程当场删不掉；新版本启动时的 cleanup 也
    可能和安装器退出抢时间。这个 bat 每 2 秒试一次，最多等 3 分钟，
    只删本程序自己的补丁/安装包名，目录非空（用户放了别的东西）就不动。
    """
    d = desktop_download_path()
    if not d or not os.path.isdir(d):
        return True
    try:
        body = (_DLCLEAN.replace("__DIR__", _short_path(d))
                .replace("__PATCH__", PATCH_PREFIX + "*.zip")
                .replace("__SETUP__", INSTALLER_ASSET)
                .replace("__EXTRA__", extra_name or ""))
        bat = os.path.join(UPDATE_DIR, "dlclean.bat")
        os.makedirs(UPDATE_DIR, exist_ok=True)
        with open(bat, "w", encoding="mbcs", errors="replace") as fh:
            fh.write(body)
        log("scheduled download folder cleanup for %s" % d)
        return run_detached(["cmd.exe", "/c", bat])
    except Exception as e:
        log("schedule folder cleanup failed: %s" % e)
        return False


def ver_key(v) -> tuple:
    """按数值分段比较。"9.0.10" > "9.0.9"，不能用字符串比。"""
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in parts[:4]) if parts else (0,)


def is_packaged() -> bool:
    """源码 py 调试时跳过检查：否则每次启动都连 GitHub，又慢又容易被限流。"""
    return bool(getattr(sys, "frozen", False))


def exe_path() -> str:
    """当前运行的 exe 真实路径（onedir 里就是 NF Studio.exe）。"""
    return os.path.abspath(sys.executable)


def app_dir() -> str:
    return os.path.dirname(exe_path())


def installer_installed() -> bool:
    """装过安装版的机器才会在注册表里有条目；便携目录运行则没有。"""
    if not is_packaged():
        return False
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(
                            root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
                            r"\{8F3C1D92-6A4B-4E7F-9C21-NFGRAPHIC6380}_is1",
                            0, winreg.KEY_READ | view) as k:
                        winreg.QueryValueEx(k, "DisplayVersion")
                        return True
                except OSError:
                    continue
    except Exception:
        pass
    return False


# ---------------------------------------------------------------- 网络
def _http_get(url: str, headers=None, binary=False, timeout=_TIMEOUT):
    import urllib.request
    req = urllib.request.Request(url, headers=headers or {})
    req.add_header("User-Agent", "NFStudio-Updater/%s" % APP_VERSION)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        return (data if binary else data.decode("utf-8", "replace")), r.geturl()


def fetch_latest():
    """取最新版本信息：API 优先，失败则用 latest/download 的 302 兜底解析版本号。

    返回 dict(version, assets={name: (id, size)}, from_api)。
    找不到返回 None。
    """
    try:
        txt, _ = _http_get(_LATEST, {"Accept": "application/vnd.github+json"})
        d = json.loads(txt)
        ver = str(d.get("tag_name") or "").lstrip("vV")
        assets = {}
        for a in d.get("assets") or []:
            assets[a["name"]] = (a["id"], a.get("size") or 0)
        if ver:
            return {"version": ver, "assets": assets, "from_api": True}
    except Exception as e:
        log("api check failed: %s" % e)

    # 通道 2：HEAD 固定别名，从 302 的 Location 里抠 /download/v<x.y.z>/
    try:
        import urllib.request
        url = "%s/%s" % (_ALIAS, MANIFEST_ASSET)
        req = urllib.request.Request(url, method="HEAD")
        req.add_header("User-Agent", "NFStudio-Updater/%s" % APP_VERSION)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
            final = r.geturl()
        m = re.search(r"/download/v?([0-9][^/]*)", final)
        if m:
            return {"version": m.group(1), "assets": {}, "from_api": False}
    except Exception as e:
        log("web alias check failed: %s" % e)
    return None


def fetch_manifest(asset_id=None):
    """取更新清单。先用 API 资产 id（最可靠），否则走固定别名。"""
    urls = []
    if asset_id:
        urls.append(("%s/releases/assets/%s" % (_API, asset_id),
                     {"Accept": "application/octet-stream"}))
    urls.append(("%s/%s" % (_ALIAS, MANIFEST_ASSET), {}))
    for url, hdr in urls:
        try:
            txt, _ = _http_get(url, hdr)
            d = json.loads(txt)
            if d.get("version"):
                return d
        except Exception as e:
            log("manifest via %s failed: %s" % (url.rsplit("/", 1)[-1], e))
    return None


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 下载
def download(urls, dest: str, size_hint: int = 0, progress=None) -> bool:
    """多通道流式下载，逐通道最多 2 次，带进度回调。

    progress(done, total)：每收一块回调一次；total 未知时传 0。
    流式而不是一次性 read()：全量包 700MB+，一次性读进内存会直接吃掉几百 MB。
    """
    import urllib.request
    for tag, url, hdr in urls:
        for attempt in (1, 2):
            try:
                log("download %s#%d -> %s" % (tag, attempt, url.rsplit("/", 1)[-1]))
                req = urllib.request.Request(url, headers=hdr or {})
                req.add_header("User-Agent", "NFStudio-Updater/%s" % APP_VERSION)
                with urllib.request.urlopen(req, timeout=120) as r:
                    total = size_hint or int(r.headers.get("Content-Length") or 0)
                    got = 0
                    t0 = time.time()
                    last = 0.0
                    with open(dest, "wb") as fh:
                        while True:
                            chunk = r.read(262144)
                            if not chunk:
                                break
                            fh.write(chunk)
                            got += len(chunk)
                            now = time.time()
                            if progress and (now - last > 0.15 or now - t0 < 0.3):
                                last = now
                                try:
                                    progress(got, total)
                                except Exception:
                                    pass
                if size_hint and got < size_hint * 0.95:
                    log("  size mismatch got=%d expect=%d" % (got, size_hint))
                    continue
                log("  done %d bytes in %.1fs" % (got, time.time() - t0))
                if progress:
                    try:
                        progress(got, total)
                    except Exception:
                        pass
                return True
            except Exception as e:
                log("  failed: %s" % e)
                try:
                    if os.path.exists(dest):
                        os.remove(dest)
                except OSError:
                    pass
    return False


def verify_zip(path: str) -> bool:
    """校验是合法 zip（防止 API 限流返回 JSON 被当成补丁）。"""
    try:
        with zipfile.ZipFile(path) as z:
            return len(z.namelist()) > 0
    except Exception:
        return False


def verify_mz(path: str) -> bool:
    """校验前 2 字节为 MZ：API 限流时返回的 JSON 也是 HTTP 200，不校验就会拿它当安装器跑。"""
    try:
        with open(path, "rb") as fh:
            return fh.read(2) == b"MZ"
    except Exception:
        return False


# ---------------------------------------------------------------- 应用
_ROLLOUT = r"""@echo off
rem NF Graphic 更新落地脚本（程序生成，执行完自删）
rem 关键：本脚本用 start 独立拉起，不挂在主程序进程树下，
rem 否则主程序一退，这里的覆盖动作会被连带杀掉（替换脚本未执行的根因）。
setlocal enabledelayedexpansion
set SRC=__SRC__
set DST=__DST__
set PID=__PID__
set LOG=__LOG__

echo [%date% %time%] rollout start pid=%PID% >> %LOG%

rem 等旧进程退出：最多 60 秒
rem 注意：只等 PID 不够——用户可能重新打开了程序，或 PyInstaller 子进程还活着，
rem 这时 exe 仍被锁定，copy 会报「另一个程序正在使用此文件」。
rem 所以要再等「同名进程全部消失」，才能确保 exe 句柄真的释放。
rem 总等待上限 30 轮 × 2 秒 = 60 秒（两个阶段共用同一个计数器，不会叠加成 120 秒）
set /a n=0
:wait
if !n! GEQ 30 goto copy
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto waitname
set /a n+=1
ping -n 2 127.0.0.1 >nul
goto wait

:waitname
rem 同名进程（用户又开了一个）也要等它退出
if !n! GEQ 30 goto copy
tasklist /FI "IMAGENAME eq __EXENAME__" 2>nul | find /I "__EXENAME__" >nul
if errorlevel 1 goto copy
set /a n+=1
ping -n 2 127.0.0.1 >nul
goto waitname

:copy
rem 走到这里说明进程已退或已超时。如果用户中途又打开了程序，exe 仍被锁定，
rem 直接强制结束同名实例（用户已点了更新，这比让更新失败更合理）。
taskkill /F /IM "__EXENAME__" >nul 2>&1
ping -n 2 127.0.0.1 >nul
echo [%date% %time%] old process gone, copying >> %LOG%
copy /Y "%SRC%" "%DST%" >> %LOG% 2>&1
if errorlevel 1 (
  echo [%date% %time%] copy failed, retry after 2s >> %LOG%
  ping -n 3 127.0.0.1 >nul
  copy /Y "%SRC%" "%DST%" >> %LOG% 2>&1
)
if errorlevel 1 (
  echo [%date% %time%] COPY FAILED >> %LOG%
  goto fail
)
echo [%date% %time%] copy ok, starting >> %LOG%
start "" "%DST%"
echo [%date% %time%] done >> %LOG%
goto end

:fail
echo [%date% %time%] giving up >> %LOG%
mshta "javascript:alert('NF Graphic 更新失败：无法替换程序文件，请手动重新安装。');close()"

:end
endlocal
rem 延迟自删（此时本脚本已被 cmd 读完，可以安全删除）
(goto) 2>nul & del "%~f0"
"""


def rollout_log_path() -> str:
    return os.path.join(UPDATE_DIR, "rollout.log")


def run_detached(args, cwd=None) -> bool:
    """启动子进程并让它脱离本进程的作业对象，且全程不弹控制台窗口。

    文档 16.3 BUG-2 的结论：只要「父进程启动子进程 → 父进程立刻退出」，
    就必须三条旗标一起加，否则子进程会被连带 TerminateProcess。
    窗口隐藏必须用 CREATE_NO_WINDOW（不是 DETACHED_PROCESS），否则 bat 里的
    tasklist | find 管道会为 find/tasklist 新建可见控制台窗口，反复闪现。
    """
    # 【BUG 修复】DETACHED_PROCESS 只让 cmd 自身无控制台，但 bat 里的管道命令
    # (tasklist | find) 会让系统为 find/tasklist 新建控制台窗口 —— 用户看到的
    # 「find *24612*」黑窗口就是它，:wait 每轮都弹一次。改用 CREATE_NO_WINDOW：
    # 进程拥有控制台但窗口不可见，管道子进程继承这个隐藏控制台，全程不弹窗。
    # 注意：CREATE_NO_WINDOW 与 DETACHED_PROCESS 互斥，不可同时传。
    CREATE_NO_WINDOW = 0x08000000
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    CREATE_BREAKAWAY_FROM_JOB = 0x01000000
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB
    kw = dict(close_fds=True, stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd)
    try:
        subprocess.Popen(args, creationflags=flags, **kw)
        return True
    except OSError:
        # 当前作业不允许 breakaway：退化为两条旗标（多数环境仍能存活）
        try:
            subprocess.Popen(args, creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, **kw)
            return True
        except Exception as e:
            log("detach failed: %s" % e)
            return False


def cleanup_downloads(exclude: str = "", keep_setup: bool = False) -> int:
    """清掉更新留下的下载残留，返回释放的字节数。

    历史遗留问题：每更新一次就留下一个补丁 zip（7MB）或全量安装包（565MB），
    从不清理，用户实测累积到 609MB。下载位置现在在桌面的「NF Graphic 更新」，
    工作目录（stage / rollout.bat / 日志）仍留在 LOCALAPPDATA\\NFStudioUpdater，
    两边都要扫。

    保留规则：
      · rollout.log        永远保留（排查用，几 KB）
      · exclude            正在使用的那一个文件（例如刚下载、马上要解压的补丁）
      · keep_setup=True    保留全量安装包（补丁更新时不清，万一还要全量兜底）
    """
    freed = 0
    dirs = []
    for d in (UPDATE_DIR, download_dir()):
        if d and d not in dirs and os.path.isdir(d):
            dirs.append(d)
    if not dirs:
        return 0

    excl = os.path.normcase(os.path.abspath(exclude)) if exclude else ""

    def _rm(path):
        nonlocal freed
        ap = os.path.normcase(os.path.abspath(path))
        if excl and ap == excl:
            return
        try:
            if os.path.isdir(path):
                import shutil as _sh
                for r, _d, fs in os.walk(path):
                    for f in fs:
                        fp = os.path.join(r, f)
                        try:
                            if os.path.exists(fp):
                                freed += os.path.getsize(fp)
                        except OSError:
                            pass
                _sh.rmtree(path, ignore_errors=True)
            elif os.path.isfile(path):
                sz = os.path.getsize(path)
                os.remove(path)
                freed += sz
        except Exception as e:
            log("cleanup skip %s: %s" % (path, e))

    for base in dirs:
        try:
            for name in os.listdir(base):
                low = name.lower()
                full = os.path.join(base, name)
                if low == "rollout.log":
                    continue
                if low.startswith(PATCH_PREFIX.lower()) and low.endswith(".zip"):
                    _rm(full)
                elif low == INSTALLER_ASSET.lower():
                    if not keep_setup:
                        _rm(full)
                elif low in ("stage", "rollout.bat", "rollout.vbs", "dlclean.bat"):
                    _rm(full)
        except Exception as e:
            log("cleanup list failed (%s): %s" % (base, e))

    # 桌面那个文件夹本身也要收掉：更新完还留个空壳（或几百 MB 的安装包）
    # 在桌面，用户会反复来问「这是什么，能删吗」。
    if not keep_setup:
        remove_download_folder()

    if freed:
        log("cleanup freed %.1f MB" % (freed / 1024.0 / 1024.0))
    return freed


def apply_patch(zip_path: str) -> bool:
    """解压补丁里的 exe，写 rollout 脚本并脱离启动。返回是否已安排落地。"""
    try:
        # 先清掉上一次留下的补丁 zip / 旧 stage，避免越积越多；
        # 排除当前这个 zip（正要用它解压），并保留安装包以备全量兜底。
        cleanup_downloads(exclude=zip_path, keep_setup=True)
        os.makedirs(UPDATE_DIR, exist_ok=True)
        stage = os.path.join(UPDATE_DIR, "stage")
        os.makedirs(stage, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(stage)
        new_exe = os.path.join(stage, os.path.basename(exe_path()))
        if not os.path.isfile(new_exe):
            log("patch has no exe")
            return False
        bat = os.path.join(UPDATE_DIR, "rollout.bat")
        body = (_ROLLOUT.replace("__SRC__", new_exe)
                .replace("__DST__", exe_path())
                .replace("__PID__", str(os.getpid()))
                .replace("__EXENAME__", os.path.basename(exe_path()))
                .replace("__LOG__", rollout_log_path()))
        with open(bat, "w", encoding="mbcs", errors="replace") as fh:
            fh.write(body)
        # 直接用 cmd /c 执行 bat，不再套 start：
        #   · start 会新建可见控制台窗口，用户能看到黑窗口（甚至里面的报错）；
        #   · run_detached 用 CREATE_NO_WINDOW + CREATE_BREAKAWAY_FROM_JOB：
        #     cmd 及其管道子进程（find/tasklist）窗口全部隐藏，且脱离主程序
        #     作业对象，主程序退出不会连带杀掉它，start 已无必要。
        ok = run_detached(["cmd.exe", "/c", bat])
        if ok:
            # 补丁已落到 stage、rollout 已在跑，zip 和桌面文件夹都可以收掉了。
            # 删不掉（被占用）也不影响更新，下次启动 cleanup 会再试。
            try:
                os.remove(zip_path)
            except OSError as e:
                log("remove patch zip failed: %s" % e)
            remove_download_folder()
        return ok
    except Exception as e:
        log("apply patch failed: %s" % e)
        return False


def run_installer(setup_exe: str) -> bool:
    """全量安装：静默（无界面）跑 Inno 安装器，并显式指定装回当前所在目录。

    /DIR 是关键：不传的话万一注册表里 AppId 对不上，安装器会落到 DefaultDirName，
    变成「新版装到新目录、旧目录还在」，用户就得维护两份。
    显式传当前 exe 所在目录，保证永远是就地覆盖。

    为什么用 ShellExecuteW 而不是 subprocess.Popen：
      1) Inno 安装器要管理员权限。Popen + DETACHED_PROCESS 起进程时，
         未提权的父进程这条链路上弹不出 UAC，安装器会静默失败退出
         （实测：全量包下完了、用户点了「是」，结果什么都没发生，
         安装目录版本号仍停在旧版，rollout.log 也没有新记录）。
         ShellExecuteW 走 Shell 提权通道，能正常弹 UAC。
      2) Popen 列表传参时，'/DIR="C:\\a b"' 的引号会被当成值的一部分，
         Inno 收到带引号的路径，目录判断失败。
         ShellExecuteW 的 lpParameters 是整条命令行，按 Windows 规则正确解析引号。
    """
    if not setup_exe or not os.path.isfile(setup_exe):
        log("installer missing: %r" % (setup_exe,))
        return False
    if not setup_exe.lower().endswith(".exe"):
        # 下到的是 zip 之类的包：不能当安装器跑（v9 暂未实现 zip 全量覆盖）
        log("installer is not an exe: %s" % setup_exe)
        return False

    # 不再用 /SILENT：静默模式下用户看不到任何进度，UAC 一被拒绝就
    # 表现为「点了是，什么都没发生」。改为显示 Inno 的进度界面，
    # 让用户能确认安装真的在跑；/SUPPRESSMSGBOXES 保留，避免多余弹窗。
    params = "/SUPPRESSMSGBOXES /NORESTART"
    here = app_dir()
    if here and os.path.isdir(here):
        params += ' /DIR="%s"' % here
    log("run installer -> %s %s" % (setup_exe, params))

    import ctypes
    # ShellExecuteW 返回值：> 32 成功；5 = 拒绝访问（UAC 被拒或策略禁止）
    SE_ERR_ACCESSDENIED = 5
    SW_SHOWNORMAL = 1

    r = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", setup_exe, params, here or None, SW_SHOWNORMAL)
    r = int(r or 0)
    log("ShellExecute runas -> %s" % r)
    if r > 32:
        log("installer launched (visible, runas)")
        return True

    if r == SE_ERR_ACCESSDENIED or r <= 5:
        # 提权被拒：绝大多数是用户在 UAC 上点了「否」，或安全策略禁了提权。
        # 这条路径必须让用户明确知道原因，而不是静默什么都不做。
        log("runas denied (code=%s), user may have rejected UAC" % r)
        return False

    # 其他错误：退回 ShellExecute 的 open 动词（不需要提权，
    # 由安装器自己的 manifest 去申请 UAC）
    try:
        r2 = int(ctypes.windll.shell32.ShellExecuteW(
            None, "open", setup_exe, params, here or None, SW_SHOWNORMAL) or 0)
        log("ShellExecute open -> %s" % r2)
        if r2 > 32:
            return True
    except Exception as e:
        log("open failed: %s" % e)

    # 最后兜底：普通启动
    try:
        argv = [setup_exe, "/SUPPRESSMSGBOXES", "/NORESTART"]
        if here and os.path.isdir(here):
            argv.append("/DIR=" + here)
        return run_detached(argv, cwd=here)
    except Exception as e2:
        log("fallback failed: %s" % e2)
        return False


# ---------------------------------------------------------------- 对外主流程
def check(current: str = None):
    """检查更新。返回 dict 或 None。

    dict(
      kind    : "patch" | "full" | "current" | "error"
      version : 目标版本
      reason  : 说明（给界面显示）
      url/urls: 下载通道
      size    : 预计字节数
      sha256  : 期望哈希
      asset   : 补丁文件名（用于提示）
    )
    """
    cur = current or APP_VERSION
    log("check start current=%s packaged=%s" % (cur, is_packaged()))
    # 启动即清理上一次更新留下的下载残留（补丁 zip / stage / 全量安装包）。
    # 此刻新版本已经在跑，旧文件肯定用不到了；不清理的话每次更新都会留下
    # 一个几百 MB 的包（用户实测累积到 609MB）。桌面目录与工作目录都会扫。
    try:
        cleanup_downloads()
    except Exception as e:
        log("startup cleanup failed: %s" % e)
    if not is_packaged():
        # 源码运行（python main.py）：不连 GitHub。开发时反复启动会打满匿名限额，
        # 而且源码状态的版本号不代表用户装的版本，查了也没有意义。
        return {"kind": "current", "version": cur, "reason": "源码运行，跳过更新检查"}
    try:
        latest = fetch_latest()
    except Exception as e:
        log("fetch latest error: %s" % e)
        latest = None
    if not latest:
        return {"kind": "error", "version": "", "reason": "无法连接 GitHub，请检查网络"}

    far = latest["version"]
    if ver_key(far) <= ver_key(cur):
        log("already latest %s" % far)
        return {"kind": "current", "version": far, "reason": "已是最新版本 v%s" % cur}

    log("update available %s" % far)
    man = fetch_manifest((latest.get("assets") or {}).get(MANIFEST_ASSET, (None, 0))[0])
    if not man:
        return {"kind": "error", "version": far, "reason": "取不到更新清单，请稍后重试"}

    # 安装版才有资格静默装；便携目录只能换 exe
    installed = installer_installed()
    base = str(man.get("base_version") or "")
    pat = man.get("patch") or {}
    ins = man.get("installer") or {}

    # 能走增量的三个条件：清单给了补丁 / base 精确等于当前版本 / 当前是安装版
    can_patch = bool(pat) and base and ver_key(base) == ver_key(cur) and installed
    if can_patch:
        name = pat.get("name") or ""
        aid = (latest.get("assets") or {}).get(name, (None, 0))[0]
        urls = []
        if aid:
            urls.append(("api-asset", "%s/releases/assets/%s" % (_API, aid),
                         {"Accept": "application/octet-stream"}))
        urls.append(("web-alias", "%s/%s" % (_ALIAS, name), {}))
        return {"kind": "patch", "version": far, "urls": urls,
                "size": int(pat.get("size") or 0), "sha256": pat.get("sha256") or "",
                "asset": name,
                "reason": "增量更新 %d MB" % max(1, int(pat.get("size") or 0) // 1048576)}

    # 其余情况一律全量（跨版本 / 上次是依赖级更新 / 便携运行）
    # 优先用真正的 Inno 安装包（setup）：能静默卸载旧版并装到原目录，
    # 也兼容从 v8 安装版升级过来的用户。manifest 里 installer 是 zip，
    # 那条路需要额外的解压覆盖逻辑，目前没实现，不要拿它当安装器跑。
    ins = man.get("setup") or ins
    name = ins.get("name") or INSTALLER_ASSET
    assets = latest.get("assets") or {}
    if name not in assets and INSTALLER_ASSET in assets:
        # manifest 里写的名字和线上资产对不上时，回退到固定别名
        log("setup %r not in assets, fallback to %s" % (name, INSTALLER_ASSET))
        name = INSTALLER_ASSET
        ins = dict(ins, name=name, size=assets[name][1] if assets[name][1] else ins.get("size"))
    if name not in assets:
        log("no installer asset for %s (assets=%s)" % (far, list(assets)))
        return {"kind": "error", "version": far,
                "reason": "新版本没有完整安装包，请联系作者重新发布"}
    aid = assets.get(name, (None, 0))[0]
    urls = []
    if aid:
        urls.append(("api-asset", "%s/releases/assets/%s" % (_API, aid),
                     {"Accept": "application/octet-stream"}))
    urls.append(("web-alias", "%s/%s" % (_ALIAS, name), {}))
    why = "跨版本，需完整更新" if base and ver_key(base) != ver_key(cur) else "完整更新"
    return {"kind": "full", "version": far, "urls": urls,
            "size": int(ins.get("size") or 0), "sha256": ins.get("sha256") or "",
            "asset": name,
            "reason": "%s %d MB" % (why, max(1, int(ins.get("size") or 0) // 1048576))}


def fetch_and_apply(info, on_progress=None):
    """下载 → 校验 → 落地。返回 (ok, 消息)。on_progress(done, total) 用于显示进度。"""
    if not info or info.get("kind") in ("current", "error"):
        return False, (info or {}).get("reason", "无需更新")
    # 下载落到桌面的「NF Graphic 更新」：用户看得见、能自己双击重装，
    # 也方便在更新失败时按提示找到安装包。桌面不可写时 download_dir()
    # 会退回 LOCALAPPDATA，这里无需再判。
    name = info.get("asset") or "update.bin"
    dest = os.path.join(download_dir(), name)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
    except OSError:
        os.makedirs(UPDATE_DIR, exist_ok=True)
        dest = os.path.join(UPDATE_DIR, name)
    log("download dest %s" % dest)
    ok = download(info["urls"], dest, info.get("size") or 0, progress=on_progress)
    if not ok:
        return False, "下载失败，请检查网络后重试"

    want = info.get("sha256") or ""
    if want and sha256_of(dest).lower() != want.lower():
        try:
            os.remove(dest)
        except OSError:
            pass
        return False, "文件校验失败（SHA256 不匹配），已丢弃"

    if info["kind"] == "patch":
        if not verify_zip(dest):
            return False, "补丁包损坏，已丢弃"
        if not apply_patch(dest):
            return False, "准备更新失败，请手动重启后再试"
        return True, "补丁已就绪，正在重启完成更新"

    if not verify_mz(dest):
        return False, "安装包无效，已丢弃"
    if not run_installer(dest):
        return False, ("无法启动安装程序。\n\n"
                       "常见原因：\n"
                       "1) 系统弹出的「用户账户控制(UAC)」窗口被点了「否」；\n"
                       "2) 安全软件拦截了安装程序。\n\n"
                       "可手动完成升级：安装包已下载到\n%s\n"
                       "双击它并选择「是」即可。" % dest)
    schedule_folder_cleanup(name if name != INSTALLER_ASSET else "")
    return True, "安装程序已启动，更新完成后桌面文件夹会自动清除"
