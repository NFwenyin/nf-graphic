# NF Graphic

NF Graphic 是一款面向图文快印与办公场景的 Windows 桌面工具（Python + Tkinter + PyInstaller + Inno Setup），
集成 PDF 盖章、骑马钉拼版、PDF 拆分、红/蓝章抠图、二维码抠图、身份证抠图、证件照抠图、CAD 文件转换、
CDR 版本转换等功能。

## 下载安装

- 在本仓库 `Releases` 页面下载 `NF-Graphic-Setup.exe`（完整安装包）
- 当前分发方式：完整安装包覆盖安装升级，不使用增量更新

## 目录结构（仓库内统一英文文件名）

| 文件 | 说明 |
| --- | --- |
| `NF_Graphic_source.py` | 主程序源码 |
| `NF-Graphic-v6.41.0.spec` | PyInstaller 打包描述 |
| `NF-Graphic-v6.41.0-setup.iss` | Inno Setup 安装脚本 |
| `release.py` | 发布辅助脚本（打包 / 建 Release / 上传资产） |
| `NF-Graphic-icon.ico` | 应用图标 |

> 模型文件（ONNX，约 1 GB）与运行时（ODAFileConverter、字体）体积超出仓库限制，
> 不进入 Git 仓库，随 Release 安装包分发。

## 本地构建

```bat
python -m PyInstaller --noconfirm "NF Graphic v6.41.0.spec"
"C:\Program Files\Inno Setup 7\ISCC.exe" "NF Graphic v6.41.0 安装脚本.iss"
```

本地安装包命名为 `NF Graphic v6.41.0 安装版.exe`，保存在项目主目录。
