# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixel-aligned unwrap: every flat area becomes one straight chart on whole texels."""
import bpy, bmesh, math, numpy as np
from mathutils import Vector
from . import core

def pixel_unwrap(ob, density, angle=2.0, pad=2, snap=True, size=None, like=None):
    """like: (w, h) of the painted texture. Pieces then keep their old outline, direction and pixel size, so the painting survives exactly"""
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.faces.ensure_lookup_table(); M = ob.matrix_world; N = M.to_3x3().inverted_safe().transposed()
    uvl = bm.loops.layers.uv.active or bm.loops.layers.uv.new('UVMap'); nor = [(N @ f.normal).normalized() if f.normal.length else Vector((0, 0, 1)) for f in bm.faces]; seen = set(); charts = []; lim = math.cos(math.radians(angle))
    old = {l: l[uvl].uv.copy() for f in bm.faces for l in f.loops} if like else None
    for f in bm.faces:
        if f.index in seen: continue
        seen.add(f.index); g = [f]; st = [f]
        while st:
            for e in st.pop().edges:
                if len(e.link_faces) != 2 or e.seam: continue
                if like and torn(e, uvl, like): continue
                for o in e.link_faces:
                    if o.index not in seen and nor[o.index].dot(nor[f.index]) >= lim: seen.add(o.index); g.append(o); st.append(o)
        n = nor[f.index]; z = Vector((0, 0, 1)); u = z.cross(n).normalized() if abs(n.z) < .9 else Vector((1, 0, 0)); v = n.cross(u).normalized(); u = v.cross(n).normalized()
        if like: u, v = old_axes(max(g, key=lambda k: k.calc_area()), old, M, n, u, v)
        ls = [l for q in g for l in q.loops]; P = np.array([(u.dot(M @ l.vert.co), v.dot(M @ l.vert.co)) for l in ls]) * density; P -= P.min(0); s = P.max(0); want = s
        if like:
            O = np.array([old[l] for l in ls]) * like; near = (np.abs(O - np.rint(O)) < .02).mean(0) >= .5; O -= np.where(near, np.floor(O.min(0) + 1e-3), O.min(0)); o = O.max(0)
            if (np.abs(o - s) <= .2 * s + .6).all(): P = O; s = want = o                       # same size as before: reuse the old outline as it was
        r = np.maximum(np.round(want), 1) if snap else np.maximum(np.ceil(s - 1e-4), 1)
        if like and P is O: r = np.where(near, np.ceil(s - 1e-3), r); P *= np.where(near, 1, r / np.maximum(s, 1e-6))      # already lined up: do not stretch it for a bent corner
        elif snap: P *= r / np.maximum(s, 1e-6)
        charts.append((ls, P, (int(r[0]), int(r[1]))))
    res = core.pack([c[2] for c in charts], pad, size=size)
    if not res: bm.free(); return None
    W, H, pos = res
    for (ls, P, _), (x, y) in zip(charts, pos):
        for l, p in zip(ls, P): l[uvl].uv = ((p[0] + x) / W, (p[1] + y) / H)
    bm.to_mesh(ob.data); bm.free(); ob.data.update(); return W, H, len(charts)

def torn(e, uvl, like):
    a, b = e.link_loops[0], e.link_loops[1]; p = {a.vert: a[uvl].uv, a.link_loop_next.vert: a.link_loop_next[uvl].uv}; q = {b.vert: b[uvl].uv, b.link_loop_next.vert: b.link_loop_next[uvl].uv}
    return any(abs(p[k].x - q[k].x) * like[0] > .05 or abs(p[k].y - q[k].y) * like[1] > .05 for k in p if k in q)
def old_axes(f, old, M, n, u, v):
    """world direction in which the old texture ran to the right"""
    l = f.loops; a = l[0]; best = None
    for i in range(1, len(l) - 1):
        d1, d2 = old[l[i]] - old[a], old[l[i + 1]] - old[a]; det = d1.x * d2.y - d1.y * d2.x
        if best is None or abs(det) > abs(best[0]): best = (det, d1, d2, M @ l[i].vert.co - M @ a.vert.co, M @ l[i + 1].vert.co - M @ a.vert.co)
    det, d1, d2, e1, e2 = best
    if abs(det) < 1e-12: return u, v
    t = (e1 * d2.y - e2 * d1.y) / det; t -= n * t.dot(n)
    if t.length < 1e-9: return u, v
    t.normalize(); return t, n.cross(t).normalized() * (1 if det > 0 else -1)

def density_of(ob, W, H):
    """median texels per metre, weighted by area"""
    me = ob.data
    if not me.uv_layers.active: return 0
    me.calc_loop_triangles(); uv = me.uv_layers.active.data; M = ob.matrix_world; D = []; A = []
    for t in me.loop_triangles:
        a, b, c = [M @ me.vertices[i].co for i in t.vertices]; ar = (b - a).cross(c - a).length / 2; p, q, r = [uv[i].uv for i in t.loops]
        if ar > 1e-9: D.append(math.sqrt(abs((q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x)) / 2 * W * H / ar)); A.append(ar)
    if not D: return 0
    D, A = np.array(D), np.array(A); i = np.argsort(D); return float(D[i][min(len(i) - 1, np.searchsorted(np.cumsum(A[i]), A.sum() / 2))])

# ---------------------------------------------------------------- shared helpers
def get_uv(me):
    a = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.uv.foreach_get('vector', a); return a
def set_uv(me, a): me.uv_layers.active.uv.foreach_set('vector', np.asarray(a, np.float32).ravel()); me.update()

def points(me, uv):
    """corners that share a vertex and a UV position move as one point: returns the point number of every loop"""
    v = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', v); k = np.column_stack([v, np.rint(uv * 100)]).astype(np.int64)
    return np.unique(k, axis=0, return_inverse=True)[1].reshape(-1)

def pieces(me, pt):
    """piece number per face; faces belong together when they share an edge in UV space"""
    n = len(me.polygons); par = list(range(n)); E = {}
    def find(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for p in me.polygons:
        q = [int(pt[i]) for i in p.loop_indices]
        for a, b in zip(q, q[1:] + q[:1]):
            e = (a, b) if a < b else (b, a)
            if e in E: par[find(p.index)] = find(E[e])
            else: E[e] = p.index
    return np.array([find(i) for i in range(n)], int)

def area(q): x, y = q[:, 0], q[:, 1]; return float((x * np.roll(y, -1) - y * np.roll(x, -1)).sum() / 2)

def on_grid(me, W, H):
    if not me.uv_layers.active or not len(me.loops): return 1.
    q = get_uv(me).reshape(-1, 2) * (W, H); return float((np.abs(q - np.rint(q)).max(1) < .02).mean())

def snap(me, W, H, whole=False, only=None):
    """put UVs on whole texels. whole: move and fit each piece as a block, else round every corner. only: faces to touch. Returns corners that had to stay"""
    uv = get_uv(me).reshape(-1, 2).astype(float) * (W, H); pt = points(me, uv); isl = pieces(me, pt); n = pt.max() + 1; q = np.zeros((n, 2)); q[pt] = uv; new = q.copy(); touch = np.zeros(n, bool); loops = [np.arange(p.loop_start, p.loop_start + p.loop_total) for p in me.polygons]; stuck = np.zeros(n, bool); G = {}
    for i, k in enumerate(isl): G.setdefault(int(k), []).append(i)
    for fs in G.values():
        pick = fs if only is None else [f for f in fs if only[f]]
        if not pick: continue
        P = np.unique(pt[np.concatenate([loops[f] for f in fs])]); lo, hi = q[P].min(0), q[P].max(0); ext = hi - lo; l2 = np.floor(lo + .5 + 1e-3); h2 = np.floor(hi + .5 + 1e-3)
        for a in range(2):
            if whole and (np.abs(q[P, a] - np.rint(q[P, a])) < .02).mean() >= .5: continue                 # already lined up, apart from a few bent corners
            if whole:
                r = max(1., np.floor(ext[a] + .5 + 1e-3)) if ext[a] > 1e-3 else 0.; base = np.floor((lo[a] + hi[a] - r) / 2 + .5 + 1e-3); new[P, a] = base + (q[P, a] - lo[a]) * (r / ext[a] if ext[a] > 1e-3 else 0)
            elif h2[a] <= l2[a] and ext[a] > 1e-3: new[P, a] = np.floor((lo[a] + hi[a]) / 2) + np.floor((q[P, a] - lo[a]) / ext[a] + .5)      # thinner than a pixel: give it one
            else: new[P, a] = np.floor(q[P, a] + .5 + 1e-3)
        touch[P if whole or only is None else np.unique(pt[np.concatenate([loops[f] for f in pick])])] = True
    new[~touch] = q[~touch]
    if not whole:                                                                           # never flatten or flip a face: its corners go back instead
        was = [area(q[pt[l]]) for l in loops]
        for _ in range(20):
            bad = [i for i, l in enumerate(loops) if abs(was[i]) > 1e-3 and touch[pt[l]].any() and area(new[pt[l]]) * np.sign(was[i]) < min(.05, abs(was[i]) * .2)]
            bad = [i for i in bad if not np.allclose(new[pt[loops[i]]], q[pt[loops[i]]])]
            if not bad: break
            k = np.unique(np.concatenate([pt[loops[i]] for i in bad])); new[k] = q[k]; stuck[k] = True
    set_uv(me, new[pt] / (W, H)); return int((stuck & (np.abs(q - np.rint(q)).max(1) > .02)).sum())

def seam_unwrap(ob, density, pad=2, size=None):
    """Blender's unwrap along the marked seams, then every piece is straightened, scaled to the density and packed on whole texels"""
    me = ob.data; sel = np.empty(len(me.polygons), bool); me.polygons.foreach_get('select', sel); hid = np.empty(len(me.polygons), bool); me.polygons.foreach_get('hide', hid); old = get_uv(me) if me.uv_layers.active else None
    if not me.uv_layers.active: me.uv_layers.new(name='UVMap')
    ts = bpy.context.tool_settings; keep = tuple(ts.mesh_select_mode)
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.reveal(select=False); ts.mesh_select_mode = (False, False, True); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.uv.unwrap(method='ANGLE_BASED', fill_holes=True, correct_aspect=False, margin=.01); bpy.ops.mesh.select_all(action='DESELECT'); ts.mesh_select_mode = keep; bpy.ops.object.mode_set(mode='OBJECT')
    me.polygons.foreach_set('hide', hid); me.polygons.foreach_set('select', sel); M = ob.matrix_world; uv = get_uv(me).reshape(-1, 2).astype(float); pt = points(me, uv * 4096); isl = pieces(me, pt); L = [np.arange(p.loop_start, p.loop_start + p.loop_total) for p in me.polygons]; vi = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', vi); co = np.array([M @ v.co for v in me.vertices]); charts = []
    for k in np.unique(isl):
        fs = np.flatnonzero(isl == k); ls = np.concatenate([L[f] for f in fs]); wa = sum(float(np.linalg.norm(sum(np.cross(co[vi[l[i]]] - co[vi[l[0]]], co[vi[l[i + 1]]] - co[vi[l[0]]]) for i in range(1, len(l) - 1)))) / 2 for f in fs for l in (L[f],)); ua = sum(abs(area(uv[L[f]])) for f in fs); q = uv[ls] * math.sqrt(wa / ua if ua > 1e-12 else 0) * density
        e = np.concatenate([np.roll(uv[L[f]], -1, 0) - uv[L[f]] for f in fs]); w = np.hypot(e[:, 0], e[:, 1]); a4 = 4 * np.arctan2(e[:, 1], e[:, 0]); t = -math.atan2((w * w * np.sin(a4)).sum(), (w * w * np.cos(a4)).sum()) / 4; c, s = math.cos(t), math.sin(t); q = q @ np.array(((c, s), (-s, c)))        # most edges end up level or upright
        q -= q.min(0); s = q.max(0); r = np.maximum(np.floor(s + .5), 1); q *= r / np.maximum(s, 1e-6); charts.append((ls, q, (int(r[0]), int(r[1]))))
    res = core.pack([c[2] for c in charts], pad, size=size)
    if not res:
        if old is not None: set_uv(me, old)
        return None
    W, H, pos = res; out = uv.copy()
    for (ls, q, _), p in zip(charts, pos): out[ls] = (q + p) / (W, H)
    set_uv(me, out); return W, H, len(charts)

# ---------------------------------------------------------------- carrying textures over to new UVs
class Mover:
    """moves any texture of a mesh from its old UVs to its new ones, one new texel at a time"""
    def __init__(s, me, old):
        me.calc_loop_triangles(); n = len(me.loop_triangles); L = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('loops', L); L = L.reshape(-1, 3); T = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('vertices', T); V = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', V); s.V = V.reshape(-1, 3)[T.reshape(-1, 3)].astype(float); s.a = old.reshape(-1, 2)[L].astype(float); s.b = get_uv(me).reshape(-1, 2)[L].astype(float); mi = np.empty(n, np.int32); me.loop_triangles.foreach_get('material_index', mi); s.mi = mi; s.memo = {}
    def table(s, W, H, w, h, mats):
        """for a W x H target and w x h source: target y, x, source y, x, triangle, and which texels are owned"""
        key = (W, H, w, h, tuple(sorted(mats)))
        if key in s.memo: return s.memo[key]
        src = np.full((H, W, 3), -1, np.int64); inside = np.zeros((H, W), bool)
        for i in np.flatnonzero(np.isin(s.mi, list(mats))):
            q = s.b[i] * (W, H); ys, xs = core.raster(q, W, H)
            if not len(ys): continue
            D = np.array((q[1] - q[0], q[2] - q[0])).T; det = D[0, 0] * D[1, 1] - D[0, 1] * D[1, 0]
            if abs(det) < 1e-9: continue
            c = np.stack([xs + .5, ys + .5], 1) - q[0]; B = np.empty((len(xs), 3)); B[:, 1] = (c[:, 0] * D[1, 1] - c[:, 1] * D[0, 1]) / det; B[:, 2] = (c[:, 1] * D[0, 0] - c[:, 0] * D[1, 0]) / det; B[:, 0] = 1 - B[:, 1] - B[:, 2]; ins = B.min(1) > -1e-6
            B = np.clip(B, 1e-4, None); B /= B.sum(1)[:, None]                                 # texels whose middle lies outside read the nearest edge
            o = B @ (s.a[i] * (w, h)); take = (ins & ~inside[ys, xs]) | (src[ys, xs, 0] < 0); ys, xs, o, ins = ys[take], xs[take], o[take], ins[take]
            src[ys, xs, 0] = np.floor(o[:, 1]).astype(int) % h; src[ys, xs, 1] = np.floor(o[:, 0]).astype(int) % w; src[ys, xs, 2] = i; inside[ys, xs] |= ins
        own = src[..., 0] >= 0; ys, xs = np.nonzero(own); r = s.memo[key] = (ys, xs, src[ys, xs, 0], src[ys, xs, 1], src[ys, xs, 2], core.bleed_map(own, 2)); return r
    def frames(s, uv):
        """texture directions of every triangle in object space"""
        e1, e2 = s.V[:, 1] - s.V[:, 0], s.V[:, 2] - s.V[:, 0]; d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]; det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]; det = np.where(abs(det) < 1e-14, 1, det)[:, None]
        T = (e1 * d2[:, 1:] - e2 * d1[:, 1:]) / det; B = (e2 * d1[:, :1] - e1 * d2[:, :1]) / det; u = lambda k: k / np.maximum(np.linalg.norm(k, axis=1), 1e-12)[:, None]; return u(T), u(B)
    def move(s, a, W, H, mats, fill, normal=False):
        ys, xs, sy, sx, t, (bt, bf) = s.table(W, H, a.shape[1], a.shape[0], mats); out = np.empty((H, W, 4), np.uint8); out[:] = fill; c = a[sy, sx]
        if normal and len(t):                                                                  # a turned piece needs its bump directions turned too
            To, Bo = s.frames(s.a); Tn, Bn = s.frames(s.b); n = (c[:, :2].astype(float) - 128) / 127; v = To[t] * n[:, :1] + Bo[t] * n[:, 1:]; x, y = (v * Tn[t]).sum(1), (v * Bn[t]).sum(1); g = np.clip((Tn[t] * Bn[t]).sum(1), -.95, .95); m = np.stack([x - g * y, y - g * x], 1) / (1 - g * g)[:, None]; c = c.copy(); c[:, :2] = np.clip(np.rint(m * 127 + 128), 0, 255)
        out[ys, xs] = c; f = out.reshape(-1, 4); f[bt] = f[bf]; return out
