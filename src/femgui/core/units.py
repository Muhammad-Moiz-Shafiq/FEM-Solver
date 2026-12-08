"""Units: everything is stored and solved in SI base units (m, N, Pa, kg, rad).

Display presets only change how numbers are shown and typed. Inputs accept an
optional unit ("200 GPa", "25 mm", "3 kN/m") and convert to SI on commit.
"""

import math
import re

_LEN = {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "in": 0.0254, "ft": 0.3048}
_FORCE = {"N": 1.0, "kN": 1e3, "MN": 1e6, "lbf": 4.4482216152605, "kip": 4448.2216152605}
_STRESS = {"Pa": 1.0, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9, "psi": 6894.757293168,
           "ksi": 6894757.293168, "Msi": 6894757293.168}
_DENS = {"kg/m3": 1.0, "kg/m^3": 1.0, "g/cm3": 1000.0, "lb/in3": 27679.9047102, "lb/ft3": 16.0184634}


def _power(table, n):
    out = {}
    for name, f in table.items():
        out[f"{name}^{n}"] = f ** n
        out[f"{name}{n}"] = f ** n
        out[name + {2: "²", 3: "³", 4: "⁴"}[n]] = f ** n
    return out


def _ratio(num, den, sep="/"):
    return {f"{a}{sep}{b}": fa / fb for a, fa in num.items() for b, fb in den.items()}


def _product(a_tab, b_tab):
    out = {}
    for a, fa in a_tab.items():
        for b, fb in b_tab.items():
            for sep in ("·", "*", "-", "."):
                out[f"{a}{sep}{b}"] = fa * fb
    return out


# kind -> {unit name: factor to SI}
TABLES = {
    "length": _LEN,
    "area": _power(_LEN, 2),
    "inertia": _power(_LEN, 4),
    "force": _FORCE,
    "moment": _product(_FORCE, _LEN),
    "dist": _ratio(_FORCE, _LEN),              # distributed load, force / length
    "stiffness": _ratio(_FORCE, _LEN),         # spring k
    "rot_stiffness": {**_product(_FORCE, _LEN), **{k + "/rad": v for k, v in _product(_FORCE, _LEN).items()}},
    "stress": {**_STRESS, **_ratio(_FORCE, _power(_LEN, 2))},
    "modulus": {**_STRESS, **_ratio(_FORCE, _power(_LEN, 2))},
    "density": _DENS,
    "angle": {"deg": 1.0, "°": 1.0, "rad": 180.0 / math.pi},   # angles are kept in degrees
    "rotation": {"rad": 1.0, "mrad": 1e-3, "deg": math.pi / 180.0},
    "none": {"": 1.0},
}

# Display presets: kind -> unit shown
PRESETS = {
    "SI": {"length": "m", "area": "cm²", "inertia": "cm⁴", "force": "N", "moment": "N·m",
           "dist": "N/m", "stiffness": "N/m", "rot_stiffness": "N·m", "stress": "MPa",
           "modulus": "GPa", "density": "kg/m3"},
    "SI-mm": {"length": "mm", "area": "mm²", "inertia": "mm⁴", "force": "N", "moment": "N·mm",
              "dist": "N/mm", "stiffness": "N/mm", "rot_stiffness": "N·mm", "stress": "MPa",
              "modulus": "GPa", "density": "kg/m3"},
    "SI-kN": {"length": "m", "area": "cm²", "inertia": "cm⁴", "force": "kN", "moment": "kN·m",
              "dist": "kN/m", "stiffness": "kN/m", "rot_stiffness": "kN·m", "stress": "kPa",
              "modulus": "GPa", "density": "kg/m3"},
    "Imperial": {"length": "in", "area": "in²", "inertia": "in⁴", "force": "lbf", "moment": "lbf·in",
                 "dist": "lbf/in", "stiffness": "lbf/in", "rot_stiffness": "lbf·in", "stress": "ksi",
                 "modulus": "ksi", "density": "lb/in3"},
}
PRESET_LABELS = {"SI": "SI (m, N, MPa)", "SI-mm": "SI-mm (mm, N, MPa)",
                 "SI-kN": "SI-kN (m, kN, kPa)", "Imperial": "Imperial (in, lbf, ksi)"}
for _p in PRESETS.values():
    _p.update({"angle": "°", "rotation": "rad", "none": ""})
    _p["displacement"] = _p["length"]
TABLES["displacement"] = _LEN


def unit(kind, preset):
    return PRESETS[preset][kind]


def factor(kind, preset):
    return TABLES[kind][PRESETS[preset][kind]]


def to_display(value_si, kind, preset):
    return value_si / factor(kind, preset)


def from_display(value, kind, preset):
    return value * factor(kind, preset)


_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")


class UnitError(ValueError):
    pass


def parse(text, kind, preset):
    """'200 GPa' -> 2e11 (SI). A bare number uses the preset's display unit."""
    m = _NUM.match(text)
    if not m:
        raise UnitError("Enter a number, optionally with a unit (e.g. 200 GPa).")
    value, u = float(m.group(1)), m.group(2).strip()
    if not u:
        return from_display(value, kind, preset)
    table = TABLES[kind]
    key = u.replace(" ", "")
    if key not in table:
        lowered = {k.lower(): k for k in table}
        if key.lower() not in lowered:
            sample = ", ".join(list(dict.fromkeys(PRESETS[p][kind] for p in PRESETS)))
            raise UnitError(f"Unknown unit '{u}'. Try {sample}.")
        key = lowered[key.lower()]
    return value * table[key]


def fmt_num(value, digits=4, ref=None):
    """Engineering-friendly number: 4 significant digits, tabular, no '-0',
    near-zero noise (relative to ref) clamped to 0."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    if ref is not None and abs(value) <= 1e-9 * abs(ref):
        value = 0.0
    if value == 0:
        return "0"
    a = abs(value)
    if 1e-3 <= a < 1e6:
        decimals = max(0, digits - 1 - int(math.floor(math.log10(a))))
        text = f"{value:.{decimals}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
    else:
        text = f"{value:.{digits - 1}e}"
        mant, exp = text.split("e")
        mant = mant.rstrip("0").rstrip(".") if "." in mant else mant
        text = f"{mant}e{int(exp)}"
    return "0" if text in ("-0", "0") else text


def fmt(value_si, kind, preset, ref=None, with_unit=True):
    """Format an SI value in the preset's display unit."""
    v = to_display(value_si, kind, preset)
    r = None if ref is None else to_display(ref, kind, preset)
    text = fmt_num(v, ref=r)
    u = unit(kind, preset)
    return f"{text} {u}" if with_unit and u else text
