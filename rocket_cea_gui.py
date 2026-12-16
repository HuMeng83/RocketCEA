# -*- coding: utf-8 -*-
"""
NASA CEA 火箭发动机性能计算 GUI（rocket 类型）。

直接运行：python rocket_cea_gui.py
依赖：numpy、cea，以及 Python 自带的 tkinter。

功能对齐 CEARUN 的 Rocket 流程：多反应物及质量/摩尔配比、压强和混合比
序列、三类出口条件、平衡/冻结流、IAC/FAC、离子和输运参数、Trace、
Omit/Only/Insert、报告与 CSV 导出。保留原有 CEA 组分规范写法查询功能。
"""

import csv
import ctypes
import math
import os
from pathlib import Path
import queue
import re
import struct
import sys
import threading
import traceback
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk


def enable_high_dpi_support():
    """在创建 Tk 窗口前启用高 DPI 感知。"""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_bool
        if set_context(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        if shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("user32").SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


enable_high_dpi_support()
os.environ.setdefault("CEA_SKIP_INIT", "1")

try:
    import numpy as np
    import cea
except ImportError as exc:
    np = None
    cea = None
    CEA_IMPORT_ERROR = exc
else:
    CEA_IMPORT_ERROR = None


G0 = 9.80665
_CEA_INITIALIZED = False

# (GUI 显示名称, thermo.lib 规范名称, 默认初温/K)
COMMON_FUELS = (
    ("CH4（甲烷）", "CH4", 298.15),
    ("LCH4（液甲烷）", "CH4(L)", 111.65),
    ("H2（气氢）", "H2", 298.15),
    ("LH2（液氢）", "H2(L)", 20.27),
    ("RP-1（煤油）", "RP-1", 298.15),
    ("N2H4（肼）", "N2H4(L)", 298.15),
    ("MMH（一甲基肼）", "CH6N2(L)", 298.15),
    ("UDMH（偏二甲肼）", "C2H8N2(L),UDMH", 298.15),
    ("C2H5OH（乙醇）", "C2H5OH(L)", 298.15),
)

COMMON_OXIDIZERS = (
    ("LOX（液氧）", "O2(L)", 90.17),
    ("GOX（气氧）", "O2", 298.15),
    ("Air（空气）", "Air", 298.15),
    ("N2O4（四氧化二氮）", "N2O4(L)", 298.15),
    ("H2O2（过氧化氢）", "H2O2(L)", 298.15),
    ("N2O（一氧化二氮）", "N2O", 298.15),
    ("F2（气氟）", "F2", 298.15),
    ("F2(L)（液氟）", "F2(L)", 85.02),
    ("Cl2（气氯）", "CL2", 298.15),
    ("Cl2(L)（液氯）", "CL2(L)", 239.12),
    ("NH4NO3(I)（硝酸铵）", "NH4NO3(I)", 298.15),
)

FLOW_OPTIONS = {
    "全程化学平衡流": None,
    "冻结流（从燃烧室起）": 1,
    "冻结流（从喉部起）": 2,
    "冻结流（NFZ=3）": 3,
    "冻结流（NFZ=4）": 4,
    "冻结流（NFZ=5）": 5,
}

PRESSURE_UNITS = {
    "bar": 1.0,
    "atm": 1.01325,
    "psia": 0.0689475729316836,
    "mmHg": 0.0013332236842105263,
}

RATIO_OPTIONS = {
    "O/F（氧化剂/燃料质量比）": "of",
    "%fuel（燃料质量百分比）": "pct_fuel",
    "phi（燃料/氧化剂质量当量比）": "phi",
    "r,eq.ratio（化学价当量比）": "req",
}

RATIO_LABELS = {"of": "O/F", "pct_fuel": "%fuel", "phi": "phi", "req": "r,eq"}
_SPLIT_RE = re.compile(r"[,，;；、\s]+")


def _as_array(values):
    return np.asarray(values, dtype=float).reshape(-1)


def _format_value(value, spec=".3f"):
    if value is None:
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(value):
        return str(value)
    return format(value, spec)


def _flow_description(n_frz):
    if n_frz is None:
        return "全程化学平衡流"
    names = {1: "燃烧室", 2: "喉部", 3: "第 1 个可选出口",
             4: "第 2 个可选出口", 5: "第 3 个可选出口"}
    return "冻结流（NFZ=%d，从%s起）" % (n_frz, names.get(n_frz, "指定站点"))


def _cea_data_directory():
    package_dir = Path(cea.__file__).resolve().parent
    for relative in ("share/cea", "data"):
        path = package_dir / relative
        if (path / "thermo.lib").is_file():
            return path
    raise FileNotFoundError("未在 cea 安装目录中找到 thermo.lib。")


def _initialize_cea():
    """用相对路径加载数据库，规避原生库对中文绝对路径的限制。"""
    global _CEA_INITIALIZED
    if _CEA_INITIALIZED:
        return
    if cea is None:
        raise RuntimeError("未导入 cea：%s" % CEA_IMPORT_ERROR)
    if cea.is_initialized():
        _CEA_INITIALIZED = True
        return
    data_dir = _cea_data_directory()
    old_cwd = os.getcwd()
    try:
        os.chdir(str(data_dir))
        cea.init(path=".")
    finally:
        os.chdir(old_cwd)
    _CEA_INITIALIZED = True


def load_thermo_species():
    """从二进制 thermo.lib 提取可直接输入的组元名称。"""
    if cea is None:
        raise RuntimeError("未导入 cea，无法定位 thermo.lib：%s" % CEA_IMPORT_ERROR)
    package_dir = Path(cea.__file__).resolve().parent
    candidates = (package_dir / "data" / "thermo.lib",
                  package_dir / "share" / "cea" / "thermo.lib")
    thermo_path = next((path for path in candidates if path.is_file()), None)
    if thermo_path is None:
        raise FileNotFoundError("未在 cea 安装目录中找到 data/thermo.lib。")

    data = thermo_path.read_bytes()
    names, seen, offset = [], set(), 0
    while offset + 8 <= len(data):
        record_length = struct.unpack_from("<i", data, offset)[0]
        record_start = offset + 4
        record_end = record_start + record_length
        if record_length < 0 or record_end + 4 > len(data):
            raise ValueError("thermo.lib 的记录结构不完整，无法读取组元名称。")
        trailer = struct.unpack_from("<i", data, record_end)[0]
        if trailer != record_length:
            raise ValueError("thermo.lib 的记录标记不匹配，无法读取组元名称。")
        if record_length in (111, 175, 319):
            raw_name = data[record_start:record_start + 15]
            if all(32 <= byte <= 126 for byte in raw_name):
                name = raw_name.decode("ascii").strip().lstrip("*")
                if name and name not in seen:
                    names.append(name)
                    seen.add(name)
        offset = record_end + 4
    if not names:
        raise ValueError("thermo.lib 中未提取到组元名称。")
    return names, thermo_path


def parse_number_list(text, label, minimum=0.0, strictly=True, max_count=None):
    tokens = [token for token in _SPLIT_RE.split(str(text).strip()) if token]
    if not tokens:
        raise ValueError("请至少输入一个%s。" % label)
    if max_count is not None and len(tokens) > max_count:
        raise ValueError("%s最多允许 %d 个。" % (label, max_count))
    values = []
    for index, token in enumerate(tokens, 1):
        try:
            value = float(token)
        except ValueError:
            raise ValueError("%s的第 %d 项“%s”不是有效数字。" % (label, index, token))
        if not math.isfinite(value):
            raise ValueError("%s必须是有限数字。" % label)
        if (strictly and value <= minimum) or (not strictly and value < minimum):
            relation = "大于" if strictly else "大于或等于"
            raise ValueError("%s必须%s %s。" % (label, relation, minimum))
        values.append(value)
    return values


def expand_number_series(low_text, high_text, step_text, label, max_count):
    try:
        low, high, step = (float(str(text).strip()) for text in
                           (low_text, high_text, step_text))
    except ValueError:
        raise ValueError("%s的低值、高值和步长都必须是有效数字。" % label)
    if not all(math.isfinite(value) for value in (low, high, step)):
        raise ValueError("%s的低值、高值和步长必须是有限数字。" % label)
    if low <= 0 or high <= 0:
        raise ValueError("%s的低值和高值必须大于 0。" % label)
    if high < low:
        raise ValueError("%s的高值不能小于低值。" % label)
    if step <= 0:
        raise ValueError("%s的步长必须大于 0。" % label)
    count = int(math.floor((high - low) / step + 1.0e-10)) + 1
    if count < 1 or count > max_count:
        raise ValueError("%s序列必须包含 1～%d 个点，当前为 %d 个。" %
                         (label, max_count, count))
    values = [low + index * step for index in range(count)]
    return [round(value, 12) for value in values]


def _optional_float(value, label):
    if value is None or str(value).strip() == "":
        return None
    try:
        result = float(str(value).strip())
    except ValueError:
        raise ValueError("%s必须是有效数字。" % label)
    if not math.isfinite(result):
        raise ValueError("%s必须是有限数字。" % label)
    return result


def _positive(value, label, minimum=0.0):
    result = _optional_float(value, label)
    if result is None or result <= minimum:
        raise ValueError("%s必须大于 %s。" % (label, minimum))
    return result


def _reactant_setup(params):
    names = list(params["reac_names"])
    temperatures = np.asarray(params["T_reactant"], dtype=float)
    if len(names) != len(temperatures) or not names:
        raise ValueError("组元名称与初温必须一一对应，且至少有一个组元。")
    if len(set(names)) != len(names):
        raise ValueError("同一个 CEA 组元名称只能出现一次；请合并重复组元。")
    if any(not str(name).strip() for name in names):
        raise ValueError("组元名称不能为空。")
    if np.any(~np.isfinite(temperatures)) or np.any(temperatures <= 0):
        raise ValueError("各组元初温必须是大于 0 的有限温度（K）。")

    enthalpies = params.get("reactant_enthalpies", [None] * len(names))
    if len(enthalpies) != len(names):
        raise ValueError("自定义焓值数量必须与组元数量一致。")
    species = []
    for name, temperature, enthalpy in zip(names, temperatures, enthalpies):
        enthalpy = _optional_float(enthalpy, "%s 的焓值" % name)
        if enthalpy is None:
            species.append(name)
        else:
            species.append(cea.Reactant(
                name=name, enthalpy=enthalpy, enthalpy_units="kJ/mol",
                temperature=float(temperature),
            ))
    return names, temperatures, species


def _mixture_weights(params, reac):
    count = len(params["reac_names"])
    if "fuel_weights" in params and "oxidant_weights" in params:
        fuel_raw = _as_array(params["fuel_weights"])
        oxid_raw = _as_array(params["oxidant_weights"])
    else:
        fuel_raw = np.zeros(count)
        oxid_raw = np.zeros(count)
        fuel_raw[0] = 1.0
        if count > 1:
            oxid_raw[1] = 1.0
    if len(fuel_raw) != count or len(oxid_raw) != count:
        raise ValueError("燃料和氧化剂权重数量必须与组元数量一致。")
    if np.any(~np.isfinite(fuel_raw)) or np.any(~np.isfinite(oxid_raw)):
        raise ValueError("组元相对含量必须是有限数字。")
    if np.any(fuel_raw < 0) or np.any(oxid_raw < 0):
        raise ValueError("组元相对含量不能为负数。")

    no_oxid = bool(params.get("no_oxid", False)) or not np.any(oxid_raw > 0)
    basis = params.get("reactant_basis", "weight")
    if basis not in ("weight", "mole"):
        raise ValueError("组元配比方式必须为质量或摩尔。")
    if no_oxid:
        combined = fuel_raw + oxid_raw
        if not np.any(combined > 0):
            raise ValueError("至少一个反应物的相对含量必须大于 0。")
        if basis == "mole":
            weights = reac.moles_to_weights(combined)
        else:
            weights = combined / combined.sum()
        return weights, weights.copy(), np.zeros(count), True

    if not np.any(fuel_raw > 0) or not np.any(oxid_raw > 0):
        raise ValueError("燃料和氧化剂都至少要有一个相对含量大于 0 的组元。")
    if basis == "mole":
        fuel_weights = reac.moles_to_weights(fuel_raw)
        oxid_weights = reac.moles_to_weights(oxid_raw)
    else:
        fuel_weights = fuel_raw / fuel_raw.sum()
        oxid_weights = oxid_raw / oxid_raw.sum()
    return None, fuel_weights, oxid_weights, False


def _ratio_cases(params, reac, fuel_weights, oxid_weights, no_oxid):
    if no_oxid:
        return [(None, None)]
    ratio_type = params.get("ratio_type", "of")
    if ratio_type not in RATIO_LABELS:
        raise ValueError("未知的氧化剂/燃料比例类型。")
    if "of_values" in params:
        ratio_values = list(params["of_values"])
    else:
        ratio_values = [params.get("of_ratio", 1.0)]
    if not ratio_values:
        raise ValueError("至少需要一个混合比。")
    cases = []
    for value in ratio_values:
        value = _positive(value, RATIO_LABELS[ratio_type])
        if ratio_type == "of":
            of_ratio = value
        elif ratio_type == "pct_fuel":
            if value >= 100:
                raise ValueError("%fuel 必须大于 0 且小于 100。")
            of_ratio = (100.0 - value) / value
        elif ratio_type == "phi":
            of_ratio = reac.weight_eq_ratio_to_of_ratio(
                oxid_weights, fuel_weights, value)
        else:
            of_ratio = reac.chem_eq_ratio_to_of_ratio(
                oxid_weights, fuel_weights, value)
        if not math.isfinite(of_ratio) or of_ratio <= 0:
            raise ValueError("混合比无法换算为有效的 O/F。")
        cases.append((value, float(of_ratio)))
    return cases


def _make_products(params, species, ions):
    omit = list(params.get("omit", []) or [])
    only = list(params.get("only", []) or [])
    if omit and only:
        raise ValueError("Omit 与 Only 不能同时使用；Insert 可与二者之一联用。")
    products = cea.Mixture(species, products_from_reactants=True,
                           omit=omit, ions=ions)
    if only:
        available = set(products.species_names)
        missing = [name for name in only if name not in available]
        if missing:
            raise ValueError("Only 中以下产物不在当前元素可形成的产物集合内：%s" %
                             ", ".join(missing))
        selected = [name for name in products.species_names if name in set(only)]
        if not selected:
            raise ValueError("Only 没有留下任何可计算产物。")
        products = cea.Mixture(selected, ions=ions)
    return products


def _station_layout(params, mach, ae_at, num_pts):
    iac = bool(params.get("iac", True))
    pi_p = list(params.get("pi_p", []) or [])
    subar = list(params.get("subar", []) or [])
    supar = list(params.get("supar", []) or [])
    active = list(range(num_pts)) if iac else [0] + list(range(2, num_pts))
    throat_original = int(active[int(np.argmin(np.abs(mach[active] - 1.0)))])
    kinds = {}
    cursor = throat_original + 1
    for kind, values in (("pressure_exit", pi_p), ("subsonic", subar),
                         ("exit", supar)):
        for value in values:
            if cursor < num_pts:
                kinds[cursor] = (kind, value)
            cursor += 1

    names, active_kinds = [], []
    for original in active:
        if iac and original == 0:
            name, kind = "燃烧室", "chamber"
        elif not iac and original == 0:
            name, kind = "喷注器", "injector"
        elif not iac and original == 2:
            name, kind = "燃烧室", "chamber"
        elif original == throat_original:
            name, kind = "喉部", "throat"
        elif original in kinds:
            kind, value = kinds[original]
            if kind == "pressure_exit":
                name = "出口 Pc/Pe=%.6g" % value
            elif kind == "subsonic":
                name = "亚声速 Ae/At=%.6g" % value
            else:
                name = "出口 Ae/At=%.6g" % value
        elif original < throat_original:
            name, kind = "亚声速 Ae/At=%.6g" % ae_at[original], "subsonic"
        else:
            name, kind = "出口 Ae/At=%.6g" % ae_at[original], "exit"
        names.append(name)
        active_kinds.append(kind)
    return active, throat_original, names, active_kinds


def _case_info(params, pc, ratio_value, of_ratio, n_frz, case_number):
    lines = ["工况 #%d    算例标识：%s" %
             (case_number, params.get("case_code", "ROCKET"))]
    if params.get("fuel_label"):
        lines.append("燃料：%s" % params["fuel_label"])
    if params.get("oxid_label"):
        lines.append("氧化剂：%s" % params["oxid_label"])
    lines.append("反应物：%s" % " + ".join(params["reac_names"]))
    lines.append("各组元初温：%s K" % ", ".join(
        "%.6g" % value for value in params["T_reactant"]))
    lines.append("组元相对含量基准：%s" %
                 ("摩尔" if params.get("reactant_basis") == "mole" else "质量"))
    if of_ratio is None:
        lines.append("不区分燃料/氧化剂；不使用 O/F。")
    else:
        ratio_type = params.get("ratio_type", "of")
        lines.append("%s 输入：%s；换算 O/F：%.8g" %
                     (RATIO_LABELS[ratio_type], _format_value(ratio_value, ".8g"),
                      of_ratio))
    lines.append("燃烧室压强：%.8g bar（%.8g MPa）" % (pc, pc / 10.0))
    lines.append("Pc/Pe：%s" % (", ".join("%.8g" % v for v in params.get("pi_p", []))
                                  or "未指定"))
    lines.append("亚声速 Ae/At：%s" %
                 (", ".join("%.8g" % v for v in params.get("subar", [])) or "未指定"))
    lines.append("超声速 Ae/At：%s" %
                 (", ".join("%.8g" % v for v in params.get("supar", [])) or "未指定"))
    iac = bool(params.get("iac", True))
    lines.append("燃烧室模型：%s    流动假设：%s" %
                 ("无限大燃烧室（IAC）" if iac else "有限面积燃烧室（FAC）",
                  _flow_description(n_frz)))
    if not iac:
        fac_kind = params.get("fac_kind", "ac_at")
        lines.append("FAC 输入：%s = %s" %
                     ("Ac/At" if fac_kind == "ac_at" else "质量流率/燃烧室面积 (kg/s-m²)",
                      params.get("fac_value")))
    mass_flow = params.get("mass_flow", params.get("mdot"))
    if mass_flow is not None and iac:
        lines.append("总质量流量：%.8g kg/s（用于出口绝对推力）" % mass_flow)
    elif params.get("mass_flow") is not None:
        lines.append("总质量流量：%.8g kg/s（用于出口绝对推力）" % params["mass_flow"])
    lines.append("输运参数：%s    离子产物：%s    产物分数：%s" %
                 ("计算" if params.get("transport") else "不计算",
                  "考虑" if params.get("ions") else "不考虑",
                  "质量分数" if params.get("fraction_basis", "mole") == "mass" else "摩尔分数"))
    lines.append("计算状态：收敛；FAC 的无限面积参考点不列入网页式结果表。")
    return "\n".join(lines)


def _build_case_report(info, station_names, state_rows, performance_rows,
                       transport_rows, species_rows, trace_species, fraction_label,
                       threshold):
    lines = ["=" * 92, " NASA CEA 火箭发动机性能计算报告", "=" * 92, info, ""]

    def append_table(title, rows):
        lines.extend([title, "-" * 92])
        if not station_names:
            lines.append("无站点结果。")
            return
        lines.append("%-28s" % "参数\\站点" +
                     "".join("%20s" % name for name in station_names))
        for label, values, spec in rows:
            lines.append("%-28s" % label + "".join(
                "%20s" % _format_value(value, spec) for value in values))
        lines.append("")

    append_table("一、站点状态参数", state_rows)
    if transport_rows:
        append_table("二、输运参数", transport_rows)
    append_table("三、性能参数" if transport_rows else "二、性能参数", performance_rows)
    lines.extend(["产物%s（仅列出 > %s）" % (fraction_label, _format_value(threshold, ".1g")),
                  "-" * 92])
    if species_rows:
        lines.append("%-28s" % "组分" +
                     "".join("%20s" % name for name in station_names))
        for species, values, spec in species_rows:
            lines.append("%-28s" % species + "".join(
                "%20s" % _format_value(value, spec) for value in values))
    else:
        lines.append("没有高于显示阈值的产物组分。")
    if trace_species:
        lines.extend(["", "低于阈值的产物：" + ", ".join(trace_species)])
    lines.extend(["", "说明：Isp 秒数按 g0 = 9.80665 m/s² 换算；绝对推力仅在超声速出口显示。", ""])
    return "\n".join(lines)


def _solve_one(params, pc, ratio_value, of_ratio, n_frz, case_number,
               reac, species, temperatures, fuel_weights, oxid_weights, no_oxid):
    if no_oxid:
        weights = fuel_weights
    else:
        weights = reac.of_ratio_to_weights(oxid_weights, fuel_weights, of_ratio)
    hc = params.get("hc_override")
    if hc is not None:
        hc = _optional_float(hc, "h/R")
    else:
        hc = reac.calc_property(cea.ENTHALPY, weights, temperatures) / cea.R
    tc = params.get("tc_assigned")
    if tc is not None:
        tc = _positive(tc, "指定燃烧温度 Tc")
    tc_est = _positive(params.get("tc_est", 3800.0), "燃烧温度估计值")

    ions = bool(params.get("ions", False))
    products = _make_products(params, species, ions)
    trace_enabled = bool(params.get("trace_enabled", False))
    threshold = _positive(params.get("trace", 1.0e-5), "Trace") if trace_enabled else 1.0e-5
    solver = cea.RocketSolver(
        products, reactants=reac, transport=bool(params.get("transport", False)),
        ions=ions, trace=threshold if trace_enabled else -1.0,
        insert=list(params.get("insert", []) or []),
    )
    solution = cea.RocketSolution(solver)
    iac = bool(params.get("iac", True))
    mdot = None
    ac_at = None
    if not iac:
        if n_frz is not None:
            raise ValueError("有限面积燃烧室（FAC）仅支持化学平衡流。")
        fac_kind = params.get("fac_kind")
        fac_value = params.get("fac_value")
        if fac_kind is None:
            if params.get("ac_at") is not None:
                fac_kind, fac_value = "ac_at", params.get("ac_at")
            elif params.get("mdot") is not None:
                fac_kind, fac_value = "mdot", params.get("mdot")
        if fac_kind == "ac_at":
            ac_at = _positive(fac_value, "Ac/At")
        elif fac_kind == "mdot":
            mdot = _positive(fac_value, "FAC 质量流率/燃烧室面积")
        else:
            raise ValueError("FAC 必须指定 Ac/At 或质量流率/燃烧室面积。")

    solver.solve(
        solution, weights, pc,
        pi_p=list(params.get("pi_p", []) or []) or None,
        subar=list(params.get("subar", []) or []) or None,
        supar=list(params.get("supar", []) or []) or None,
        iac=iac, n_frz=n_frz, hc=hc, tc=tc, mdot=mdot, ac_at=ac_at,
        tc_est=tc_est,
    )
    if not solution.converged:
        raise RuntimeError("CEA 求解未收敛（last_error=%s）。" % solution.last_error)

    num_pts = int(solution.num_pts)
    arrays = {name: _as_array(getattr(solution, name)) for name in (
        "P", "T", "density", "volume", "enthalpy", "energy", "gibbs_energy",
        "entropy", "M", "MW", "gamma_s", "cp_eq", "cp_fr", "cv_eq", "cv_fr",
        "Mach", "sonic_velocity", "ae_at", "c_star", "coefficient_of_thrust",
        "Isp_vacuum", "Isp",
    )}
    active, throat_original, station_names, station_kinds = _station_layout(
        params, arrays["Mach"], arrays["ae_at"], num_pts)
    for key in arrays:
        arrays[key] = arrays[key][active]
    throat_index = active.index(throat_original)
    calories = params.get("energy_units", "si") == "calories"
    heat_factor = 1.0 / 4.184 if calories else 1.0
    heat_unit = "cal/g" if calories else "kJ/kg"
    heat_k_unit = "cal/(g·K)" if calories else "kJ/(kg·K)"
    state_rows = [
        ("P (bar)", arrays["P"].tolist(), ".5f"),
        ("T (K)", arrays["T"].tolist(), ".2f"),
        ("密度 (kg/m³)", arrays["density"].tolist(), ".6g"),
        ("比容 (m³/kg)", arrays["volume"].tolist(), ".6g"),
        ("H (%s)" % heat_unit, (arrays["enthalpy"] * heat_factor).tolist(), ".4f"),
        ("U (%s)" % heat_unit, (arrays["energy"] * heat_factor).tolist(), ".4f"),
        ("G (%s)" % heat_unit, (arrays["gibbs_energy"] * heat_factor).tolist(), ".4f"),
        ("S (%s)" % heat_k_unit, (arrays["entropy"] * heat_factor).tolist(), ".5f"),
        ("M (1/n) (g/mol)", arrays["M"].tolist(), ".4f"),
        ("平均摩尔质量 MW (g/mol)", arrays["MW"].tolist(), ".4f"),
        ("Cp_eq (%s)" % heat_k_unit, (arrays["cp_eq"] * heat_factor).tolist(), ".5f"),
        ("Cp_fr (%s)" % heat_k_unit, (arrays["cp_fr"] * heat_factor).tolist(), ".5f"),
        ("Cv_eq (%s)" % heat_k_unit, (arrays["cv_eq"] * heat_factor).tolist(), ".5f"),
        ("Cv_fr (%s)" % heat_k_unit, (arrays["cv_fr"] * heat_factor).tolist(), ".5f"),
        ("等熵指数 gamma_s", arrays["gamma_s"].tolist(), ".5f"),
        ("声速 (m/s)", arrays["sonic_velocity"].tolist(), ".2f"),
        ("马赫数 Ma", arrays["Mach"].tolist(), ".5f"),
    ]
    transport_rows = []
    if params.get("transport"):
        for name in ("viscosity", "conductivity_eq", "conductivity_fr", "Pr_eq", "Pr_fr"):
            arrays[name] = _as_array(getattr(solution, name))[active]
        transport_rows = [
            ("黏度 (mP，毫泊)", arrays["viscosity"].tolist(), ".5f"),
            ("平衡导热系数 (mW/(cm·K))", arrays["conductivity_eq"].tolist(), ".5f"),
            ("冻结导热系数 (mW/(cm·K))", arrays["conductivity_fr"].tolist(), ".5f"),
            ("平衡 Pr", arrays["Pr_eq"].tolist(), ".5f"),
            ("冻结 Pr", arrays["Pr_fr"].tolist(), ".5f"),
        ]

    mass_flow = params.get("mass_flow")
    if mass_flow is None and iac:
        mass_flow = params.get("mdot")
    if mass_flow is not None:
        mass_flow = _positive(mass_flow, "总质量流量")
    thrust_vac, thrust_sl = [], []
    for index, kind in enumerate(station_kinds):
        is_exit = kind in ("exit", "pressure_exit") and arrays["Mach"][index] > 1.0
        if mass_flow is not None and is_exit:
            thrust_vac.append(mass_flow * float(arrays["Isp_vacuum"][index]) / 1000.0)
            thrust_sl.append(mass_flow * float(arrays["Isp"][index]) / 1000.0)
        else:
            thrust_vac.append(None)
            thrust_sl.append(None)

    performance_rows = [
        ("Ae/At", arrays["ae_at"].tolist(), ".5f"),
        ("c* (m/s)", arrays["c_star"].tolist(), ".2f"),
        ("Cf 推力系数", arrays["coefficient_of_thrust"].tolist(), ".5f"),
        ("Isp 真空 (m/s)", arrays["Isp_vacuum"].tolist(), ".2f"),
        ("Isp 真空 (s)", (arrays["Isp_vacuum"] / G0).tolist(), ".2f"),
        ("Isp 海平面 (m/s)", arrays["Isp"].tolist(), ".2f"),
        ("Isp 海平面 (s)", (arrays["Isp"] / G0).tolist(), ".2f"),
    ]
    if mass_flow is not None:
        performance_rows.extend([
            ("真空推力 F (kN)", thrust_vac, ".3f"),
            ("海平面推力 F (kN)", thrust_sl, ".3f"),
        ])

    fraction_basis = params.get("fraction_basis", "mole")
    fractions = solution.mass_fractions if fraction_basis == "mass" else solution.mole_fractions
    species_rows, trace_species = [], []
    for species_name, values in fractions.items():
        fraction_array = _as_array(values)[active]
        if np.any(fraction_array > threshold):
            species_rows.append((species_name, fraction_array.tolist(), ".6g"))
        else:
            trace_species.append(species_name)
    species_rows.sort(key=lambda item: max(item[1]), reverse=True)
    trace_species.sort()

    summary_rows = []
    for index, station in enumerate(station_names):
        summary_rows.append((
            station, float(arrays["ae_at"][index]), float(arrays["c_star"][index]),
            float(arrays["coefficient_of_thrust"][index]),
            float(arrays["Isp_vacuum"][index] / G0), float(arrays["Isp"][index] / G0),
            thrust_vac[index], thrust_sl[index],
        ))
    info = _case_info(params, pc, ratio_value, of_ratio, n_frz, case_number)
    fraction_label = "质量分数" if fraction_basis == "mass" else "摩尔分数"
    report = _build_case_report(info, station_names, state_rows, performance_rows,
                                transport_rows, species_rows, trace_species,
                                fraction_label, threshold)
    case_label = "#%03d | pc=%.6g bar | %s | %s" % (
        case_number, pc, "单元/不分燃料氧化剂" if of_ratio is None else "O/F=%.6g" % of_ratio,
        "平衡" if n_frz is None else "冻结 NFZ=%d" % n_frz)
    raw_rows = []
    for index, station in enumerate(station_names):
        row = {
            "工况": case_label, "算例标识": params.get("case_code", "ROCKET"),
            "Pc (bar)": pc, "O/F": of_ratio, "流动假设": _flow_description(n_frz),
            "站点": station,
        }
        for label, values, _spec in state_rows + transport_rows + performance_rows:
            row[label] = values[index]
        for species_name, values, _spec in species_rows:
            row["%s：%s" % (fraction_label, species_name)] = values[index]
        raw_rows.append(row)
    return {
        "case_number": case_number, "case_label": case_label, "pc": pc,
        "ratio_value": ratio_value, "of_ratio": of_ratio, "n_frz": n_frz,
        "info": info, "stations": station_names, "station_kinds": station_kinds,
        "state_rows": state_rows, "transport_rows": transport_rows,
        "performance_rows": performance_rows, "species_rows": species_rows,
        "summary_rows": summary_rows, "report": report, "raw_rows": raw_rows,
        "throat_index": throat_index, "threshold": threshold,
        "fraction_basis": fraction_basis, "trace_species": trace_species,
    }


def solve_rocket(params):
    """执行单个或多个火箭工况；保留原脚本的单工况参数键。"""
    if cea is None or np is None:
        raise RuntimeError("当前环境无法导入 numpy 或 cea：%s" % CEA_IMPORT_ERROR)
    _initialize_cea()
    names, temperatures, species = _reactant_setup(params)
    reac = cea.Mixture(species, ions=bool(params.get("ions", False)))
    _weights, fuel_weights, oxid_weights, no_oxid = _mixture_weights(params, reac)
    ratio_cases = _ratio_cases(params, reac, fuel_weights, oxid_weights, no_oxid)
    pressures = list(params.get("pc_values", [params.get("pc", 100.0)]))
    if not pressures:
        raise ValueError("至少需要一个燃烧室压强。")
    pressures = [_positive(value, "燃烧室压强") for value in pressures]
    if "n_frz_values" in params:
        flow_values = list(params["n_frz_values"])
    else:
        flow_values = [params.get("n_frz")]
    if not flow_values:
        raise ValueError("至少选择化学平衡或冻结流之一。")
    for value in flow_values:
        if value is not None and value not in (1, 2, 3, 4, 5):
            raise ValueError("NFZ 只能是 1、2、3、4 或 5。")
    if not params.get("iac", True) and any(value is not None for value in flow_values):
        raise ValueError("有限面积燃烧室（FAC）仅支持化学平衡流，请取消冻结流。")

    # 先校验所有出口值，避免长批量计算进行到一半才报错。
    for key, label, minimum, strictly in (
        ("pi_p", "Pc/Pe", 1.0, True),
        ("subar", "亚声速 Ae/At", 1.0, True),
        ("supar", "超声速 Ae/At", 1.0, True),
    ):
        values = list(params.get(key, []) or [])
        for value in values:
            _positive(value, label, minimum)
        params[key] = values

    cases = []
    case_number = 0
    for pc in pressures:
        for ratio_value, of_ratio in ratio_cases:
            for n_frz in flow_values:
                case_number += 1
                try:
                    case = _solve_one(
                        params, pc, ratio_value, of_ratio, n_frz, case_number,
                        reac, species, temperatures, fuel_weights, oxid_weights, no_oxid,
                    )
                except Exception as exc:
                    raise RuntimeError("工况 #%d（pc=%.8g bar，O/F=%s，%s）计算失败：%s" % (
                        case_number, pc, "—" if of_ratio is None else "%.8g" % of_ratio,
                        _flow_description(n_frz), str(exc))) from exc
                cases.append(case)

    combined_info = (
        "NASA CEA %s · rocket 类型 · 共 %d 个收敛工况\n" %
        (getattr(cea, "__version__", ""), len(cases)) +
        "反应物：%s\n" % " + ".join(names) +
        "产物选项：Omit=%s；Only=%s；Insert=%s\n" % (
            ", ".join(params.get("omit", []) or []) or "无",
            ", ".join(params.get("only", []) or []) or "无",
            ", ".join(params.get("insert", []) or []) or "无") +
        "Trace 显示阈值：%s；输运参数：%s；离子产物：%s" % (
            params.get("trace", 1.0e-5) if params.get("trace_enabled") else "1e-5（默认）",
            "是" if params.get("transport") else "否",
            "是" if params.get("ions") else "否")
    )
    report = combined_info + "\n\n" + "\n".join(case["report"] for case in cases)
    result = {
        "info": combined_info, "cases": cases, "report": report,
        "case_count": len(cases), "raw_rows": [row for case in cases for row in case["raw_rows"]],
    }
    # 原有调用方在单工况下仍可直接读取这些字段。
    first = cases[0]
    for key in ("stations", "state_rows", "performance_rows", "species_rows",
                "summary_rows", "transport_rows"):
        result[key] = first[key]
    return result


def export_csv(result, path):
    """以 UTF-8 BOM 输出长表，便于 Excel 和其他表格软件直接使用。"""
    rows = result.get("raw_rows", [])
    if not rows:
        raise ValueError("没有可导出的计算结果。")
    preferred = ["工况", "算例标识", "Pc (bar)", "O/F", "流动假设", "站点"]
    fields = preferred + [key for row in rows for key in row if key not in preferred]
    fields = list(dict.fromkeys(fields))
    with open(path, "w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class RocketCEAGui(tk.Tk):
    BG = "#f4f6f8"
    FG = "#1f2933"
    MUTED = "#667085"
    ACCENT = "#1769aa"
    FONT_FAMILY = "Microsoft YaHei UI"
    FONT_SIZE = 14
    SMALL_FONT_SIZE = 13
    TITLE_FONT_SIZE = 23

    def __init__(self):
        super().__init__()
        self.title("NASA CEA 火箭发动机性能计算")
        self._dpi_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        if screen_width >= 2560 and screen_height >= 1440:
            window_width, window_height = 2560, 1440
        else:
            window_width = min(2560, max(1100, screen_width - 80))
            window_height = min(1440, max(720, screen_height - 80))
        self.geometry("%dx%d+%d+%d" % (
            window_width, window_height, max(0, (screen_width - window_width) // 2),
            max(0, (screen_height - window_height) // 2)))
        self.minsize(min(1280, window_width), min(850, window_height))
        self.configure(bg=self.BG)

        self._running = False
        self._closing = False
        self._last_result = None
        self._result_queue = queue.Queue()
        self._thermo_names = []
        self._thermo_loaded = False
        self.thermo_tab = None
        self.thermo_tree = None
        self._search_entry = None

        self._configure_style()
        self._create_variables()
        self._build_ui()
        self._on_mode_change()
        self._on_no_oxid_change()
        self._on_combustor_change()
        self._clear_results()
        self.bind("<Control-Return>", lambda _event: self._start_calculation())
        self.bind("<F5>", lambda _event: self._start_calculation())
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _px(self, value):
        return max(1, int(round(value * self._dpi_scale)))

    def _configure_style(self):
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(font_name).configure(
                    family=self.FONT_FAMILY, size=self.FONT_SIZE)
            except tk.TclError:
                pass
        self.option_add("*TCombobox*Listbox.font", (self.FONT_FAMILY, self.FONT_SIZE))
        default_font = (self.FONT_FAMILY, self.FONT_SIZE)
        small_font = (self.FONT_FAMILY, self.SMALL_FONT_SIZE)
        style.configure("TFrame", background=self.BG)
        style.configure("TLabel", background=self.BG, foreground=self.FG, font=default_font)
        style.configure("TLabelframe", background=self.BG)
        style.configure("TLabelframe.Label", background=self.BG, foreground=self.FG,
                        font=(self.FONT_FAMILY, self.FONT_SIZE, "bold"))
        style.configure("Title.TLabel", font=(self.FONT_FAMILY, self.TITLE_FONT_SIZE, "bold"),
                        foreground="#123b5d", background=self.BG)
        for name in ("Subtitle.TLabel", "Hint.TLabel"):
            style.configure(name, foreground=self.MUTED, background=self.BG, font=small_font)
        style.configure("TButton", font=default_font, padding=(self._px(10), self._px(7)))
        style.configure("Accent.TButton", font=(self.FONT_FAMILY, self.FONT_SIZE, "bold"),
                        foreground="white", background=self.ACCENT,
                        padding=(self._px(13), self._px(9)))
        style.map("Accent.TButton", background=[("active", "#125588"), ("disabled", "#8ea9bd")],
                  foreground=[("disabled", "#eef2f5")])
        style.configure("TEntry", font=default_font, fieldbackground="white")
        style.configure("TCombobox", font=default_font, fieldbackground="white")
        style.configure("TCheckbutton", background=self.BG, font=default_font)
        style.configure("TRadiobutton", background=self.BG, font=default_font)
        style.configure("TNotebook", background=self.BG, borderwidth=0)
        style.configure("TNotebook.Tab", font=default_font,
                        padding=(self._px(12), self._px(9)))
        style.configure("Treeview", font=default_font, rowheight=self._px(39),
                        background="white", fieldbackground="white")
        style.configure("Treeview.Heading", font=(self.FONT_FAMILY, self.FONT_SIZE, "bold"),
                        padding=(self._px(6), self._px(7)))

    def _create_variables(self):
        self.case_var = tk.StringVar(value="ROCKET")
        self.mode_var = tk.StringVar(value="common")
        self.no_oxid_var = tk.BooleanVar(value=False)
        self.reactant_basis_var = tk.StringVar(value="质量相对含量（wt%）")
        self.fuel_common_var = tk.StringVar(value=COMMON_FUELS[0][0])
        self.oxid_common_var = tk.StringVar(value=COMMON_OXIDIZERS[0][0])
        self.fuel_custom_var = tk.StringVar(value="CH4")
        self.oxid_custom_var = tk.StringVar(value="O2(L)")
        self.fuel_temp_var = tk.StringVar(value="298.15")
        self.oxid_temp_var = tk.StringVar(value="90.17")
        self.component_role_var = tk.StringVar(value="燃料")
        self.component_name_var = tk.StringVar(value="CH4")
        self.component_amount_var = tk.StringVar(value="100")
        self.component_temp_var = tk.StringVar(value="298.15")
        self.component_enthalpy_var = tk.StringVar(value="")

        self.pc_input_mode_var = tk.StringVar(value="list")
        self.pc_var = tk.StringVar(value="300")
        self.pc_unit_var = tk.StringVar(value="bar")
        self.pc_low_var = tk.StringVar(value="100")
        self.pc_high_var = tk.StringVar(value="300")
        self.pc_step_var = tk.StringVar(value="100")
        self.ratio_type_var = tk.StringVar(value=list(RATIO_OPTIONS)[0])
        self.of_input_mode_var = tk.StringVar(value="list")
        self.of_var = tk.StringVar(value="3.5")
        self.of_low_var = tk.StringVar(value="2.0")
        self.of_high_var = tk.StringVar(value="4.0")
        self.of_step_var = tk.StringVar(value="0.5")
        self.pi_p_var = tk.StringVar(value="")
        self.subar_var = tk.StringVar(value="")
        self.supar_var = tk.StringVar(value="25.0, 68.0")
        self.equilibrium_var = tk.BooleanVar(value=True)
        self.frozen_var = tk.BooleanVar(value=False)
        self.nfz_var = tk.IntVar(value=2)
        self.combustor_var = tk.StringVar(value="iac")
        self.fac_kind_var = tk.StringVar(value="ac_at")
        self.fac_value_var = tk.StringVar(value="1.58")
        self.mdot_var = tk.StringVar(value="")

        self.fraction_var = tk.StringVar(value="摩尔分数")
        self.energy_units_var = tk.StringVar(value="SI（kJ/kg）")
        self.transport_var = tk.BooleanVar(value=False)
        self.ions_var = tk.BooleanVar(value=False)
        self.trace_enabled_var = tk.BooleanVar(value=False)
        self.trace_var = tk.StringVar(value="1e-5")
        self.omit_var = tk.StringVar(value="")
        self.only_var = tk.StringVar(value="")
        self.insert_var = tk.StringVar(value="")
        self.tc_est_var = tk.StringVar(value="3800")
        self.tc_assigned_var = tk.StringVar(value="")
        self.hc_override_var = tk.StringVar(value="")
        self.result_case_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="就绪")
        self.thermo_search_var = tk.StringVar()
        self.thermo_count_var = tk.StringVar(value="")
        self.thermo_source_var = tk.StringVar(value="")

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 8))
        ttk.Label(header, text="火箭发动机性能计算", style="Title.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(header, text="NASA CEA · rocket · CEARUN 功能 · Ctrl+Enter / F5 计算",
                  style="Subtitle.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 0))

        main = ttk.Frame(self)
        main.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 12))
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)
        input_host = ttk.Frame(main)
        input_host.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        input_host.columnconfigure(0, weight=1)
        input_host.rowconfigure(0, weight=1)
        self.input_canvas = tk.Canvas(input_host, background=self.BG, highlightthickness=0,
                                      borderwidth=0, width=self._px(600))
        self.input_canvas.grid(row=0, column=0, sticky="nsew")
        self.input_scrollbar = ttk.Scrollbar(input_host, orient="vertical",
                                             command=self.input_canvas.yview)
        input_panel = ttk.Frame(self.input_canvas)
        input_panel.columnconfigure(0, weight=1)
        self._input_panel = input_panel
        self._input_window = self.input_canvas.create_window((0, 0), window=input_panel, anchor="nw")
        self.input_canvas.configure(yscrollcommand=self.input_scrollbar.set)
        self.input_canvas.bind("<Configure>", self._resize_input_panel)
        input_panel.bind("<Configure>", lambda _event: self._update_input_scroll_region())
        self._build_input_panel(input_panel)
        self._bind_input_mousewheel(input_host)
        self._update_input_scroll_region()

        result_panel = ttk.Frame(main)
        result_panel.grid(row=0, column=1, sticky="nsew")
        result_panel.columnconfigure(0, weight=1)
        result_panel.rowconfigure(1, weight=1)
        self._build_result_panel(result_panel)

    def _resize_input_panel(self, event):
        self.input_canvas.itemconfigure(self._input_window, width=event.width)
        self._update_input_scroll_region()

    def _update_input_scroll_region(self):
        content_height = self._input_panel.winfo_reqheight()
        canvas_height = max(1, self.input_canvas.winfo_height())
        self.input_canvas.configure(scrollregion=(
            0, 0, self._input_panel.winfo_reqwidth(), content_height))
        needs_scroll = content_height > canvas_height + 1
        visible = bool(self.input_scrollbar.winfo_manager())
        if needs_scroll and not visible:
            self.input_scrollbar.grid(row=0, column=1, sticky="ns")
        elif not needs_scroll and visible:
            self.input_scrollbar.grid_remove()
            self.input_canvas.yview_moveto(0.0)

    def _bind_input_mousewheel(self, widget):
        widget.bind("<MouseWheel>", self._on_input_mousewheel, add="+")
        for child in widget.winfo_children():
            self._bind_input_mousewheel(child)

    def _on_input_mousewheel(self, event):
        if not self.input_scrollbar.winfo_manager():
            return None
        steps = max(1, abs(int(event.delta)) // 120)
        self.input_canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")
        return "break"

    def _build_input_panel(self, parent):
        prop = ttk.LabelFrame(parent, text="1. 算例与推进剂组元", padding=11)
        prop.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        prop.columnconfigure(1, weight=1)
        ttk.Label(prop, text="算例标识").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(prop, textvariable=self.case_var, width=22).grid(row=0, column=1, sticky="ew", pady=3)
        ttk.Radiobutton(prop, text="常见组分", value="common", variable=self.mode_var,
                        command=self._on_mode_change).grid(row=1, column=0, sticky="w")
        ttk.Radiobutton(prop, text="自定义/多组元", value="custom", variable=self.mode_var,
                        command=self._on_mode_change).grid(row=1, column=1, sticky="w")
        ttk.Checkbutton(prop, text="不区分燃料/氧化剂（氧化剂 None）",
                        variable=self.no_oxid_var, command=self._on_no_oxid_change).grid(
                            row=2, column=0, columnspan=2, sticky="w", pady=(4, 2))

        self.common_frame = ttk.Frame(prop)
        self.common_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.common_frame.columnconfigure(1, weight=1)
        self.common_frame.columnconfigure(3, weight=1)
        ttk.Label(self.common_frame, text="燃料").grid(row=0, column=0, sticky="w", pady=3)
        self.fuel_box = ttk.Combobox(self.common_frame, textvariable=self.fuel_common_var,
                                     values=[item[0] for item in COMMON_FUELS], state="readonly")
        self.fuel_box.grid(row=0, column=1, columnspan=3, sticky="ew", pady=3)
        self.fuel_box.bind("<<ComboboxSelected>>", lambda _e: self._on_component_selected("fuel"))
        ttk.Label(self.common_frame, text="氧化剂").grid(row=1, column=0, sticky="w", pady=3)
        self.oxid_box = ttk.Combobox(self.common_frame, textvariable=self.oxid_common_var,
                                     values=[item[0] for item in COMMON_OXIDIZERS], state="readonly")
        self.oxid_box.grid(row=1, column=1, columnspan=3, sticky="ew", pady=3)
        self.oxid_box.bind("<<ComboboxSelected>>", lambda _e: self._on_component_selected("oxid"))
        ttk.Label(self.common_frame, text="燃料 T (K)").grid(row=2, column=0, sticky="w")
        ttk.Entry(self.common_frame, textvariable=self.fuel_temp_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 8))
        ttk.Label(self.common_frame, text="氧化剂 T (K)").grid(row=2, column=2, sticky="w")
        self.oxid_temp_entry = ttk.Entry(self.common_frame, textvariable=self.oxid_temp_var)
        self.oxid_temp_entry.grid(row=2, column=3, sticky="ew")

        self.custom_frame = ttk.Frame(prop)
        self.custom_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.custom_frame.columnconfigure(0, weight=1)
        mixture_frame, self.component_tree = self._make_tree_widget(
            self.custom_frame, ("role", "name", "amount", "temperature", "enthalpy"),
            ("类别", "CEA 名称（白底）", "相对含量", "T (K)", "焓 kJ/mol（可空）"), height=4)
        mixture_frame.grid(row=0, column=0, sticky="ew")
        self.component_tree.column("role", width=self._px(80), stretch=False)
        self.component_tree.column("name", width=self._px(200), anchor="w")
        self.component_tree.column("amount", width=self._px(85), stretch=False)
        self.component_tree.column("temperature", width=self._px(90), stretch=False)
        self.component_tree.column("enthalpy", width=self._px(145), stretch=False)
        self.component_tree.bind("<Double-1>", self._load_component_for_edit)
        self._reset_component_table()

        editor = ttk.Frame(self.custom_frame)
        editor.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        editor.columnconfigure(1, weight=1)
        editor.columnconfigure(3, weight=1)
        ttk.Label(editor, text="类别").grid(row=0, column=0, sticky="w")
        ttk.Combobox(editor, textvariable=self.component_role_var,
                     values=("燃料", "氧化剂"), state="readonly", width=9).grid(
                         row=0, column=1, sticky="ew", padx=(0, 6))
        ttk.Label(editor, text="CEA 名称").grid(row=0, column=2, sticky="w")
        ttk.Entry(editor, textvariable=self.component_name_var).grid(row=0, column=3, sticky="ew")
        ttk.Label(editor, text="相对含量").grid(row=1, column=0, sticky="w")
        ttk.Entry(editor, textvariable=self.component_amount_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 6))
        ttk.Label(editor, text="初温 (K)").grid(row=1, column=2, sticky="w")
        ttk.Entry(editor, textvariable=self.component_temp_var).grid(row=1, column=3, sticky="ew")
        ttk.Label(editor, text="自定义焓").grid(row=2, column=0, sticky="w")
        ttk.Entry(editor, textvariable=self.component_enthalpy_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 6))
        ttk.Label(editor, text="kJ/mol，可空", style="Hint.TLabel").grid(
            row=2, column=2, columnspan=2, sticky="w")
        buttons = ttk.Frame(self.custom_frame)
        buttons.grid(row=2, column=0, sticky="ew", pady=(7, 0))
        for index, (text, command) in enumerate((
            ("添加组元", self._add_component), ("更新选中", self._update_component),
            ("删除选中", self._delete_component), ("查看组分写法", self._show_thermo_species))):
            ttk.Button(buttons, text=text, command=command).grid(
                row=0, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0))
            buttons.columnconfigure(index, weight=1)
        ttk.Combobox(self.custom_frame, textvariable=self.reactant_basis_var,
                     values=("质量相对含量（wt%）", "摩尔相对含量（mol）"),
                     state="readonly").grid(row=3, column=0, sticky="ew", pady=(7, 0))

        conditions = ttk.LabelFrame(parent, text="2. 压强与氧化剂/燃料比例", padding=11)
        conditions.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        conditions.columnconfigure(1, weight=1)
        ttk.Label(conditions, text="压强输入").grid(row=0, column=0, sticky="w")
        mode = ttk.Frame(conditions)
        mode.grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(mode, text="数值序列", value="list", variable=self.pc_input_mode_var).pack(side="left")
        ttk.Radiobutton(mode, text="低-高-步长", value="series", variable=self.pc_input_mode_var).pack(side="left")
        ttk.Label(conditions, text="压强序列（最多 24）").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(conditions, textvariable=self.pc_var).grid(row=1, column=1, sticky="ew", pady=3)
        self._series_inputs(conditions, 2, "压强", self.pc_low_var, self.pc_high_var, self.pc_step_var)
        ttk.Label(conditions, text="压强单位").grid(row=3, column=0, sticky="w")
        ttk.Combobox(conditions, textvariable=self.pc_unit_var, values=list(PRESSURE_UNITS),
                     state="readonly", width=12).grid(row=3, column=1, sticky="w")
        ttk.Label(conditions, text="比例定义").grid(row=4, column=0, sticky="w", pady=(8, 3))
        self.ratio_box = ttk.Combobox(conditions, textvariable=self.ratio_type_var,
                                      values=list(RATIO_OPTIONS), state="readonly")
        self.ratio_box.grid(row=4, column=1, sticky="ew", pady=(8, 3))
        ttk.Label(conditions, text="比例输入").grid(row=5, column=0, sticky="w")
        mode = ttk.Frame(conditions)
        mode.grid(row=5, column=1, sticky="w")
        ttk.Radiobutton(mode, text="数值序列", value="list", variable=self.of_input_mode_var).pack(side="left")
        ttk.Radiobutton(mode, text="低-高-步长", value="series", variable=self.of_input_mode_var).pack(side="left")
        ttk.Label(conditions, text="比例序列（最多 30）").grid(row=6, column=0, sticky="w", pady=3)
        self.of_entry = ttk.Entry(conditions, textvariable=self.of_var)
        self.of_entry.grid(row=6, column=1, sticky="ew", pady=3)
        self.of_series_frame = self._series_inputs(
            conditions, 7, "比例", self.of_low_var, self.of_high_var, self.of_step_var)
        ttk.Label(conditions, text="多个数值用逗号、分号或空格分隔；选择范围模式时使用低/高/步长。",
                  style="Hint.TLabel").grid(row=8, column=0, columnspan=2, sticky="w", pady=(5, 0))

        nozzle = ttk.LabelFrame(parent, text="3. 出口条件、流动与燃烧室", padding=11)
        nozzle.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        nozzle.columnconfigure(1, weight=1)
        for row, (label, variable) in enumerate((
            ("Pc/Pe 压比", self.pi_p_var), ("亚声速 Ae/At", self.subar_var),
            ("超声速 Ae/At", self.supar_var))):
            ttk.Label(nozzle, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(nozzle, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=3)
        ttk.Checkbutton(nozzle, text="化学平衡流", variable=self.equilibrium_var).grid(
            row=3, column=0, sticky="w", pady=(5, 2))
        ttk.Checkbutton(nozzle, text="同时计算冻结流", variable=self.frozen_var).grid(
            row=3, column=1, sticky="w", pady=(5, 2))
        ttk.Label(nozzle, text="冻结点 NFZ").grid(row=4, column=0, sticky="w")
        ttk.Combobox(nozzle, textvariable=self.nfz_var, values=(1, 2, 3, 4, 5),
                     state="readonly", width=10).grid(row=4, column=1, sticky="w")
        ttk.Label(nozzle, text="1=燃烧室，2=喉部，3～5=第 1～3 个可选出口",
                  style="Hint.TLabel").grid(row=5, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(nozzle, text="无限面积燃烧室 IAC", value="iac",
                        variable=self.combustor_var, command=self._on_combustor_change).grid(
                            row=6, column=0, sticky="w", pady=(6, 2))
        ttk.Radiobutton(nozzle, text="有限面积燃烧室 FAC", value="fac",
                        variable=self.combustor_var, command=self._on_combustor_change).grid(
                            row=6, column=1, sticky="w", pady=(6, 2))
        self.fac_frame = ttk.Frame(nozzle)
        self.fac_frame.grid(row=7, column=0, columnspan=2, sticky="ew")
        ttk.Radiobutton(self.fac_frame, text="Ac/At", value="ac_at",
                        variable=self.fac_kind_var).pack(side="left")
        ttk.Radiobutton(self.fac_frame, text="质量流率/Ac (kg/s-m²)", value="mdot",
                        variable=self.fac_kind_var).pack(side="left")
        ttk.Entry(self.fac_frame, textvariable=self.fac_value_var, width=13).pack(side="left", padx=6)
        ttk.Label(nozzle, text="总质量流量 mdot (kg/s)，可空").grid(row=8, column=0, sticky="w", pady=3)
        ttk.Entry(nozzle, textvariable=self.mdot_var).grid(row=8, column=1, sticky="ew", pady=3)
        ttk.Label(nozzle, text="总流量仅用于出口绝对推力；FAC 上方的质量流率/面积不是总流量。",
                  style="Hint.TLabel").grid(row=9, column=0, columnspan=2, sticky="w")

        advanced = ttk.LabelFrame(parent, text="4. CEA 输出与高级选项", padding=11)
        advanced.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        advanced.columnconfigure(1, weight=1)
        ttk.Label(advanced, text="产物表示").grid(row=0, column=0, sticky="w")
        ttk.Combobox(advanced, textvariable=self.fraction_var, values=("摩尔分数", "质量分数"),
                     state="readonly").grid(row=0, column=1, sticky="ew")
        ttk.Label(advanced, text="能量单位").grid(row=1, column=0, sticky="w")
        ttk.Combobox(advanced, textvariable=self.energy_units_var,
                     values=("SI（kJ/kg）", "Calories（cal/g）"), state="readonly").grid(
                         row=1, column=1, sticky="ew")
        ttk.Checkbutton(advanced, text="计算输运参数", variable=self.transport_var).grid(
            row=2, column=0, sticky="w")
        ttk.Checkbutton(advanced, text="考虑离子产物", variable=self.ions_var).grid(
            row=2, column=1, sticky="w")
        ttk.Checkbutton(advanced, text="设置 Trace", variable=self.trace_enabled_var).grid(
            row=3, column=0, sticky="w")
        ttk.Entry(advanced, textvariable=self.trace_var).grid(row=3, column=1, sticky="ew")
        for row, (label, variable) in enumerate((
            ("Omit（省略产物）", self.omit_var), ("Only（仅考虑产物）", self.only_var),
            ("Insert（插入产物）", self.insert_var)), start=4):
            ttk.Label(advanced, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(advanced, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=3)
        ttk.Label(advanced, text="产物名称用逗号/分号分隔；Omit 与 Only 不要同时填写。",
                  style="Hint.TLabel").grid(row=7, column=0, columnspan=2, sticky="w")
        for row, (label, variable) in enumerate((
            ("Tc 估计值 (K)", self.tc_est_var), ("指定 Tc (K)，可空", self.tc_assigned_var),
            ("指定 h/R (mol·K/g)，可空", self.hc_override_var)), start=8):
            ttk.Label(advanced, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(advanced, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=3)

        button_frame = ttk.Frame(parent)
        button_frame.grid(row=4, column=0, sticky="ew")
        button_frame.columnconfigure(0, weight=1)
        button_frame.columnconfigure(1, weight=1)
        self.calculate_button = ttk.Button(button_frame, text="开始计算", style="Accent.TButton",
                                           command=self._start_calculation)
        self.calculate_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.reset_button = ttk.Button(button_frame, text="恢复默认", command=self._reset_defaults)
        self.reset_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        self.progress = ttk.Progressbar(parent, mode="indeterminate")
        self.progress.grid(row=5, column=0, sticky="ew", pady=(10, 5))
        ttk.Label(parent, textvariable=self.status_var, style="Hint.TLabel",
                  wraplength=self._px(520), justify="left").grid(row=6, column=0, sticky="w")

    def _series_inputs(self, parent, row, label, low_var, high_var, step_var):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, columnspan=2, sticky="ew", pady=3)
        for index, (text, variable) in enumerate((("低", low_var), ("高", high_var), ("步长", step_var))):
            ttk.Label(frame, text="%s%s" % (label, text)).pack(side="left")
            ttk.Entry(frame, textvariable=variable, width=10).pack(side="left", padx=(3, 9))
        return frame

    def _build_result_panel(self, parent):
        selector = ttk.Frame(parent)
        selector.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        selector.columnconfigure(1, weight=1)
        ttk.Label(selector, text="结果工况").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.result_case_box = ttk.Combobox(selector, textvariable=self.result_case_var,
                                            state="readonly")
        self.result_case_box.grid(row=0, column=1, sticky="ew")
        self.result_case_box.bind("<<ComboboxSelected>>", lambda _e: self._display_selected_case())

        self.notebook = ttk.Notebook(parent)
        self.notebook.grid(row=1, column=0, sticky="nsew")
        self.overview_tab = ttk.Frame(self.notebook, padding=9)
        self.state_tab = ttk.Frame(self.notebook, padding=9)
        self.transport_tab = ttk.Frame(self.notebook, padding=9)
        self.species_tab = ttk.Frame(self.notebook, padding=9)
        self.report_tab = ttk.Frame(self.notebook, padding=9)
        for tab, text in ((self.overview_tab, "性能概览"), (self.state_tab, "站点状态参数"),
                          (self.transport_tab, "输运参数"), (self.species_tab, "产物组分"),
                          (self.report_tab, "文本报告")):
            self.notebook.add(tab, text=text)

        self.overview_tab.columnconfigure(0, weight=1)
        self.overview_tab.rowconfigure(1, weight=1)
        info_frame, self.info_text = self._make_text_widget(
            self.overview_tab, height=9, wrap="word", font=(self.FONT_FAMILY, self.FONT_SIZE))
        info_frame.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        summary_frame, self.summary_tree = self._make_tree_widget(
            self.overview_tab,
            ("station", "ae_at", "c_star", "cf", "isp_vac", "isp_sl", "thrust_vac", "thrust_sl"),
            ("站点", "Ae/At", "c* (m/s)", "Cf", "Isp 真空 (s)",
             "Isp 海平面 (s)", "真空推力 (kN)", "海平面推力 (kN)"))
        summary_frame.grid(row=1, column=0, sticky="nsew")
        self.state_tab.columnconfigure(0, weight=1)
        self.state_tab.rowconfigure(0, weight=1)
        frame, self.state_tree = self._make_tree_widget(self.state_tab, ("parameter",), ("参数 / 站点",))
        frame.grid(row=0, column=0, sticky="nsew")
        self.transport_tab.columnconfigure(0, weight=1)
        self.transport_tab.rowconfigure(0, weight=1)
        frame, self.transport_tree = self._make_tree_widget(self.transport_tab, ("parameter",), ("输运参数 / 站点",))
        frame.grid(row=0, column=0, sticky="nsew")
        self.species_tab.columnconfigure(0, weight=1)
        self.species_tab.rowconfigure(0, weight=1)
        frame, self.species_tree = self._make_tree_widget(self.species_tab, ("species",), ("组分",))
        frame.grid(row=0, column=0, sticky="nsew")
        self.report_tab.columnconfigure(0, weight=1)
        self.report_tab.rowconfigure(0, weight=1)
        frame, self.report_text = self._make_text_widget(
            self.report_tab, wrap="none", font=(self.FONT_FAMILY, self.FONT_SIZE))
        frame.grid(row=0, column=0, sticky="nsew")

        footer = ttk.Frame(parent)
        footer.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, text="所有组分名称统一白底；CSV 为 UTF-8 BOM 长表。", style="Hint.TLabel").grid(
            row=0, column=0, sticky="w")
        self.csv_button = ttk.Button(footer, text="导出 CSV…", command=self._save_csv, state="disabled")
        self.csv_button.grid(row=0, column=1, padx=(6, 6))
        self.save_button = ttk.Button(footer, text="保存报告…", command=self._save_report, state="disabled")
        self.save_button.grid(row=0, column=2)

    def _make_tree_widget(self, parent, columns, headings, height=7):
        frame = ttk.Frame(parent)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings",
                            selectmode="browse", height=height)
        y_scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        x_scroll = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        # 组分名称和其他数据均统一白底，不再蓝白交替。
        tree.tag_configure("even", background="#ffffff")
        tree.tag_configure("odd", background="#ffffff")
        self._set_tree_columns(tree, columns, headings)
        return frame, tree

    def _set_tree_columns(self, tree, columns, headings):
        tree["columns"] = columns
        for index, (column, heading) in enumerate(zip(columns, headings)):
            tree.heading(column, text=heading)
            tree.column(column, width=self._px(210) if index == 0 else self._px(140),
                        minwidth=self._px(100) if index == 0 else self._px(90),
                        anchor="w" if index == 0 else "e", stretch=(len(columns) <= 8))

    @staticmethod
    def _make_text_widget(parent, height=8, wrap="none", font=None):
        frame = ttk.Frame(parent)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        text = tk.Text(frame, height=height, wrap=wrap, font=font, background="white",
                       foreground="#1f2933", relief="flat", padx=8, pady=7, insertwidth=1)
        y_scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        x_scroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        if wrap == "none":
            x_scroll.grid(row=1, column=0, sticky="ew")
        return frame, text

    @staticmethod
    def _set_text(text_widget, content):
        text_widget.configure(state="normal")
        text_widget.delete("1.0", "end")
        text_widget.insert("1.0", content)
        text_widget.configure(state="disabled")

    def _reset_component_table(self):
        self.component_tree.delete(*self.component_tree.get_children())
        for values in (("燃料", "CH4", "100", "298.15", ""),
                       ("氧化剂", "O2(L)", "100", "90.17", "")):
            self.component_tree.insert("", "end", values=values, tags=("even",))

    def _editor_values(self):
        name = self.component_name_var.get().strip()
        if not name:
            raise ValueError("CEA 组元名称不能为空。")
        amount = _positive(self.component_amount_var.get(), "相对含量")
        temperature = _positive(self.component_temp_var.get(), "组元初温")
        enthalpy = _optional_float(self.component_enthalpy_var.get(), "自定义焓")
        return (self.component_role_var.get(), name, _format_value(amount, ".10g"),
                _format_value(temperature, ".10g"),
                "" if enthalpy is None else _format_value(enthalpy, ".10g"))

    def _add_component(self):
        try:
            values = self._editor_values()
        except ValueError as exc:
            messagebox.showerror("组元输入有误", str(exc), parent=self)
            return
        self.component_tree.insert("", "end", values=values, tags=("even",))

    def _update_component(self):
        selection = self.component_tree.selection()
        if not selection:
            self.status_var.set("请先在组元表中选择一行。")
            return
        try:
            values = self._editor_values()
        except ValueError as exc:
            messagebox.showerror("组元输入有误", str(exc), parent=self)
            return
        self.component_tree.item(selection[0], values=values, tags=("even",))

    def _delete_component(self):
        selection = self.component_tree.selection()
        if selection:
            self.component_tree.delete(selection[0])

    def _load_component_for_edit(self, _event=None):
        selection = self.component_tree.selection()
        if not selection:
            return
        values = self.component_tree.item(selection[0], "values")
        for variable, value in zip((self.component_role_var, self.component_name_var,
                                    self.component_amount_var, self.component_temp_var,
                                    self.component_enthalpy_var), values):
            variable.set(value)

    def _on_mode_change(self):
        if self.mode_var.get() == "common":
            self.custom_frame.grid_remove()
            self.common_frame.grid()
            self._close_thermo_tab()
        else:
            self.common_frame.grid_remove()
            self.custom_frame.grid()

    def _on_no_oxid_change(self):
        disabled = self.no_oxid_var.get()
        self.oxid_box.configure(state="disabled" if disabled else "readonly")
        self.oxid_temp_entry.configure(state="disabled" if disabled else "normal")
        self.ratio_box.configure(state="disabled" if disabled else "readonly")
        self.of_entry.configure(state="disabled" if disabled else "normal")

    def _on_combustor_change(self):
        if self.combustor_var.get() == "fac":
            self.frozen_var.set(False)
            self.equilibrium_var.set(True)
            self.fac_frame.grid()
        else:
            self.fac_frame.grid_remove()

    def _on_component_selected(self, which):
        selected = self.fuel_common_var.get() if which == "fuel" else self.oxid_common_var.get()
        components = COMMON_FUELS if which == "fuel" else COMMON_OXIDIZERS
        variable = self.fuel_temp_var if which == "fuel" else self.oxid_temp_var
        for label, _name, temperature in components:
            if label == selected:
                variable.set("%.2f" % temperature)
                break

    @staticmethod
    def _positive_float(text, label, minimum=0.0, strictly=True):
        value = _optional_float(text, label)
        if value is None or (strictly and value <= minimum) or (not strictly and value < minimum):
            relation = "大于" if strictly else "大于或等于"
            raise ValueError("%s必须%s %s。" % (label, relation, minimum))
        return value

    @staticmethod
    def _product_names(text):
        return [token for token in re.split(r"[,，;；\n]+", text.strip()) if token.strip()]

    def _collect_parameters(self):
        code = self.case_var.get().strip() or "ROCKET"
        if len(code) > 15 or not re.fullmatch(r"[A-Za-z0-9_\- ]+", code):
            raise ValueError("算例标识最多 15 个字符，仅允许字母、数字、空格、连字符和下划线。")
        no_oxid = bool(self.no_oxid_var.get())
        if self.mode_var.get() == "common":
            fuel_data = next((item for item in COMMON_FUELS if item[0] == self.fuel_common_var.get()), None)
            oxid_data = next((item for item in COMMON_OXIDIZERS if item[0] == self.oxid_common_var.get()), None)
            if fuel_data is None or (oxid_data is None and not no_oxid):
                raise ValueError("请选择有效的燃料和氧化剂。")
            components = [{"role": "燃料", "name": fuel_data[1], "amount": 100.0,
                           "temperature": self._positive_float(self.fuel_temp_var.get(), "燃料初温"),
                           "enthalpy": None, "label": fuel_data[0]}]
            if not no_oxid:
                components.append({"role": "氧化剂", "name": oxid_data[1], "amount": 100.0,
                                   "temperature": self._positive_float(self.oxid_temp_var.get(), "氧化剂初温"),
                                   "enthalpy": None, "label": oxid_data[0]})
        else:
            components = []
            for item in self.component_tree.get_children():
                role, name, amount, temperature, enthalpy = self.component_tree.item(item, "values")
                components.append({
                    "role": role, "name": name.strip(), "label": name.strip(),
                    "amount": self._positive_float(amount, "%s 相对含量" % name),
                    "temperature": self._positive_float(temperature, "%s 初温" % name),
                    "enthalpy": _optional_float(enthalpy, "%s 自定义焓" % name),
                })
            if not components:
                raise ValueError("请至少添加一个反应物组元。")
        names = [component["name"] for component in components]
        if len(set(names)) != len(names):
            raise ValueError("组元表中存在重复 CEA 名称，请合并后重新设置相对含量。")
        fuel = np.array([c["amount"] if c["role"] == "燃料" or no_oxid else 0.0 for c in components])
        oxid = np.array([c["amount"] if c["role"] == "氧化剂" and not no_oxid else 0.0 for c in components])
        if not no_oxid and (not np.any(fuel > 0) or not np.any(oxid > 0)):
            raise ValueError("自定义表必须同时包含燃料和氧化剂；单元推进剂请勾选不区分燃料/氧化剂。")

        if self.pc_input_mode_var.get() == "series":
            pressures_input = expand_number_series(self.pc_low_var.get(), self.pc_high_var.get(),
                                                   self.pc_step_var.get(), "压强", 24)
        else:
            pressures_input = parse_number_list(self.pc_var.get(), "压强", max_count=24)
        pressure_factor = PRESSURE_UNITS[self.pc_unit_var.get()]
        pressures = [value * pressure_factor for value in pressures_input]
        ratio_label = self.ratio_type_var.get()
        if ratio_label not in RATIO_OPTIONS:
            raise ValueError("请选择有效的比例定义。")
        if self.of_input_mode_var.get() == "series":
            ratios = expand_number_series(self.of_low_var.get(), self.of_high_var.get(),
                                          self.of_step_var.get(), "比例", 30)
        else:
            ratios = parse_number_list(self.of_var.get(), "比例", max_count=30)

        pi_p = parse_number_list(self.pi_p_var.get(), "Pc/Pe", minimum=1.0, max_count=16) \
            if self.pi_p_var.get().strip() else []
        subar = parse_number_list(self.subar_var.get(), "亚声速 Ae/At", minimum=1.0, max_count=13) \
            if self.subar_var.get().strip() else []
        supar = parse_number_list(self.supar_var.get(), "超声速 Ae/At", minimum=1.0, max_count=30) \
            if self.supar_var.get().strip() else []
        flows = []
        if self.equilibrium_var.get():
            flows.append(None)
        if self.frozen_var.get():
            flows.append(int(self.nfz_var.get()))
        if not flows:
            raise ValueError("请至少选择化学平衡流或冻结流之一。")
        iac = self.combustor_var.get() == "iac"
        if not iac and any(flow is not None for flow in flows):
            raise ValueError("FAC 仅支持化学平衡流，请取消冻结流。")
        fac_value = self.fac_value_var.get()
        if not iac:
            fac_value = self._positive_float(fac_value, "FAC 参数")
        mass_flow = _optional_float(self.mdot_var.get(), "总质量流量")
        if mass_flow is not None and mass_flow <= 0:
            raise ValueError("总质量流量必须大于 0。")
        trace = self._positive_float(self.trace_var.get(), "Trace") \
            if self.trace_enabled_var.get() else 1.0e-5
        fuel_labels = [c["label"] for c in components if c["role"] == "燃料" or no_oxid]
        oxid_labels = [c["label"] for c in components if c["role"] == "氧化剂" and not no_oxid]
        return {
            "case_code": code, "reac_names": names,
            "T_reactant": [c["temperature"] for c in components],
            "reactant_enthalpies": [c["enthalpy"] for c in components],
            "fuel_weights": fuel, "oxidant_weights": oxid,
            "reactant_basis": "mole" if self.reactant_basis_var.get().startswith("摩尔") else "weight",
            "no_oxid": no_oxid,
            "fuel_label": " + ".join(fuel_labels),
            "oxid_label": "无（None）" if no_oxid else " + ".join(oxid_labels),
            "ratio_type": RATIO_OPTIONS[ratio_label], "of_values": ratios,
            "of_ratio": ratios[0], "pc_values": pressures, "pc": pressures[0],
            "pi_p": pi_p, "subar": subar, "supar": supar,
            "n_frz_values": flows, "n_frz": flows[0], "iac": iac,
            "fac_kind": self.fac_kind_var.get(), "fac_value": fac_value,
            "mass_flow": mass_flow, "mdot": mass_flow,
            "fraction_basis": "mass" if self.fraction_var.get() == "质量分数" else "mole",
            "energy_units": "calories" if self.energy_units_var.get().startswith("Calories") else "si",
            "transport": bool(self.transport_var.get()), "ions": bool(self.ions_var.get()),
            "trace_enabled": bool(self.trace_enabled_var.get()), "trace": trace,
            "omit": self._product_names(self.omit_var.get()),
            "only": self._product_names(self.only_var.get()),
            "insert": self._product_names(self.insert_var.get()),
            "tc_est": self._positive_float(self.tc_est_var.get(), "Tc 估计值"),
            "tc_assigned": _optional_float(self.tc_assigned_var.get(), "指定 Tc"),
            "hc_override": _optional_float(self.hc_override_var.get(), "指定 h/R"),
        }

    def _start_calculation(self):
        if self._running:
            return
        try:
            params = self._collect_parameters()
        except ValueError as exc:
            messagebox.showerror("输入参数有误", str(exc), parent=self)
            return
        if cea is None or np is None:
            messagebox.showerror("缺少计算依赖", "当前环境无法导入 numpy 或 cea：\n%s" % CEA_IMPORT_ERROR,
                                 parent=self)
            return
        self._running = True
        for button in (self.calculate_button, self.reset_button, self.save_button, self.csv_button):
            button.state(["disabled"])
        self.progress.start(12)
        total = len(params["pc_values"]) * len(params["of_values"]) * len(params["n_frz_values"])
        self.status_var.set("正在调用 CEA 计算 %d 个工况，请稍候……" % total)
        self._result_queue = queue.Queue()
        threading.Thread(target=self._calculation_worker, args=(params,),
                         name="cea-calculation", daemon=True).start()
        self.after(100, self._poll_calculation_result)

    def _calculation_worker(self, params):
        try:
            result = solve_rocket(params)
        except Exception as exc:
            self._result_queue.put(("error", (str(exc) or repr(exc), traceback.format_exc())))
        else:
            self._result_queue.put(("success", result))

    def _poll_calculation_result(self):
        if self._closing:
            return
        try:
            kind, payload = self._result_queue.get_nowait()
        except queue.Empty:
            if self._running:
                self.after(100, self._poll_calculation_result)
            return
        self._running = False
        self.progress.stop()
        self.calculate_button.state(["!disabled"])
        self.reset_button.state(["!disabled"])
        if kind == "error":
            message, details = payload
            self.status_var.set("计算失败，请检查输入和 CEA 错误信息。")
            if self._last_result is not None:
                self.save_button.state(["!disabled"])
                self.csv_button.state(["!disabled"])
            print(details)
            messagebox.showerror("CEA 计算失败", message, parent=self)
            return
        self._last_result = payload
        self._display_result(payload)
        self.save_button.state(["!disabled"])
        self.csv_button.state(["!disabled"])
        self.status_var.set("计算完成：%d 个工况，结果已更新。" % payload["case_count"])

    def _display_result(self, result):
        labels = [case["case_label"] for case in result["cases"]]
        self.result_case_box.configure(values=labels)
        self.result_case_var.set(labels[0])
        self._set_text(self.report_text, result["report"])
        self._display_selected_case()
        self.notebook.select(self.overview_tab)

    def _display_selected_case(self):
        if self._last_result is None:
            return
        label = self.result_case_var.get()
        case = next((item for item in self._last_result["cases"] if item["case_label"] == label), None)
        if case is None:
            return
        self._set_text(self.info_text, self._last_result["info"] + "\n\n" + case["info"])
        self.summary_tree.delete(*self.summary_tree.get_children())
        for row in case["summary_rows"]:
            station, ae_at, c_star, cf, isp_vac, isp_sl, thrust_vac, thrust_sl = row
            self.summary_tree.insert("", "end", values=(
                station, _format_value(ae_at, ".5f"), _format_value(c_star, ".2f"),
                _format_value(cf, ".5f"), _format_value(isp_vac, ".2f"),
                _format_value(isp_sl, ".2f"), _format_value(thrust_vac, ".3f"),
                _format_value(thrust_sl, ".3f")), tags=("even",))
        self._fill_station_table(self.state_tree, case["stations"], "参数 / 站点", case["state_rows"])
        self._fill_station_table(self.transport_tree, case["stations"], "输运参数 / 站点",
                                 case["transport_rows"])
        heading = "组分（%s > %s）" % (
            "质量分数" if case["fraction_basis"] == "mass" else "摩尔分数",
            _format_value(case["threshold"], ".1g"))
        self._fill_station_table(self.species_tree, case["stations"], heading, case["species_rows"])

    def _fill_station_table(self, tree, station_names, first_heading, rows):
        columns = ["item"] + ["station_%d" % index for index in range(len(station_names))]
        tree.delete(*tree.get_children())
        self._set_tree_columns(tree, columns, [first_heading] + station_names)
        for label, values, spec in rows:
            tree.insert("", "end", values=[label] + [_format_value(value, spec) for value in values],
                        tags=("even",))

    def _clear_results(self):
        self._last_result = None
        for tree in (self.summary_tree, self.state_tree, self.transport_tree, self.species_tree):
            tree.delete(*tree.get_children())
        self._set_tree_columns(self.state_tree, ("parameter",), ("参数 / 站点",))
        self._set_tree_columns(self.transport_tree, ("parameter",), ("输运参数 / 站点",))
        self._set_tree_columns(self.species_tree, ("species",), ("组分",))
        self.result_case_var.set("")
        self.result_case_box.configure(values=[])
        placeholder = "尚未计算。\n请在左侧设置推进剂和 rocket 参数，然后点击“开始计算”。"
        self._set_text(self.info_text, placeholder)
        self._set_text(self.report_text, placeholder)
        self.save_button.state(["disabled"])
        self.csv_button.state(["disabled"])
        self.status_var.set("就绪")

    def _reset_defaults(self):
        if self._running:
            return
        self.case_var.set("ROCKET")
        self.mode_var.set("common")
        self.no_oxid_var.set(False)
        self.fuel_common_var.set(COMMON_FUELS[0][0])
        self.oxid_common_var.set(COMMON_OXIDIZERS[0][0])
        self.fuel_temp_var.set("298.15")
        self.oxid_temp_var.set("90.17")
        self.reactant_basis_var.set("质量相对含量（wt%）")
        self._reset_component_table()
        self.pc_input_mode_var.set("list")
        self.pc_var.set("300")
        self.pc_unit_var.set("bar")
        self.of_input_mode_var.set("list")
        self.ratio_type_var.set(list(RATIO_OPTIONS)[0])
        self.of_var.set("3.5")
        self.pi_p_var.set("")
        self.subar_var.set("")
        self.supar_var.set("25.0, 68.0")
        self.equilibrium_var.set(True)
        self.frozen_var.set(False)
        self.nfz_var.set(2)
        self.combustor_var.set("iac")
        self.fac_kind_var.set("ac_at")
        self.fac_value_var.set("1.58")
        self.mdot_var.set("")
        self.fraction_var.set("摩尔分数")
        self.energy_units_var.set("SI（kJ/kg）")
        self.transport_var.set(False)
        self.ions_var.set(False)
        self.trace_enabled_var.set(False)
        self.trace_var.set("1e-5")
        self.omit_var.set("")
        self.only_var.set("")
        self.insert_var.set("")
        self.tc_est_var.set("3800")
        self.tc_assigned_var.set("")
        self.hc_override_var.set("")
        self._on_mode_change()
        self._on_no_oxid_change()
        self._on_combustor_change()
        self._clear_results()

    def _build_thermo_tab(self):
        self.thermo_tab = ttk.Frame(self.notebook, padding=10)
        self.thermo_tab.columnconfigure(0, weight=1)
        self.thermo_tab.rowconfigure(2, weight=1)
        self.notebook.add(self.thermo_tab, text="组分写法")
        intro = ttk.Label(self.thermo_tab, text=(
            "以下规范写法提取自当前 CEA 的 thermo.lib，可复制或加入自定义组元表。\n"
            "保留大小写、括号、逗号和正负号，不要添加引号；内部 * 参考态标记已去除。\n"
            "所有组分名称均为白色背景。初温和可选焓值需在左侧逐项设置。"),
            justify="left", wraplength=900)
        intro.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(320, event.width - 8)))
        search = ttk.Frame(self.thermo_tab)
        search.grid(row=1, column=0, sticky="ew", pady=(0, 9))
        search.columnconfigure(1, weight=1)
        ttk.Label(search, text="搜索组分").grid(row=0, column=0, sticky="w")
        self._search_entry = ttk.Entry(search, textvariable=self.thermo_search_var, width=28)
        self._search_entry.grid(row=0, column=1, sticky="ew", padx=9)
        ttk.Button(search, text="清除", command=lambda: self.thermo_search_var.set("")).grid(row=0, column=2)
        ttk.Button(search, text="复制选中写法", command=self._copy_selected_thermo_name).grid(
            row=0, column=3, padx=6)
        ttk.Button(search, text="添加到组元表", command=self._add_selected_thermo_name).grid(row=0, column=4)
        ttk.Label(search, textvariable=self.thermo_count_var).grid(row=0, column=5, padx=(8, 0))
        frame, self.thermo_tree = self._make_tree_widget(
            self.thermo_tab, ("cea_name",), ("thermo.lib 组分规范写法（白底）",))
        frame.grid(row=2, column=0, sticky="nsew")
        self.thermo_tree.column("cea_name", width=self._px(420), anchor="w", stretch=True)
        self.thermo_tree.bind("<Double-1>", lambda _e: self._copy_selected_thermo_name())
        self.thermo_tree.bind("<Control-Key-c>", lambda _e: self._copy_selected_thermo_name())
        self.thermo_search_var.trace_add("write", lambda *_args: self._filter_thermo_species())
        ttk.Label(self.thermo_tab, text="双击名称复制；添加按钮将选中的组元加入左侧自定义表。",
                  style="Hint.TLabel").grid(row=3, column=0, sticky="w", pady=(8, 0))
        source = ttk.Label(self.thermo_tab, textvariable=self.thermo_source_var,
                           style="Hint.TLabel", wraplength=900, justify="left")
        source.grid(row=4, column=0, sticky="ew")
        source.bind("<Configure>", lambda event: source.configure(wraplength=max(320, event.width - 8)))

    def _show_thermo_species(self):
        if self.mode_var.get() != "custom":
            self.mode_var.set("custom")
            self._on_mode_change()
        if self.thermo_tab is None:
            self._build_thermo_tab()
        self.notebook.select(self.thermo_tab)
        if not self._thermo_loaded:
            try:
                names, thermo_path = load_thermo_species()
            except (OSError, RuntimeError, ValueError, struct.error) as exc:
                self.thermo_count_var.set("读取失败")
                self.thermo_source_var.set(str(exc))
                messagebox.showerror("无法读取 thermo.lib", str(exc), parent=self)
                return
            self._thermo_names = names
            self._thermo_loaded = True
            self.thermo_source_var.set("数据来源：%s" % thermo_path)
            self._filter_thermo_species()
            self.status_var.set("已读取 thermo.lib：%d 个唯一组元写法。" % len(names))
        self._search_entry.focus_set()

    def _filter_thermo_species(self):
        if self.thermo_tree is None:
            return
        query = self.thermo_search_var.get().strip().casefold()
        filtered = [name for name in self._thermo_names if query in name.casefold()]
        self.thermo_tree.delete(*self.thermo_tree.get_children())
        for name in filtered:
            self.thermo_tree.insert("", "end", values=(name,), tags=("even",))
        self.thermo_count_var.set("%d / %d 个" % (len(filtered), len(self._thermo_names))
                                  if query else "共 %d 个" % len(filtered))

    def _selected_thermo_name(self):
        if self.thermo_tree is None or not self.thermo_tree.selection():
            self.status_var.set("请先在“组分写法”列表中选中一个组元。")
            return None
        return self.thermo_tree.item(self.thermo_tree.selection()[0], "values")[0]

    def _copy_selected_thermo_name(self):
        name = self._selected_thermo_name()
        if name is None:
            return
        self.clipboard_clear()
        self.clipboard_append(name)
        self.update()
        self.status_var.set("已复制组分写法：%s" % name)

    def _add_selected_thermo_name(self):
        name = self._selected_thermo_name()
        if name is None:
            return
        self.component_name_var.set(name)
        self.component_amount_var.set("100")
        self.component_temp_var.set("298.15")
        self.component_enthalpy_var.set("")
        self._add_component()
        self.status_var.set("已添加到组元表：%s（请核对类别和初温）" % name)

    def _close_thermo_tab(self):
        if self.thermo_tab is None:
            return
        if self.notebook.select() == str(self.thermo_tab):
            self.notebook.select(self.overview_tab)
        self.notebook.forget(self.thermo_tab)
        self.thermo_tab.destroy()
        self.thermo_tab = None
        self.thermo_tree = None
        self._search_entry = None
        self.thermo_search_var.set("")
        self.thermo_count_var.set("")
        self.thermo_source_var.set("")
        self._thermo_names = []
        self._thermo_loaded = False

    def _save_report(self):
        if self._last_result is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="保存 CEA 计算报告", defaultextension=".txt",
            initialfile="rocket_cea_report.txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(self._last_result["report"])
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self.status_var.set("报告已保存：%s" % path)

    def _save_csv(self):
        if self._last_result is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="导出表格结果", defaultextension=".csv",
            initialfile="rocket_cea_results.csv",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            export_csv(self._last_result, path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        self.status_var.set("CSV 已导出：%s" % path)

    def _on_close(self):
        if self._running and not messagebox.askyesno("退出", "CEA 计算仍在进行，确定要退出吗？", parent=self):
            return
        self._closing = True
        self.destroy()


def main():
    app = RocketCEAGui()
    app.mainloop()


if __name__ == "__main__":
    main()
