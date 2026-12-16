# RocketCEA

A local Windows desktop application for rocket-engine performance calculations with the [Python CEA library](https://pypi.org/project/cea/). The calculation type is fixed to `rocket`. Its input and results workflow follows the rocket calculation features of [NASA CEARUN](https://cearun.grc.nasa.gov/), while keeping the original CEA species-name lookup and a Chinese-language graphical interface.

## Run on Windows

1. Download `RocketCEA.exe` from this repository or its Releases page.
2. Double-click the file. No Python installation, package installation, internet connection, or additional CEA database is required.
3. If Windows SmartScreen shows a warning for this unsigned, locally built application, verify that you downloaded it from this repository before choosing whether to run it.

The executable is a **64-bit, single-file Windows GUI application**. It includes Python, CEA 3.3.4, and the required thermodynamic and transport databases. Keep the EXE in a folder where you have write permission if you want the application to save a startup-error log.

## Quick start

1. Choose **Common components** for a conventional fuel/oxidizer pair, or **Custom/multiple components** for mixtures and single-propellant calculations.
2. Enter reactant initial temperatures in kelvin. For custom mixtures, set each component's role, CEA name, relative amount, initial temperature, and optional enthalpy.
3. Enter one or more chamber pressures and mixture ratios. Use either comma/semicolon/space-separated values or a low–high–step range.
4. Specify exit conditions: chamber-to-exit pressure ratio (`Pc/Pe`), subsonic area ratio, or supersonic area ratio (`Ae/At`). The default example uses `Ae/At = 25, 68`.
5. Select equilibrium and/or frozen flow, the combustor model, and the desired output options.
6. Click **Calculate**, press **Ctrl+Enter**, or press **F5**.
7. Select a converged case and review performance, station properties, transport properties, product compositions, or the formatted text report. Save a UTF-8 text report or export all cases as a UTF-8-BOM CSV table.

## Features

- Common propellants plus custom multi-component reactant mixtures.
- Weight-based or mole-based relative reactant amounts, individual initial temperatures, and optional reactant enthalpies in kJ/mol.
- Single-propellant mode without a fuel/oxidizer split.
- Chamber-pressure lists and ranges with bar, atm, psia, or mmHg input units.
- O/F mass ratio, fuel mass percentage, fuel/oxidizer equivalence ratio (`phi`), and chemical equivalence ratio (`r,eq.ratio`).
- Pressure-ratio, subsonic-area-ratio, and supersonic-area-ratio exit conditions.
- Equilibrium flow and frozen flow with NFZ 1–5; infinite-area combustor (IAC) and finite-area combustor (FAC) models.
- State, performance, transport, and product-species results; molar or mass fractions; SI or calorie-based energy units.
- Optional ions, trace-species threshold, product Omit/Only/Insert lists, chamber-temperature estimate/assignment, and h/R override.
- Absolute vacuum and sea-level thrust at supersonic exits when a total mass flow rate is provided.
- Searchable CEA species-name browser with copy and add-to-mixture actions. All species-name rows have a white background.

## CEA species names

Use exact CEA `thermo.lib` identifiers, preserving capitalization, parentheses, commas, and signs. Examples include `CH4`, `H2`, `O2(L)`, `N2H4(L)`, `RP-1`, and `C2H8N2(L),UDMH`. Do not add quotation marks. In the custom-component view, choose **View species names** to search the bundled database, copy a selected identifier, or add it to the reactant table. Check the component role and initial temperature after adding it.

For `phi` and `r,eq.ratio` calculations, CEA needs the elemental compositions of the selected reactants. Verify that the selected library entries describe the intended propellants.

## Example

The default methane/liquid-oxygen example uses:

- Fuel: `CH4` at 298.15 K.
- Oxidizer: `O2(L)` at 90.17 K.
- Chamber pressure: 300 bar.
- O/F: 3.5.
- Supersonic `Ae/At`: 25 and 68.

Enable transport-property output if viscosity, thermal conductivity, and Prandtl number are needed. The packaged self-test uses 100 and 300 bar, O/F 3.0 and 3.5, both area ratios, and transport properties.

## Build from source

Use a 64-bit Windows Python environment with Tkinter included (the standard python.org Windows installer provides it). Run the following commands from the repository root:

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe packaging\build_rocket_cea.py
```

The resulting executable is `dist\RocketCEA.exe`. To run the source directly instead:

```bat
.venv\Scripts\python.exe rocket_cea_gui.py
```

Pinned/tested dependencies are listed in `requirements.txt`: CEA 3.3.4, NumPy 2 or later, and PyInstaller 6.22.3. PyInstaller is needed only to build the executable, not to run the Python GUI.

## Verification

The packaged executable was checked for normal GUI startup and clean closure. Its self-test loaded 2,099 unique CEA species identifiers and converged four rocket cases with transport-property output.

The executable's SHA-256 is:

```text
fd663911069c9cab1c1e255db7778ed059c92f2e9ec996a4072b96944b64c602
```

To repeat the packaged-engine self-test:

```bat
RocketCEA.exe --self-test RocketCEA_selftest.txt
```

This internal check creates a hidden GUI, reads the bundled species database, calculates four cases, and writes a short result file.

## Files

- `rocket_cea_gui.py` — calculation engine, validation, GUI, report generation, and CSV export.
- `rocket_cea_exe.py` — GUI executable entry point, startup-error logging, and packaged self-test.
- `packaging/build_rocket_cea.py` — reproducible build command.
- `packaging/rocket_cea.spec` — PyInstaller configuration, including CEA data and native-library collection.
- `requirements.txt` — source and build dependencies.
- `RocketCEA.exe` — standalone Windows x64 application (or a Release asset if distributed through Releases).

## Scope and limitations

This is an independent local interface to the Python CEA library, not an official NASA application. It implements the CEARUN **rocket** workflow only; it does not provide the website's other problem types. Reports contain calculation results rather than NASA's internal Debug iteration log. FAC calculations support equilibrium flow, as required by the underlying solver.

All results are theoretical and depend on the selected reactants, database entries, boundary conditions, and convergence. This software is intended for engineering analysis and education, not as a substitute for validated design, test data, or safety review. Large parameter sweeps can take time; if CEA reports a convergence or input error, check species names, temperatures, ratios, exit conditions, and FAC compatibility before adjusting the case.

CEA database data and the `cea` package remain subject to their respective upstream terms. This project does not redistribute NASA CEARUN website code.
