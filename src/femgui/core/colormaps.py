"""Colormaps as 256-entry RGB lookup tables (no matplotlib at runtime)."""

import numpy as np

# Anchor points sampled from the published maps; linear interpolation between them.
_ANCHORS = {
    "Viridis": ["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89",
                "#35b779", "#6ece58", "#b5de2b", "#fde725"],
    "Cividis": ["#00224e", "#123570", "#3b496c", "#575d6d", "#707173", "#8a8779",
                "#a69d75", "#c4b56c", "#e4cf5b", "#fee838"],
    "Cool-Warm": ["#3b4cc0", "#5977e3", "#7b9ff9", "#9ebeff", "#c0d4f5", "#dddcdc",
                  "#f2cbb7", "#f7ac8e", "#ee8468", "#d65244", "#b40426"],
}

DESCRIPTIONS = {
    "Viridis": "Perceptually uniform, colour-blind safe (default for magnitudes)",
    "Cividis": "Optimised for red-green colour vision deficiency",
    "Cool-Warm": "Diverging blue-grey-red: zero is neutral (default for signed values)",
    "Turbo": "High-contrast rainbow for quick visual comparison (ANSYS-style); "
             "switch to Viridis or Cividis for perceptually uniform, colour-blind-safe reports",
}
NAMES = ["Viridis", "Cividis", "Cool-Warm", "Turbo"]


def _hex(h):
    return [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _turbo(t):
    # Polynomial fit of Google's Turbo (Mikhailov 2019).
    r = 0.13572138 + t * (4.61539260 + t * (-42.66032258 + t * (132.13108234 + t * (-152.94239396 + t * 59.28637943))))
    g = 0.09140261 + t * (2.19418839 + t * (4.84296658 + t * (-14.18503333 + t * (4.27729857 + t * 2.82956604))))
    b = 0.10667330 + t * (12.64194608 + t * (-60.58204836 + t * (110.36276771 + t * (-89.90310912 + t * 27.34824973))))
    return np.clip(np.stack([r, g, b], axis=-1), 0, 1)


def lut(name, n=256):
    """(n, 3) uint8 table."""
    t = np.linspace(0, 1, n)
    if name == "Turbo":
        rgb = _turbo(t)
    else:
        pts = np.array([_hex(h) for h in _ANCHORS[name]])
        xs = np.linspace(0, 1, len(pts))
        rgb = np.stack([np.interp(t, xs, pts[:, c]) for c in range(3)], axis=-1)
    return (rgb * 255 + 0.5).astype(np.uint8)


def sample(table, s, bands=None):
    """Colour(s) for normalised value(s) s in [0, 1]; bands -> discrete steps."""
    s = np.clip(np.asarray(s, dtype=float), 0, 1)
    if bands:
        s = (np.minimum(np.floor(s * bands), bands - 1) + 0.5) / bands
    return table[np.minimum((s * (len(table) - 1) + 0.5).astype(int), len(table) - 1)]
