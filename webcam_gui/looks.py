from pathlib import Path

import numpy as np

SIZE = 32
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def luma(c):
    return (c @ LUMA)[..., None]


def saturate(c, amount):
    y = luma(c)
    return y + (c - y) * amount


def split_tone(c, shadow, light, amount):
    y = luma(c)
    tone = np.array(shadow, np.float32) * (1 - y) + np.array(light, np.float32) * y
    return c + (tone - 0.5) * amount


def curve(c, amount):
    c = np.clip(c, 0, 1)
    return c + (c * c * (3 - 2 * c) - c) * amount


def exposure_zones(c):
    y = luma(c)
    out = np.repeat(y, 3, axis=-1)
    for low, high, color in (
        (-1, 0.03, (0.45, 0.1, 0.7)), (0.38, 0.46, (0.2, 0.7, 0.3)),
        (0.55, 0.66, (0.95, 0.6, 0.65)), (0.95, 2, (0.9, 0.1, 0.1)),
    ):
        out = np.where((y >= low) & (y < high), np.array(color, np.float32), out)
    return out


FILTERS = {
    "None": lambda c: c,
    "Tungsten": lambda c: curve(c * [1.1, 1.0, 0.8], 0.3),
    "Overcast": lambda c: saturate(c, 0.75) * [0.94, 1.0, 1.08],
    "Slide film": lambda c: curve(saturate(c, 1.3), 0.7),
    "Faded print": lambda c: saturate(c, 0.7) * 0.82 + [0.12, 0.1, 0.09],
    "Dusk": lambda c: split_tone(curve(c, 0.4), (0.3, 0.45, 0.7), (0.65, 0.5, 0.35), 0.35),
    "Sodium lamp": lambda c: saturate(c, 0.45) * [1.15, 0.95, 0.6],
    "Fern": lambda c: split_tone(saturate(c, 0.85), (0.4, 0.55, 0.45), (0.52, 0.55, 0.42), 0.3),
    "Rose": lambda c: split_tone(c, (0.55, 0.42, 0.52), (0.6, 0.47, 0.5), 0.3),
    "Silver": lambda c: np.repeat(curve(luma(c), 0.6), 3, axis=-1),
    "Cyanotype": lambda c: luma(c) * [0.75, 0.88, 0.8] + (1 - luma(c)) * [0.02, 0.13, 0.32],
    "Exposure check": exposure_zones,
}


def filter_names(luts):
    return [*FILTERS, *(Path(p).stem for p in luts)]


def rgb_bytes(color):
    n = int(color.lstrip("#")[-6:], 16)
    return n >> 16, n >> 8 & 255, n & 255


def sample(table, c):
    n = table.shape[0]
    p = np.clip(c, 0, 1) * (n - 1)
    low = np.minimum(p.astype(int), n - 2)
    f = p - low
    out = 0
    for corner in range(8):
        bits = [(corner >> k) & 1 for k in range(3)]
        weight = np.prod(
            [f[..., k] if bits[k] else 1 - f[..., k] for k in range(3)], axis=0
        )
        r, g, b = (low[..., k] + bits[k] for k in range(3))
        out = out + weight[..., None] * table[b, g, r]
    return out


def load_lut(path):
    path = Path(path)
    rows, size = [], 0
    low, high = np.zeros(3), np.ones(3)
    for line in path.read_text(errors="replace").splitlines():
        parts = line.split("#")[0].split()
        if not parts:
            continue
        if parts[0] == "LUT_3D_SIZE":
            size = int(parts[1])
        elif parts[0] == "LUT_1D_SIZE":
            raise ValueError("This is a 1D LUT. Only 3D LUTs work here.")
        elif parts[0] == "DOMAIN_MIN":
            low = np.array(parts[1:4], float)
        elif parts[0] == "DOMAIN_MAX":
            high = np.array(parts[1:4], float)
        elif len(parts) == 3:
            try:
                rows.append([float(v) for v in parts])
            except ValueError:
                continue
    n = size or round(len(rows) ** (1 / 3))
    if n < 2 or n ** 3 != len(rows):
        raise ValueError(f"{path.name} is not a complete 3D LUT.")
    table = np.array(rows, np.float32).reshape(n, n, n, 3)
    if path.suffix.lower() == ".3dl":
        table = table.transpose(2, 1, 0, 3)
        peak = table.max()
        table = table / (2 ** int(np.ceil(np.log2(peak + 1))) - 1)
    if not (np.allclose(low, 0) and np.allclose(high, 1)):
        raise ValueError(f"{path.name} uses an input range other than 0 to 1.")
    return table


loaded, forgotten = {}, 0


def forget(path):
    global forgotten
    loaded.pop(path, None)
    forgotten += 1


def resolve(name, luts):
    if name in FILTERS:
        return FILTERS[name]
    for path in luts:
        if Path(path).stem == name:
            if path not in loaded:
                try:
                    loaded[path] = load_lut(path)
                except (OSError, ValueError):
                    loaded[path] = None
            table = loaded[path]
            if table is not None:
                return lambda c: sample(table, c)
    return FILTERS["None"]


def unreadable(name, luts):
    tables = [loaded.get(p, "") for p in luts if Path(p).stem == name]
    if name in FILTERS or not tables or any(t is not None for t in tables):
        return ""
    return f"The file for the {name} filter was moved or can't be read. Add it again, or right-click it to remove it."


def grade(c, look, luts=()):
    v = {k: x / 100 for k, x in look.items() if isinstance(x, (int, float))}
    c = c * 2 ** (v["exposure"] * 2 / 2.2)
    c = c * np.array(
        [1 + 0.25 * v["warmth"], 1 - 0.2 * v["tint"], 1 - 0.25 * v["warmth"]], np.float32
    )
    y = np.clip(luma(c), 0, 1)
    c = c + v["shadows"] * 0.35 * (1 - y) ** 2 * np.sqrt(y + 1e-6)
    c = c + v["highlights"] * 0.35 * y ** 2
    c = (c - 0.5) * (1 + 0.8 * v["contrast"]) + 0.5
    spread = np.clip(c.max(-1, keepdims=True) - c.min(-1, keepdims=True), 0, 1)
    c = saturate(c, 1 + v["saturation"] + v["vibrance"] * (1 - spread) * 0.8)
    c = np.clip(c, 0, 1).astype(np.float32)
    filtered = np.clip(resolve(look["filter"], luts)(c), 0, 1)
    return c + (filtered - c) * v["strength"]


def grid():
    axis = np.linspace(0, 1, SIZE, dtype=np.float32)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack([r, g, b], axis=-1)


def cube(look, luts=()):
    rgb = grade(grid(), look, luts)
    alpha = np.ones((*rgb.shape[:3], 1), np.float32)
    return np.concatenate([rgb, alpha], -1).astype(np.float32).tobytes()


def key_cube(hue, similarity, min_saturation, min_brightness):
    rgb = grid()
    high, low = rgb.max(-1), rgb.min(-1)
    span = np.maximum(high - low, 1e-6)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    angle = np.where(
        high == r, ((g - b) / span) % 6, np.where(high == g, (b - r) / span + 2, (r - g) / span + 4)
    ) * 60
    distance = np.abs((angle - hue + 180) % 360 - 180)
    width = 10 + similarity * 0.7
    alpha = np.clip((distance - width) / 15, 0, 1)
    keep = (span / np.maximum(high, 1e-6) < min_saturation / 100) | (high < min_brightness / 100)
    alpha = np.where(keep, 1, alpha)[..., None].astype(np.float32)
    return np.concatenate([rgb * alpha, alpha], -1).astype(np.float32).tobytes()
