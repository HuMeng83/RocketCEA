# -*- mode: python ; coding: utf-8 -*-
"""NASA CEA GUI 单文件 Windows 可执行程序的 PyInstaller 配置。"""

import os
from pathlib import Path

# 构建阶段只收集数据库，不让原生库在中文项目路径下自动初始化。
os.environ["CEA_SKIP_INIT"] = "1"

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules


# 构建脚本会传入项目目录；直接运行 spec 时默认使用当前目录。
project_dir = Path(os.environ.get("ROCKET_CEA_PROJECT_DIR", str(Path.cwd()))).resolve()
entry_script = project_dir / "rocket_cea_exe.py"

# CEA 没有现成 PyInstaller hook，显式收集扩展、数据库、DLL 和 Python 模块。
cea_datas = []
cea_binaries = []

import cea
cea_package = Path(cea.__file__).resolve().parent
for relative_dir in ("data", "share/cea"):
    source_dir = cea_package / relative_dir
    if source_dir.is_dir():
        cea_datas.append((str(source_dir), str(Path("cea") / relative_dir)))
# delvewheel 修补后的依赖放在同级 cea.libs 目录。
cea_libs_dir = cea_package.parent / "cea.libs"
if cea_libs_dir.is_dir():
    for dll in cea_libs_dir.glob("*.dll"):
        cea_binaries.append((str(dll), "cea.libs"))
cea_hiddenimports = collect_submodules("cea")

# NumPy 的加速 DLL 也必须进入单文件包。
numpy_binaries = collect_dynamic_libs("numpy")

a = Analysis(
    [str(entry_script)],
    pathex=[str(project_dir)],
    binaries=cea_binaries + numpy_binaries,
    datas=cea_datas,
    hiddenimports=cea_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib", "pandas", "PIL", "scipy", "PyQt5", "PyQt6",
        "PySide2", "PySide6", "IPython", "jupyter", "notebook",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="RocketCEA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
