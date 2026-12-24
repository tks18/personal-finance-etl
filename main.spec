# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

spec_root = os.path.abspath(SPECPATH)
src_root = os.path.join(spec_root, 'src')
icon_path = os.path.join(src_root, 'personal_finance_etl', 'presentation', 'assets', 'logo.ico')
version_path = os.path.join(spec_root, 'version_info.txt')

datas = [
    (os.path.join(spec_root, 'README.md'), '.'),
    (os.path.join(src_root, 'personal_finance_etl', 'presentation', 'assets'), 'presentation/assets'),
]
datas += collect_data_files('personal_finance_etl')
datas += copy_metadata('personal-finance-etl')
binaries = []

hiddenimports = [
    'darkdetect',
    'win32timezone',
    'polars',
    'pyxirr',
    'yfinance',
    'customtkinter',
    'numpy',
    'pandas',
    'tomllib',
    'rich',
    'duckdb',
    'fastexcel',
    'filelock',
    'numba',
    'PIL',
]
hiddenimports += collect_submodules('personal_finance_etl')

a = Analysis(
    [os.path.join(spec_root, 'main.py')],
    pathex=[spec_root, src_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'scipy', 'notebook', 'nbconvert', 'nbformat',
        'jedi', 'IPython', 'tkinter.test', 'unittest',
        'PyQt5', 'PySide2', 'PySide6', 'PyQt6',
        'openpyxl', 'xlsxwriter', 'xlrd', 'pyxlsb', 'odf',
        'sqlalchemy', 'boto3', 'botocore', 's3fs', 'gcsfs', 'fsspec',
        'bokeh', 'plotly', 'altair', 'seaborn',
        'pytest', 'pdb', 'idlelib',
        'pydantic.v1', 'pydantic.tests', 'pydantic._internal.tests',
        'numba.tests', 'numpy.random.tests', 'numpy.core.tests', 'pandas.tests', 'pyarrow.tests',
        'pyarrow.flight', 'pyarrow.cuda', 'pyarrow.ganesha',
        'duckdb.tests', 'psutil.tests', 'cryptography',
        'PIL.ImageQt', 'PIL.ImageWebP',
        'mypy', 'mypyc', 'pyright', 'black', 'isort', 'ruff',
        'poethepoet', 'pyinstaller', 'tkreload', 'vulture',
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PFETL',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path,
    version=version_path,
)

exe_desktop = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PFETL Desktop',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path,
    version=version_path,
)

coll = COLLECT(
    exe_cli,
    exe_desktop,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PFETL',
    contents_directory='_internal',
)
