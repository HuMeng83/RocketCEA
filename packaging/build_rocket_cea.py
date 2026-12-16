# -*- coding: utf-8 -*-
"""重新构建 RocketCEA.exe。

在已安装 numpy、cea、pyinstaller 的 Python 环境中运行：
    python packaging/build_rocket_cea.py

产物：dist/RocketCEA.exe（64 位 Windows 单文件 GUI 程序）
"""

import os
from pathlib import Path
import sys


def main():
    project_dir = Path(__file__).resolve().parent.parent
    entry_script = project_dir / "rocket_cea_exe.py"
    spec_file = project_dir / "packaging" / "rocket_cea.spec"
    if not entry_script.is_file() or not spec_file.is_file():
        raise FileNotFoundError("请将本构建脚本放在项目 packaging 目录中。")

    try:
        import PyInstaller.__main__
    except ImportError as exc:
        raise SystemExit(
            "缺少 PyInstaller，请先执行：\n"
            "    python -m pip install pyinstaller\n"
            "然后重新运行本脚本。"
        ) from exc

    os.environ["ROCKET_CEA_PROJECT_DIR"] = str(project_dir)
    PyInstaller.__main__.run(
        [
            "--noconfirm",
            "--clean",
            "--distpath", str(project_dir / "dist"),
            "--workpath", str(project_dir / "packaging" / "build"),
            str(spec_file),
        ]
    )
    executable = project_dir / "dist" / "RocketCEA.exe"
    if executable.is_file():
        print("\n构建完成：%s" % executable)
        return 0
    print("构建未生成预期的可执行文件。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
