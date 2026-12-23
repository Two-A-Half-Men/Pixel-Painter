# SPDX-License-Identifier: GPL-3.0-or-later
"""The arithmetic of the filters, on numpy arrays. No bpy in here, so it can be tested on its own.
Pictures are uint8 arrays [height, width, 4]. seg holds the number of the UV piece of every texel, -1 for none:
texels of different pieces are neighbours in the texture but not on the model, so no filter looks across that border."""
import numpy as np
from . import core

BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + .5) / 16
FOUR = ((-1, 0), (1, 0), (0, -1), (0, 1))
EIGHT = FOUR + ((-1, -1), (1, -1), (-1, 1), (1, 1))

def bayer(H, W): return np.tile(BAYER, (H // 4 + 1, W // 4 + 1))[:H, :W]
def near(a, seg, dx, dy, fill=0):
    """the neighbour at dx, dy of every texel, and whether there is one on the same piece"""
    H, W = seg.shape; out = np.full_like(a, fill); ok = np.zeros((H, W), bool)
    if abs(dx) >= W or abs(dy) >= H: return out, ok
    to = np.s_[max(-dy, 0):H - max(dy, 0), max(-dx, 0):W - max(dx, 0)]; at = np.s_[max(dy, 0):H - max(-dy, 0), max(dx, 0):W - max(-dx, 0)]
    out[to] = a[at]; ok[to] = seg[to] == seg[at]; return out, ok
def usable(seg):
    """texels that a model shows; all of them where no model is known"""
    k = seg >= 0; return k if k.any() else np.ones(seg.shape, bool)
def noise(H, W, size, seed):
    """soft blotches about size texels wide, 0..1"""
    r = np.random.default_rng(seed); out = np.zeros((H, W), np.float32)
    for s, w in ((size, .7), (max(size / 2, 1), .3)):
        y, x = np.arange(H) / s, np.arange(W) / s; g = r.random((int(H / s) + 2, int(W / s) + 2), np.float32); i, j = y.astype(int), x.astype(int); v, u = (y - i).astype(np.float32)[:, None], (x - j).astype(np.float32)[None]; v, u = v * v * (3 - 2 * v), u * u * (3 - 2 * u)
        out += w * ((g[i][:, j] * (1 - u) + g[i][:, j + 1] * u) * (1 - v) + (g[i + 1][:, j] * (1 - u) + g[i + 1][:, j + 1] * u) * v)
    return out
def cover(n, k, share):
    """the highest share of n inside k"""
    if share <= 0 or not k.any(): return np.zeros(n.shape, bool)
    return k & (n >= np.quantile(n[k], 1 - share)) if share < 1 else k.copy()
def rgb(px): return px[..., :3].astype(np.float32) / 255
def back(px, c):
    """new colors with the old transparency. Empty texels stay empty"""
    out = px.copy(); k = px[..., 3] > 0; out[k, :3] = np.rint(np.clip(c[k], 0, 1) * 255).astype(np.uint8); return out
def lay(px, k, color, mix):
    """put a color on the texels in k"""
    out = px.copy()
    if k.any(): top = np.empty((int(k.sum()), 4), np.float32); top[:, :3] = color; top[:, 3] = 1; out[k] = np.rint(core.over(px[k].astype(np.float32) / 255, top, mix) * 255).astype(np.uint8)
    return out
def blend(a, b, mix):
    """part of the way from picture a to picture b"""
    if mix >= 1: return b
    out = a.copy(); k = (a != b).any(-1); p, q = a[k].astype(np.float32), b[k].astype(np.float32); al = p[:, 3:] * (1 - mix) + q[:, 3:] * mix
    c = (p[:, :3] * p[:, 3:] * (1 - mix) + q[:, :3] * q[:, 3:] * mix) / np.maximum(al, 1e-6); out[k] = np.rint(np.concatenate([c, al], 1)).clip(0, 255).astype(np.uint8); out[out[..., 3] == 0] = 0; return out
def lab(c):
    """8-bit colors to OKLab, where distance is about how different colors look"""
    c = c.astype(np.float32) / 255; c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    m = np.cbrt(c @ np.array([[.4122, .5363, .0515], [.2119, .6807, .1074], [.0883, .2817, .6300]], np.float32).T)
    return m @ np.array([[.2105, .7936, -.0041], [1.9780, -2.4286, .4506], [.0259, .7828, -.8087]], np.float32).T
def snap(px, pal, dither=0.):
    """every color becomes the palette color that looks closest"""
    out = px.copy(); k = px[..., 3] > 0
    if not len(pal) or not k.any(): return out
    c = px[k][:, :3]
    if dither > 0: c = np.rint(np.clip(c + ((bayer(*px.shape[:2])[k] - .5) * dither * 96)[:, None], 0, 255)).astype(np.uint8)
    code = c.astype(np.uint32) @ np.array([65536, 256, 1], np.uint32); u, inv = np.unique(code, return_inverse=True); q = lab(np.stack([u >> 16, u >> 8 & 255, u & 255], 1)); P = lab(pal); best = np.empty(len(u), int)
    for i in range(0, len(u), 16384): best[i:i + 16384] = ((q[i:i + 16384, None] - P[None]) ** 2).sum(-1).argmin(1)
    out[k, :3] = pal[best[inv.reshape(-1)]]; return out

# ---------------------------------------------------------------- the filters: picture, pieces, settings -> picture
def adjust(px, seg, f):
    c = rgb(px)
    if f.hue or f.saturation != 0:
        mx, mn = c.max(-1), c.min(-1); d = mx - mn; e = np.where(d > 0, d, 1); r, g, b = c[..., 0], c[..., 1], c[..., 2]
        h = np.where(mx == r, (g - b) / e % 6, np.where(mx == g, (b - r) / e + 2, (r - g) / e + 4)) + f.hue / 60
        q = (np.array([5, 3, 1], np.float32) + h[..., None]) % 6; c = mx[..., None] - d[..., None] * np.clip(np.minimum(q, 4 - q), 0, 1); l = core.luma(c)[..., None]; c = l + (c - l) * (1 + f.saturation)
    return back(px, (c - .5) * (1 + f.contrast if f.contrast < 0 else 1 / max(1 - f.contrast, .05)) + .5 + f.brightness)
def tint(px, seg, f):
    m = np.array(f.color[:], np.float32); a = float(core.luma(m)); l = core.luma(rgb(px))[..., None]
    return back(px, np.where(l <= a, m * (l / max(a, 1e-4)), m + (1 - m) * ((l - a) / max(1 - a, 1e-4))))
def invert(px, seg, f): return back(px, 1 - rgb(px))
def palette(px, seg, f): return snap(px, f.pal, f.dither)
def posterize(px, seg, f):
    n = f.levels - 1; d = (bayer(*seg.shape)[..., None] - .5) * f.dither; return back(px, np.floor(rgb(px) * n + .5 + d) / n)
def pixelate(px, seg, f):
    H, W = seg.shape; n = f.block; y, x = np.mgrid[0:H, 0:W]; full = px[..., 3] > 0
    key = (y // n * (W // n + 1) + x // n).astype(np.int64) * (int(seg.max()) + 2) + seg + 1; u, b = np.unique(key, return_inverse=True); b = b.reshape(-1); N = len(u); p = px.reshape(-1, 4); on = full.ravel()
    cnt = np.bincount(b[on], minlength=N); new = np.zeros((N, 4), np.uint8); keep = cnt * 2 >= np.bincount(b, minlength=N)
    if f.pick == 'AVERAGE':
        w = p[:, 3].astype(np.float64); t = np.maximum(np.bincount(b, w, N), 1e-6)
        for i in range(3): new[:, i] = np.rint(np.bincount(b, w * p[:, i], N) / t)
        new[:, 3] = np.rint(np.bincount(b, w, N) / np.maximum(cnt, 1))
    else:
        code = p[on].astype(np.int64) @ np.array([1 << 24, 1 << 16, 1 << 8, 1]); pair, c = np.unique(b[on].astype(np.int64) << 32 | code, return_counts=True); o = np.argsort(c, kind='stable'); v = pair[o] & 0xffffffff
        new[pair[o] >> 32] = np.stack([v >> 24, v >> 16 & 255, v >> 8 & 255, v & 255], 1)       # sorted by count, so the most common color is written last
    new[~keep] = 0; return new[b].reshape(H, W, 4)
def soft(px, seg, rounds):
    c = rgb(px); a = px[..., 3].astype(np.float32) / 255
    for _ in range(rounds):
        t = c * a[..., None] * 4; w = a * 4
        for i, (dx, dy) in enumerate(EIGHT):
            k = 2 if i < 4 else 1; q, ok = near(c, seg, dx, dy); b, _ = near(a, seg, dx, dy); b = b * ok * k; t += q * b[..., None]; w += b
        c = np.where(w[..., None] > 0, t / np.maximum(w, 1e-6)[..., None], c)
    return c
def smooth(px, seg, f): return back(px, soft(px, seg, f.radius))
def sharpen(px, seg, f): c = rgb(px); return back(px, c + (c - soft(px, seg, 1)) * f.sharp)
def specks(px, seg, f):
    for _ in range(f.passes):
        flat = np.where(px[..., 3:] > 0, px, 0).astype(np.uint32); code = flat @ np.array([1 << 24, 1 << 16, 1 << 8, 1], np.uint32); N, K = zip(*(near(code, seg, dx, dy) for dx, dy in EIGHT)); N, K = np.stack(N), np.stack(K)
        lone = ~((N == code) & K).any(0) & (K.sum(0) >= 3)
        if not lone.any(): break
        n, k = N[:, lone], K[:, lone]; votes = np.stack([((n == n[i]) & k).sum(0) * k[i] for i in range(8)]); new = n[votes.argmax(0), np.arange(n.shape[1])]; ok = votes.max(0) >= 2          # no agreement around it: this is a pattern, not a speck
        ys, xs = np.nonzero(lone); ys, xs, new = ys[ok], xs[ok], new[ok]; px = px.copy(); px[ys, xs] = np.stack([new >> 24, new >> 16 & 255, new >> 8 & 255, new & 255], 1)
    return px
def outline(px, seg, f):
    full = px[..., 3] > 0; inner = f.side == 'IN'; grow = ~full if inner else full; k = np.zeros(full.shape, bool); free = usable(seg)
    for _ in range(f.width):
        n = np.zeros(full.shape, bool)
        for dx, dy in EIGHT if f.corners else FOUR: q, ok = near(grow, seg, dx, dy); n |= q & ok
        n &= ~grow & free; k |= n; grow = grow | n
    return lay(px, k, f.color[:], f.mix)
def grain(px, seg, f):
    H, W = seg.shape; r = np.random.default_rng(f.seed); n = f.size; g = r.random((H // n + 1, W // n + 1), np.float32) * 2 - 1; g = np.repeat(np.repeat(g, n, 0), n, 1)[:H, :W]
    if f.steps: g = np.rint(g * 1.49)                                                          # only darker, same and lighter: far fewer new colors
    return back(px, rgb(px) * (1 + g * f.amount)[..., None])
def grime(px, seg, f):
    H, W = seg.shape; k = usable(seg) & (f.empty | (px[..., 3] > 0)); n = noise(H, W, f.blotch, f.seed) + (bayer(H, W) - .5) * f.ragged * .35; return lay(px, cover(n, k, f.share), f.color[:], f.mix)
def edges(px, seg, f):
    H, W = seg.shape; left = usable(seg); inside = left.copy(); k = np.zeros((H, W), bool); n = noise(H, W, 4, f.seed); may = f.empty | (px[..., 3] > 0)
    for i in range(f.width):
        keep = inside.copy()
        for dx, dy in FOUR: q, ok = near(inside, seg, dx, dy); keep &= q & ok
        ring = inside & ~keep; k |= cover(n, ring & may, f.wear * (1 - i / f.width)); inside = keep          # thinner further in
    return lay(px, k, f.color[:], f.mix)
def lines(px, seg, f):
    H, W = seg.shape; y, x = np.mgrid[0:H, 0:W]; t = {'ROWS': y, 'COLUMNS': x, 'DIAGONAL': x + y}[f.way]; return back(px, np.where((t % f.gap < f.thick)[..., None], rgb(px) * (1 - f.dark), rgb(px)))

PAINTS = {'OUTLINE', 'GRIME', 'EDGES'}                          # these put down a color, so strength works like the opacity of a brush
RUN = dict(ADJUST=adjust, TINT=tint, INVERT=invert, PALETTE=palette, POSTERIZE=posterize, PIXELATE=pixelate, SMOOTH=smooth, SHARPEN=sharpen, SPECKS=specks, OUTLINE=outline, GRAIN=grain, GRIME=grime, EDGES=edges, LINES=lines)
def apply(kind, px, seg, f, where=None):
    """run a filter; f has the settings, and the palette as f.pal. where: texels that may change"""
    out = RUN[kind](px, seg, f)
    if kind not in PAINTS: out = blend(px, out, f.mix)
    if f.keep and kind != 'PALETTE': k = (out != px).any(-1); q = out.copy(); q[~k] = 0; q = snap(q, f.pal); out = np.where(k[..., None], q, out)
    return out if where is None else np.where(where[..., None], out, px)
