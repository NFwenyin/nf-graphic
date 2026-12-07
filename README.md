# NF Graphic

NF Graphic 是一款面向图文快印与办公场景的 Windows 桌面工具（Python + Tkinter + PyInstaller + Inno Setup），
集成 PDF 盖章、骑马钉拼版、PDF 拆分、红/蓝章抠图、二维码抠图、身份证抠图、证件照抠图、CAD 文件转换、
CDR 版本转换等功能。

## 下载安装

- 安装版（推荐，支持自动更新）：在本仓库 `Releases` 页面下载 `NF-Graphic-Setup.exe`
- 安装版启动后会自动检查更新，也可在软件左侧栏点击「检查更新」手动检测

## 自动更新机制（增量更新）

| 项目 | 值 |
| --- | --- |
| 更新源 | GitHub Releases（公开仓库，匿名可读） |
| 仓库 | NFwenyin/nf-graphic |
| 版本检测 | 读取 `releases/latest` 跳转解析 `vX.Y.Z`，失败退回 `api.github.com` |
| 更新清单 | `update-manifest.json`（全部文件路径 / 大小 / SHA256，增量包信息） |
| 增量包 | `NF-Graphic-Patch-X.Y.Z.zip`，只包含新增或有变化的文件 |
| 完整安装包 | `NF-Graphic-Setup.exe`（固定别名，首次安装或增量失败时兜底） |
| 增量判定 | 逐个比对本地安装目录与清单，只下载、只覆盖变化的文件，未改动文件跳过 |
| 应用方式 | 提权批处理：robocopy 覆盖变化文件 → 删除废弃文件 → 自动重启新版 |
| 版本规则 | 主.次.修，数字分段比较，远端大于本地才提示 |

> 安装目录使用固定 exe 名 `NF Graphic.exe`，升级不会改变快捷方式与启动路径。

## 目录结构

| 文件 | 说明 |
| --- | --- |
| `NF_Graphic_源码.py` | 主程序源码（约 11000 行，含自动更新模块） |
| `NF Graphic v6.x.x.spec` | PyInstaller 打包描述 |
| `NF Graphic v6.x.x 安装脚本.iss` | Inno Setup 安装脚本（清洁安装 + 静默升级） |
| `发布.py` | 一键发布：升版本 → 打包 → 推送源码 → 创建 Release → 上传安装包 |
| `NF Graphic图标.ico` | 应用图标 |

> 模型文件（ONNX，约 1 GB）与运行时（ODAFileConverter、字体）体积超出仓库限制，
> 不进入 Git 仓库，随 Release 安装包分发。

## 发布新版本

```bat
python 发布.py            :: 补丁位 +1，打包并发布
python 发布.py --part minor
python 发布.py --no-bump   :: 版本号不变，重新打包发布
```

首次运行会要求输入 GitHub Token（需 repo 权限），保存于本机 `.token`，不会上传。
