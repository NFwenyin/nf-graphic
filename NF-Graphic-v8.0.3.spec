# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

a = Analysis(
    ['E:/80TOOL/NF Graphic v8.0.3 源码.py'],
    pathex=[],
    binaries=[],
    datas=[('E:/80TOOL/sam_encoder.onnx', '.'),
           ('E:/80TOOL/sam_decoder_box.onnx', '.'),
           ('E:/80TOOL/hivision_modnet.onnx', '.'),
           ('E:/80TOOL/models/rmbg-2.0.onnx', '.'),
           ('E:/80TOOL/models/yolov8n-pose.onnx', '.'),
           ('E:/80TOOL/models/rvm_mobilenetv3_fp32.onnx', '.'),
           ('C:/Users/SM_SA/AppData/Local/Programs/Python/Python312/Lib/site-packages/mtcnnruntime/weights', 'mtcnnruntime/weights'),
           ('E:/80TOOL/运行时/fonts', '运行时/fonts')],
    hiddenimports=['onnxruntime', 'mtcnnruntime', 'cv2', 'PIL._tkinter_finder'],
    hookspath=['E:/80TOOL/hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pymupdf.layout', 'pymupdf.mupdf-devel', 'PIL._avif',
              'onnxruntime.transformers',
              'torch', 'torchvision', 'torchaudio', 'torchgen', 'functorch',
              'transformers', 'tokenizers', 'huggingface_hub', 'diffusers',
              'peft', 'accelerate', 'safetensors', 'sentencepiece',
              'onnx', 'ml_dtypes', 'triton',
              'pandas', 'sympy', 'mpmath', 'networkx',
              'gradio', 'gradio_client', 'polars', 'pyarrow', 'scipy',
              'pydub', 'fastapi', 'uvicorn', 'starlette', 'pydantic',
              'pydantic_core', 'websockets', 'httpx', 'anyio', 'aiofiles',
              'typer', 'rich', 'orjson', 'python_multipart',
              'semantic_version', 'ruff', 'fsspec', 'yaml', 'huggingface-hub',
              'webview', 'pywebview', 'clr', 'pythonnet', 'qtpy', 'bottle',
              'pytz', 'tzdata', 'backports', 'dateutil'],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

# 固定 exe 名（不带版本号）：增量更新只替换文件，快捷方式与启动路径保持稳定
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='NF Graphic',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['E:/80TOOL/NF Graphic图标.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='NF Graphic',
)
