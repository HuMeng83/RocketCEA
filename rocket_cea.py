# -*- coding: utf-8 -*-
"""
====================================================================
 NASA CEA 火箭发动机性能计算脚本（rocket 类型，固定）
====================================================================
运行方法（新开一个终端窗口，cd 到本文件所在目录）：
    python rocket_cea.py

计算内容：给定推进剂组元、混合比、燃烧室压强和喷管面积比，
求解燃烧室平衡温度、喉部参数、出口参数，以及
c*（特征速度）、Cf（推力系数）、Isp（比冲）等性能参数。

所有可调参数集中在下方【参数区】，逐项有中文注释说明。
====================================================================
"""

import numpy as np
import cea

# ==================================================================
# 【参数区 1】推进剂组元定义
# ==================================================================
# 组元名称列表，名称必须与 CEA 热力学数据库 thermo.lib 中的名称一致。
# 常见写法示例：
#   液氢 "H2(L)"    液氧 "O2(L)"    煤油 "RP-1"    液甲烷 "CH4(L)"
#   四氧化二氮 "N2O4(L)"            肼(液体) "N2H4(L)"
#   偏二甲肼(UDMH) "C2H8N2(L),UDMH"  一甲基肼(MMH) "CH6N2(L)"
#   常温气体直接写分子式，如 "H2"、"O2"、"N2"
reac_names = ["CH4", "O2(L)"]       

# 各组元的初始温度 (K)，与 reac_names 一一对应, 液体组元一般取其标准沸点, 常温推进剂填 298.15 即可。
T_reactant = np.array([298.15, 90])

# 燃料由哪些组元组成（质量分数，与 reac_names 对应，合计无强制归一但建议按质量比写）。。
fuel_weights = np.array([1.0, 0.0])

# 氧化剂由哪些组元组成（质量分数）。
oxidant_weights = np.array([0.0, 1.0])

# 氧化剂/燃料质量比 O/F（即混合比）。
# 若想用"当量比 phi"代替，可改用：of_ratio = reac.weight_eq_ratio_to_of_ratio(oxidant_weights, fuel_weights, phi)
of_ratio = 3.5


# ==================================================================
# 【参数区 2】燃烧室与喷管参数
# ==================================================================
# 燃烧室压强 pc，单位 bar（1 bar = 0.1 MPa ≈ 0.9869 atm）。
pc = 300

# 喷管出口面积比 Ae/At（出口截面积/喉部面积）列表，可写多个值，
# 例：[25.0, 68.8] 表示同时计算 Ae/At=25 和 Ae/At=68.8 两个出口截面。
supar = [25.0, 68.0]

# 是否按"无限大燃烧室"(IAC)处理：
#   True  —— 教材标准假设，燃烧室速度为 0（大多数理论性能估算用 True）
#   False —— 有限面积燃烧室(FAC)，考虑喷注器端收缩；此时可配合
#            ac_at=燃烧室截面积/喉部面积 一起传入（本脚本未启用）
iac = True

# 流动冻结设置 n_frz（化学平衡流 vs 冻结流）：
#   None —— 全程化学平衡流（组分随膨胀继续变化，比冲较高，默认）
#   1    —— 燃烧室内冻结（冻结流，组分从燃烧室开始不变，比冲偏保守）
#   2    —— 喉部冻结（组分从喉部开始不变，工程上常用的折中假设）
n_frz = None

# 质量流量 mdot (kg/s)。给定后会额外输出推力 F = mdot * Isp 量级；
# 只关心比冲/性能参数时保持 None 即可。
mdot = None

# ==================================================================
# 【求解区】一般无需改动
# ==================================================================
cea.init()  # 加载热力学/输运数据库（自动定位，无需手动指定路径）

# 反应物（推进剂组元）混合物
reac = cea.Mixture(reac_names)
# 产物混合物：products_from_reactants=True 表示让 CEA 根据组元所含的
# 化学元素自动找出热力学库中所有可能的平衡产物（2000+ 物种中筛选）
prod = cea.Mixture(reac_names, products_from_reactants=True)

# 创建火箭求解器和解对象（rocket 类型）
solver = cea.RocketSolver(prod, reactants=reac)
solution = cea.RocketSolution(solver)

# 由 O/F 把燃料/氧化剂质量分数换算成各组元的质量权重
weights = reac.of_ratio_to_weights(oxidant_weights, fuel_weights, of_ratio)

# 由组元初始温度计算燃烧室入口总焓 hc（除以气体常数 R 是 CEA 内部单位约定）
hc = reac.calc_property(cea.ENTHALPY, weights, T_reactant) / cea.R

# 求解火箭问题
solver.solve(solution, weights, pc,
             supar=supar,   # 喷管出口面积比列表
             iac=iac,       # 无限大/有限面积燃烧室
             n_frz=n_frz,   # 冻结点（None=平衡流）
             mdot=mdot,     # 质量流量（None=不求推力绝对值）
             hc=hc)         # 燃烧室入口焓

if not solution.converged:
    raise RuntimeError("CEA 求解未收敛，请检查推进剂名称、温度、压强等参数是否合理。")

# ==================================================================
# 【结果输出区】
# 站点编号说明（本脚本 iac=True、仅给 supar 的情况）：
#   站点 0 = 燃烧室；Mach 最接近 1 的站点 = 喉部；其后 = 各出口截面
# ==================================================================
g0 = 9.80665  # 标准重力加速度 (m/s^2)，用于把 Isp 由 m/s 换算成"秒"

num_pts = solution.num_pts
i_throat = int(np.argmin(np.abs(solution.Mach - 1.0)))  # 自动定位喉部

def station_name(i):
    """给每个站点一个中文名称"""
    if i == 0:
        return "燃烧室"
    if i == i_throat:
        return "喉  部"
    return "出口 Ae/At=%.3g" % solution.ae_at[i]

print("=" * 72)
print(" NASA CEA 火箭发动机性能计算结果（rocket，化学平衡流）")
print("=" * 72)
print(" 推进剂组元 : " + " + ".join(reac_names))
print(" O/F 混合比 : %.4f" % of_ratio)
print(" 燃烧室压强 : %.3f bar (%.2f MPa)" % (pc, pc / 10.0))
print(" 流动假设   : " + ("全程化学平衡流" if n_frz is None else
                          "冻结流（从%s起冻结）" % ("燃烧室" if n_frz == 1 else "喉部")))
print("=" * 72)

# ---- 各站点状态参数表 ----
header = "%-16s" % "参数\\站点" + "".join("%14s" % station_name(i) for i in range(num_pts))
print(header)
print("-" * len(header.expandtabs()))

def row(label, arr, fmt="%.2f"):
    line = "%-16s" % label
    for i in range(num_pts):
        line += ("%14s" % (fmt % arr[i]))
    print(line)

row("P (bar)",          solution.P)
row("T (K)",            solution.T,          "%.1f")
row("密度 (kg/m^3)",    solution.density,    "%.3f")
row("H (kJ/kg)",        solution.enthalpy,   "%.1f")
row("S (kJ/kg-K)",      solution.entropy,    "%.4f")
row("平均摩尔质量(g/mol)", solution.MW,        "%.3f")
row("比热比 gamma_s",   solution.gamma_s,    "%.4f")
row("Cp_eq (kJ/kg-K)",  solution.cp_eq,      "%.3f")
row("马赫数 Ma",        solution.Mach,       "%.3f")
row("声速 (m/s)",       solution.sonic_velocity, "%.1f")

print()
print("=" * 72)
print(" 性能参数")
print("=" * 72)
row("Ae/At",            solution.ae_at,      "%.3f")
row("c* (m/s)",         solution.c_star,     "%.1f")
row("Cf 推力系数",      solution.coefficient_of_thrust, "%.4f")
row("Isp 真空 (m/s)",   solution.Isp_vacuum, "%.1f")
row("Isp 真空 (s)",     solution.Isp_vacuum / g0, "%.1f")
row("Isp 海平面 (m/s)", solution.Isp,        "%.1f")
row("Isp 海平面 (s)",   solution.Isp / g0,   "%.1f")

if mdot is not None:
    print()
    print(" 质量流量 mdot = %.3f kg/s" % mdot)
    for i in range(num_pts):
        if i <= i_throat:
            continue
        print("   -> %s : 推力 F = %.1f kN（真空）" %
              (station_name(i), mdot * solution.Isp_vacuum[i] / 1000.0))

# ---- 燃烧室与出口的平衡组分（摩尔分数 > 1e-5 才列出） ----
print()
print("=" * 72)
print(" 平衡组分摩尔分数（仅列出 > 1e-5 的组分）")
print("=" * 72)
print("%-12s" % "组分" + "".join("%14s" % station_name(i) for i in range(num_pts)))
print("-" * 72)
for species in solution.mole_fractions:
    frac = np.asarray(solution.mole_fractions[species])
    if np.any(frac > 1e-5):
        line = "%-12s" % species
        for i in range(num_pts):
            line += "%14.5g" % frac[i]
        print(line)

print()
print("提示：修改脚本上方【参数区】即可改推进剂、混合比、室压、面积比和冻结假设。")
