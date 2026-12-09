# -*- mode: python ; coding: utf-8 -*-
"""NF Graphic v9 打包配置（PySide6 界面 + 复用 PNG 引擎）"""

a = Analysis(
    ['E:/NF Graphic/v9/main.py'],
    pathex=['E:/NF Graphic/v9'],
    binaries=[],
    datas=[
        ('E:/NF Graphic/v9/nf_engine.py', '.'),
        ('E:/NF Graphic/sam_encoder.onnx', '.'),
        ('E:/NF Graphic/sam_decoder_box.onnx', '.'),
        ('E:/NF Graphic/hivision_modnet.onnx', '.'),
        ('E:/NF Graphic/models/rmbg-2.0-fp16.onnx', '.'),
        ('E:/NF Graphic/models/yolov8n-pose.onnx', '.'),
        ('E:/NF Graphic/models/rvm_mobilenetv3_fp32.onnx', '.'),
        ('C:/Users/SM_SA/AppData/Local/Programs/Python/Python312/Lib/site-packages/mtcnnruntime/weights',
         'mtcnnruntime/weights'),
        ('E:/NF Graphic/运行时/fonts', '运行时/fonts'),
        ('E:/NF Graphic/v9/NF Graphic 图标.png', '.'),
    ],
    hiddenimports=[
        # 界面
        'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets',
        # 版本号 + 自动更新：main.py 里是函数内 import，静态分析抓不到，
        # 必须显式列出，否则打包后 import 失败、版本号回退成兜底的 9.0.0
        'updater',
        # 引擎（以数据文件形式随包，需显式列出其依赖）
        'tkinter', 'tkinter.filedialog', 'tkinter.messagebox', 'tkinter.ttk',
        'tkinter.constants', 'tkinter.font', 'tkinter.colorchooser',
        'tkinter.simpledialog', 'tkinter.commondialog',
        'ctypes', 'ctypes.wintypes', '_ctypes',
        'PIL', 'PIL.Image', 'PIL.ImageTk', 'PIL.ImageDraw', 'PIL.ImageFont',
        'PIL.ImageEnhance', 'PIL.ImageOps', 'PIL.ImageFilter',
        'PIL.ImageChops', 'PIL.ImageStat', 'PIL.ImageColor', 'PIL.ImageMath',
        'PIL._imagingtk', 'PIL.PngImagePlugin', 'PIL.JpegImagePlugin',
        'PIL.WebPImagePlugin', 'PIL.BmpImagePlugin', 'PIL.GifImagePlugin',
        'winreg', 'concurrent.futures',
        'PIL._tkinter_finder',
        'cv2', 'numpy', 'fitz', 'pymupdf',
        'onnxruntime', 'mtcnnruntime', 'zxingcpp',
    ],
    hookspath=['E:/NF Graphic/hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pymupdf.layout', 'pymupdf.mupdf-devel', 'PIL._avif',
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
        'semantic_version', 'ruff', 'fsspec', 'yaml',
        'webview', 'pywebview', 'clr', 'pythonnet', 'bottle',
        'pytz', 'tzdata', 'backports', 'dateutil',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.Qt3DCore',
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
        'PySide6.QtMultimedia', 'PySide6.QtCharts', 'PySide6.QtDataVisualization',
        'PySide6.QtPdf', 'PySide6.QtSql', 'PySide6.QtTest',
    ],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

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
    icon=['E:/NF Graphic/v9/NF Graphic 图标.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='NF Graphic v9',
)
