# -*- coding: utf-8 -*-
"""PyInstaller 启动入口：无控制台运行，并在启动失败时显示可读错误。"""

import os
from pathlib import Path
import sys
import traceback

# 必须在导入 GUI/CEA 之前设置，保证数据库只在首次计算时初始化。
os.environ["CEA_SKIP_INIT"] = "1"


def _report_fatal_error(details):
    log_path = None
    try:
        base_dir = Path(sys.executable).resolve().parent if getattr(
            sys, "frozen", False
        ) else Path(__file__).resolve().parent
        log_dir = base_dir / "logs"
        log_dir.mkdir(exist_ok=True)
        log_path = log_dir / "rocket_cea_error.log"
        log_path.write_text(details, encoding="utf-8")
    except OSError:
        pass

    if "--self-test" in sys.argv:
        return
    message = "火箭发动机性能计算程序启动失败。\n\n"
    if log_path is not None:
        message += "错误日志：\n%s\n\n" % log_path
    message += details[-3500:]
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("NASA CEA - 启动失败", message, parent=root)
        root.destroy()
    except Exception:
        # 极端情况下 Tk 本身不可用；日志仍会保留，便于排查。
        pass


def _run_self_test(gui_module, output_path):
    """打包完整性自检：真实创建 GUI、读取数据库并计算四种工况。"""
    app = gui_module.RocketCEAGui()
    app.withdraw()
    try:
        names, _thermo_path = gui_module.load_thermo_species()
        if len(names) < 2000:
            raise RuntimeError("thermo.lib 组元数量异常：%d" % len(names))
        result = gui_module.solve_rocket({
            "case_code": "SELFTEST", "reac_names": ["CH4", "O2(L)"],
            "T_reactant": [298.15, 90.17], "fuel_weights": [1.0, 0.0],
            "oxidant_weights": [0.0, 1.0], "of_values": [3.0, 3.5],
            "pc_values": [100.0, 300.0], "pi_p": [], "subar": [],
            "supar": [25.0, 68.0], "n_frz_values": [None], "iac": True,
            "transport": True, "trace_enabled": False, "trace": 1.0e-5,
            "mass_flow": 1.0,
        })
        if result["case_count"] != 4 or not result["cases"][0]["transport_rows"]:
            raise RuntimeError("多工况或输运参数自检未通过。")
        app._last_result = result
        app._display_result(result)
        app.update_idletasks()
        output_path.write_text(
            "SELF-TEST PASSED\nCEA %s\n组元数：%d\n收敛工况：%d\n%s\n" % (
                getattr(gui_module.cea, "__version__", "unknown"), len(names),
                result["case_count"], result["cases"][0]["case_label"]),
            encoding="utf-8",
        )
    finally:
        app.destroy()


def main():
    try:
        import rocket_cea_gui
        if "--self-test" in sys.argv:
            index = sys.argv.index("--self-test")
            if len(sys.argv) > index + 1:
                output_path = Path(sys.argv[index + 1]).resolve()
            else:
                output_path = Path(sys.executable).resolve().with_name("RocketCEA_selftest.txt")
            _run_self_test(rocket_cea_gui, output_path)
        else:
            rocket_cea_gui.main()
    except Exception:
        details = traceback.format_exc()
        try:
            print(details, file=sys.stderr)
        except Exception:
            pass
        _report_fatal_error(details)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
