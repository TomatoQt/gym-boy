# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['openpyxl', 'matplotlib.backends.backend_tkagg'],
    hookspath=[],
    hooksconfig={
        'matplotlib': {
            # 只打进实际用到的 TkAgg，避免多余后端
            'backends': 'TkAgg',
        },
    },
    runtime_hooks=[],
    excludes=[
        # 科学计算 / IDE 生态（本程序不用）
        'pandas', 'scipy', 'sklearn', 'skimage', 'IPython', 'notebook',
        'jupyter', 'jupyterlab', 'pytest', 'sphinx', 'tornado', 'zmq',
        'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'qtpy', 'plotly',
        'bokeh', 'panel', 'holoviews', 'dask', 'distributed', 'xarray',
        'statsmodels', 'numba', 'llvmlite', 'tables', 'h5py', 'sqlalchemy',
        'botocore', 'boto3', 'altair', 'nbconvert', 'rich', 'fsspec',
        'pyarrow', 'tensorflow', 'torch', 'cv2',
        # matplotlib 测试与样例
        'matplotlib.tests', 'matplotlib.testing',
        # 可选图像格式插件（不用也能跑）
        'PIL.ImageQt', 'PIL.SpiderImagePlugin',
    ],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure, optimize=2)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='GymBoy',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
