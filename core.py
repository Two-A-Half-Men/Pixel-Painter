# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixel operations on numpy arrays. No bpy in here, so it can be tested on its own.
Images are uint8 arrays [height, width, 4], row 0 = bottom (Blender's order)."""
import numpy as np

def line(x0, y0, x1, y1):
    pts = []; dx, dy = abs(x1 - x0), -abs(y1 - y0); sx = 1 if x0 < x1 else -1; sy = 1 if y0 < y1 else -1; e = dx + dy
    while True:
        pts.append((x0, y0))
        if x0 == x1 and y0 == y1: return pts
        e2 = 2 * e
        if e2 >= dy: e += dy; x0 += sx
        if e2 <= dx: e += dx; y0 += sy

def rect_pts(x0, y0, x1, y1, filled):
    x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
    if filled: return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    return list({(x, y) for x in range(x0, x1 + 1) for y in (y0, y1)} | {(x, y) for y in range(y0, y1 + 1) for x in (x0, x1)})

def ellipse_pts(x0, y0, x1, y1, filled):
    x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1)); w, h = x1 - x0 + 1, y1 - y0 + 1
    yy, xx = np.mgrid[0:h, 0:w]; m = ((xx + .5 - w / 2) / (w / 2)) ** 2 + ((yy + .5 - h / 2) / (h / 2)) ** 2 <= 1.0
    if not filled:
        p = np.pad(m, 1); m = m & ~(p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:])
    ys, xs = np.nonzero(m); return list(zip((xs + x0).tolist(), (ys + y0).tolist()))

def brush(size, shape):
    """offsets covered by a brush; the cursor texel is the centre (odd) or the lower left of the centre (even)"""
    o = (size - 1) // 2; yy, xx = np.mgrid[0:size, 0:size]
    m = np.ones((size, size), bool) if shape == 'SQUARE' or size < 3 else (xx + .5 - size / 2) ** 2 + (yy + .5 - size / 2) ** 2 <= (size / 2) ** 2 + .1
    ys, xs = np.nonzero(m); return np.stack([xs - o, ys - o], 1)

def pattern(name, x, y):
    x, y = np.asarray(x), np.asarray(y)
    if name == 'CHECKER': return (x + y) % 2 == 0
    if name == 'LIGHT': return (x % 2 == 0) & (y % 2 == 0)
    if name == 'SPARSE': return ((x + 2 * (y // 2 % 2)) % 4 == 0) & (y % 2 == 0)
    if name == 'HEAVY': return ~((x % 2 == 1) & (y % 2 == 1))
    if name == 'LINES': return y % 2 == 0
    return np.ones(np.broadcast(x, y).shape, bool)

def similar(img, x, y, tol, allowed=None):
    c = img[y, x].astype(int); d = np.abs(img.astype(int) - c); m = d.max(-1) <= tol
    if c[3] == 0: m |= img[..., 3] == 0
    return m if allowed is None else m & allowed

def flood(mask, x, y):
    """4-connected region of mask that contains (x, y)"""
    H, W = mask.shape; out = np.zeros_like(mask)
    if not mask[y, x]: return out
    free = mask.copy(); st = [(x, y)]
    while st:
        x, y = st.pop()
        if not free[y, x]: continue
        row = free[y]; a = x
        while a > 0 and row[a - 1]: a -= 1
        b = x
        while b < W - 1 and row[b + 1]: b += 1
        out[y, a:b + 1] = True; row[a:b + 1] = False
        for yy in (y - 1, y + 1):
            if 0 <= yy < H:
                r = free[yy, a:b + 1]; s = np.flatnonzero(r & ~np.concatenate(([False], r[:-1]))); st.extend((a + int(i), yy) for i in s)
    return out

def over(base, top, opacity=1.0, mode='NORMAL'):
    """composite float RGBA (0..1, straight alpha) top over base"""
    a = top[..., 3:4] * opacity; b = base[..., 3:4]; t, s = top[..., :3], base[..., :3]
    if mode != 'NORMAL':
        f = {'MULTIPLY': lambda: s * t, 'SCREEN': lambda: 1 - (1 - s) * (1 - t), 'ADD': lambda: np.minimum(s + t, 1),
             'OVERLAY': lambda: np.where(s < .5, 2 * s * t, 1 - 2 * (1 - s) * (1 - t))}[mode](); t = t * (1 - b) + f * b
    o = a + b * (1 - a); rgb = (t * a + s * b * (1 - a)) / np.maximum(o, 1e-6); return np.concatenate([np.where(o > 0, rgb, 0), o], -1)

def composite(layers, r):
    """layers bottom to top: (data, visible, opacity, mode); r = x0, y0, x1, y1. Returns uint8"""
    x0, y0, x1, y1 = r; q = np.s_[y0:y1, x0:x1]; vis = [l for l in layers if l[1] and l[2] > 0]
    if len(vis) == 1 and vis[0][2] >= 1: return vis[0][0][q].copy()
    out = np.zeros((y1 - y0, x1 - x0, 4), np.float32)
    for d, _, op, mode in vis: out = over(out, d[q].astype(np.float32) / 255, op, mode)
    return np.rint(out * 255).astype(np.uint8)

def ramps(pal):
    """split a palette into colour families that run steadily dark to light (or light to dark). Returns lists of indices, dark first"""
    import colorsys
    L = [luma(c) for c in np.asarray(pal, float).reshape(-1, 3)]; H = [colorsys.rgb_to_hsv(*(np.asarray(c, float) / 255)) for c in pal]; out = []; run = []; way = 0
    for i in range(len(L)):
        if run:
            d = 1 if L[i] >= L[i - 1] else -1; h = abs(H[i][0] - H[i - 1][0]); jump = min(h, 1 - h) > 1 / 6 and min(H[i][1], H[i - 1][1]) > .35
            if jump or (way and d != way): out.append(run); run = []; way = 0
            else: way = d
        run.append(i)
    if run: out.append(run)
    return [sorted(r, key=lambda k: L[k]) for r in out]

def shade(px, pal, step):
    """move colours one step along their palette family and stop at its ends. Other colours get lighter or darker but keep their hue"""
    out = px.copy(); u, inv = np.unique(px.reshape(-1, 4), axis=0, return_inverse=True); inv = np.asarray(inv).reshape(-1); new = u.copy(); R = ramps(pal) if len(pal) else []
    for i, c in enumerate(u):
        if c[3] == 0: continue
        d = np.abs(pal.astype(int) - c[:3].astype(int)).max(1) if len(pal) else np.array([99]); k = int(d.argmin()); r = next((r for r in R if k in r), []) if d[k] <= 2 else []
        if len(r) > 1: new[i, :3] = pal[r[min(max(r.index(k) + step, 0), len(r) - 1)]]
        if len(r) > 1:
            if (luma(new[i, :3].astype(float)) - luma(c[:3].astype(float))) * step < 0: new[i] = c          # a near match at the end of its family
            continue
        l = float(luma(c[:3].astype(float))); to = l + 20 if step > 0 else max(l - 20, l * .65)
        if step < 0 and to < 7: continue                                                      # as dark as it gets: never crush to black
        new[i, :3] = np.clip(np.rint(c[:3] * (to / l) if l > 1 else np.full(3, to)), 0, 255)
    out.reshape(-1, 4)[:] = new[inv]; return out

def luma(c): return c[..., 0] * .3 + c[..., 1] * .59 + c[..., 2] * .11

def palette_from(img, limit=48):
    """most used colours, grouped by hue family and sorted dark to light"""
    p = img[img[..., 3] > 0][:, :3]
    if not len(p): return np.zeros((0, 3), np.uint8)
    u, n = np.unique(p, axis=0, return_counts=True); u = u[np.argsort(-n, kind='stable')]; keep = []
    for c in u:
        if all(np.abs(c.astype(int) - k.astype(int)).sum() > 10 for k in keep): keep.append(c)
        if len(keep) >= limit: break
    k = np.array(keep); f = k / 255.; mx, mn = f.max(1), f.min(1); d = mx - mn; h = np.zeros(len(k)); nz = d > 1e-6
    r, g, b = f.T; dd = np.where(nz, d, 1); h = np.where(mx == r, ((g - b) / dd) % 6, np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) / 6
    fam = np.where(d < .09, -1, np.floor(h * 8 + .5) % 8); return k[np.lexsort((luma(f), fam))].astype(np.uint8)

def parse_palette(text):
    out = []; T = text.replace('\r', '').split('\n')
    if T and T[0].strip().startswith(('GIMP', 'JASC')):
        for l in T[1:]:
            w = l.split()
            if len(w) >= 3 and all(q.isdigit() for q in w[:3]): out.append([min(int(q), 255) for q in w[:3]])
    else:
        for w in text.replace(',', ' ').split():
            w = w.lstrip('#')
            if len(w) == 8: w = w[2:] if w[:2].lower() == 'ff' else w[:6]
            if len(w) == 6:
                try: out.append([int(w[i:i + 2], 16) for i in (0, 2, 4)])
                except ValueError: pass
    return np.array(out, np.uint8).reshape(-1, 3)

def raster(uv, W, H):
    """(ys, xs) of every texel that a triangle touches at all; uv in texels"""
    lo = np.floor(uv.min(0) + 1e-4).astype(int); hi = np.ceil(uv.max(0) - 1e-4).astype(int); lo = np.maximum(lo, 0); hi = np.minimum(np.maximum(hi, lo + 1), (W, H))
    if (hi <= lo).any(): return np.zeros(0, int), np.zeros(0, int)
    ys, xs = np.mgrid[lo[1]:hi[1], lo[0]:hi[0]]; cx, cy = xs + .5, ys + .5; m = np.ones(xs.shape, bool)
    area = (uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) - (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0]); s = 1 if area >= 0 else -1
    for i in range(3):
        a, b = uv[i], uv[(i + 1) % 3]; A, B = -(b[1] - a[1]) * s, (b[0] - a[0]) * s; m &= A * (cx - a[0]) + B * (cy - a[1]) > -(abs(A) + abs(B)) * .5 + 1e-4 * (abs(A) + abs(B))
    return ys[m], xs[m]

def bleed_map(owned, pad):
    """for texels just outside the UV islands: flat index of the nearest island texel. Returns (targets, sources)"""
    H, W = owned.shape; src = np.where(owned, np.arange(H * W).reshape(H, W), -1)
    for _ in range(pad):
        p = np.pad(src, 1, constant_values=-1); new = src.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            n = p[1 + dy:H + 1 + dy, 1 + dx:W + 1 + dx]; new = np.where((new < 0) & (n >= 0), n, new)
        src = new
    t = np.flatnonzero((src >= 0) & ~owned); return t, src.ravel()[t]

def pack(sizes, pad, limit=4096, size=None):
    """shelf-pack (w, h) boxes on whole texels into the smallest power-of-two sheet. Returns W, H, [(x, y)]"""
    o = sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0])); cand = sorted(((2 ** a, 2 ** b) for a in range(4, 13) for b in range(4, 13) if abs(a - b) <= 1), key=lambda s: (s[0] * s[1], -s[0]))
    if size: cand = [tuple(size)]
    need = sum((w + 2 * pad) * (h + 2 * pad) for w, h in sizes)
    for W, H in cand:
        if W * H < need or max(W, H) > limit: continue
        x = y = row = 0; pos = [None] * len(sizes); ok = True
        for i in o:
            w, h = sizes[i][0] + 2 * pad, sizes[i][1] + 2 * pad
            if w > W: ok = False; break
            if x + w > W: x = 0; y += row; row = 0
            if y + h > H: ok = False; break
            pos[i] = (x + pad, y + pad); x += w; row = max(row, h)
        if ok: return W, H, pos
    return None

# ---------------------------------------------------------------- built-in stamps: 0 = empty, 1 = main colour, 2 = second colour
def _biohazard(n=19, r=9.5):
    q = 16; y, x = (np.mgrid[0:n * q, 0:n * q] + .5) / q - n / 2; k = 26 / r; x, y = x * k, y * k; d = np.hypot(x, y); big = np.zeros_like(d, bool); cut = np.full_like(d, 1e9); slot = big.copy()
    for i in range(3):
        a = np.pi / 2 + i * 2 * np.pi / 3; c, s = np.cos(a), np.sin(a); big |= np.hypot(x - 11 * c, y - 11 * s) < 15; cut = np.minimum(cut, np.hypot(x - 15 * c, y - 15 * s)); slot |= (abs(-x * s + y * c) < 3.2) & (x * c + y * s > 15)
    m = (big & (cut > 10.5) & ~slot & (d > 3)) | ((d > 9.6) & (d < 13.3) & (cut < 8.9)); return (m.reshape(n, q, n, q).mean((1, 3)) > .5).astype(np.uint8)

def stamp(name):
    if name == 'BIOHAZARD': return _biohazard()
    if name == 'BOLT': return np.array([[2, 2], [1, 2]], np.uint8)
    if name == 'HAZARD': y, x = np.mgrid[0:4, 0:24]; return np.where((x + y) // 3 % 2 == 0, 1, 2).astype(np.uint8)
    if name == 'VENT': m = np.full((9, 14), 2, np.uint8); m[2:8:2, 1:-1] = 1; return m
    if name == 'PLATE':
        m = np.ones((10, 14), np.uint8); m[0] = 2; m[:, -1] = 2
        for y in (2, 7):
            for x in (2, 11): m[y, x] = 2
        return m
    if name == 'ARROW': return np.array([[0, 0, 1, 0, 0], [0, 0, 1, 0, 0], [1, 1, 1, 1, 1], [0, 1, 1, 1, 0], [0, 0, 1, 0, 0]], np.uint8)

# ---------------------------------------------------------------- relief
UNIT, LIMIT = 256, 2048                                       # height of one texel, and the highest or deepest the brush goes
def tilt(px, g, down=False):
    """lean the normals of a tangent space normal map by slopes g (right, up). Texels without a slope stay exactly as they are. down: green points down (DirectX)"""
    out = px.copy(); k = (g != 0).any(-1)
    if not k.any(): return out
    f = -1 if down else 1; n = px[k][:, :3].astype(np.float32) / 255 * 2 - 1; g = g[k]; g = g * np.minimum(1, 2.5 / np.maximum(np.hypot(g[:, 0], g[:, 1]), 1e-6))[:, None]; z = np.maximum(n[:, 2], .15); v = np.stack([n[:, 0] / z - g[:, 0], n[:, 1] / z - g[:, 1] * f, np.ones(len(n), np.float32)], 1)
    v /= np.linalg.norm(v, axis=1)[:, None]; out[k, :3] = np.rint((v + 1) / 2 * 255).clip(0, 255).astype(np.uint8); return out
def luma(px): return px[..., :3].astype(np.float32) @ np.array((.299, .587, .114), np.float32)

def png(a, srgb=True, alpha=None):
    """exact pixels as a PNG file, no color conversion. alpha: keep the fourth channel (default: only when it is used)"""
    import zlib, struct
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff); full = bool((a[..., 3] < 255).any()) if alpha is None else alpha; q = a[::-1, :, :4 if full else 3]; H, W = q.shape[:2]; raw = np.concatenate([np.zeros((H, 1), np.uint8), q.reshape(H, -1)], 1).tobytes()
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6 if full else 2, 0, 0, 0)) + (ch(b'sRGB', b'\0') if srgb else b'') + ch(b'IDAT', zlib.compress(raw, 9 if W * H <= 1 << 20 else 4)) + ch(b'IEND', b'')
