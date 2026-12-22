# SPDX-License-Identifier: GPL-3.0-or-later
"""Symmetry on the 3D surface. For every texel of an object we look up which texel lies on the other side of the mirror plane.
Whatever a tool paints is then repeated through that table, so all tools work the same and the mirrored side never has gaps."""
import bpy, itertools, time, numpy as np
from mathutils import Matrix, Vector
from . import core, session

CACHE = {}                                                                                   # (objects, shapes, places, plane) -> Table or None
NEAR = {}
REACH = .1                                                                                   # how far a bent side may be off, as a part of the object's size

def axes(p): return [i for i, m in enumerate((p.mx, p.my, p.mz)) if m]
def frame(c, p, ob):
    """middle of the symmetry and its three directions, in world space"""
    if p.sym_center == 'WORLD' or ob is None and p.sym_center != 'CURSOR': return Vector(), Matrix.Identity(3)
    if p.sym_center == 'CURSOR': m = c.scene.cursor.matrix; return m.translation.copy(), m.to_3x3().normalized()
    M = ob.matrix_world; R = Matrix([v.normalized() if v.length > 1e-9 else Vector([float(i == k) for k in range(3)]) for i, v in enumerate(M.to_3x3().transposed())]).transposed()
    return (M @ (sum((Vector(k) for k in ob.bound_box), Vector()) / 8) if p.sym_center == 'BOUNDS' else M.translation.copy()), R
def reflections(c, p, ob):
    """one matrix for every combination of the chosen axes"""
    o, R = frame(c, p, ob); out = []
    for n in range(1, 4):
        for k in itertools.combinations(axes(p), n):
            m = Matrix.Identity(4)
            for i in k: v = R.col[i]; q = Matrix.Identity(3) - 2 * Matrix([[v[a] * v[b] for b in range(3)] for a in range(3)]); m = Matrix.Translation(o) @ q.to_4x4() @ Matrix.Translation(-o) @ m
            out.append(m)
    return out

def texels(s, name):
    """every texel this object uses: its triangle and its place in object space"""
    g = s.geos[name][1]
    if 'tex' in g or g['bvh'] is None: return g.get('tex')
    tri = np.full(s.W * s.H, -1, np.int32); sure = np.zeros(s.W * s.H, bool); pos = np.zeros((s.W * s.H, 3)); n = len(g['T']); J = np.zeros((n, 3, 2)); P0 = g['V'][g['T'][:, 0]]
    for i in np.flatnonzero(g['ok']):
        U, P = g['UV'][i], g['V'][g['T'][i]]; A = np.array((U[1] - U[0], U[2] - U[0])).T; d = A[0, 0] * A[1, 1] - A[0, 1] * A[1, 0]
        if abs(d) < 1e-9: continue
        I = np.array(((A[1, 1], -A[0, 1]), (-A[1, 0], A[0, 0]))) / d; J[i] = np.array((P[1] - P[0], P[2] - P[0])).T @ I
        ys, xs = core.raster(U, s.W, s.H)
        if not len(ys): continue
        b = (np.stack([xs + .5, ys + .5], 1) - U[0]) @ I.T; ins = (b.min(1) >= -1e-6) & (b.sum(1) <= 1 + 1e-6); f = ys * s.W + xs; k = (ins & ~sure[f]) | (tri[f] < 0); f, b, ins = f[k], b[k], ins[k]
        B = np.clip(np.stack([1 - b[:, 0] - b[:, 1], b[:, 0], b[:, 1]], 1), 0, None); B /= B.sum(1)[:, None]; tri[f] = i; sure[f] |= ins; pos[f] = B @ P
    f = np.flatnonzero(tri >= 0); f = f[np.argsort(tri[f], kind='stable')]; t = tri[f]; g['tex'] = dict(flat=f, tri=t, pos=pos[f], cut=np.flatnonzero(np.r_[True, t[1:] != t[:-1]]) if len(f) else np.zeros(0, int), of=tri, J=J, P0=P0, U0=g['UV'][:, 0]); return g['tex']

class Table:
    """which texels (dst) repeat a painted texel (src)"""
    def __init__(s, dst, src, share): o = np.argsort(src, kind='stable'); s.src, s.dst, s.share = src[o], dst[o], share
    def of(s, flat):
        a, b = np.searchsorted(s.src, flat, 'left'), np.searchsorted(s.src, flat, 'right'); n = b - a; i = np.repeat(np.arange(len(flat)), n); k = np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + a[i] if len(i) else i; return s.dst[k], i

def match(A, ga, B, tb, gb, L, tol):
    """for every texel of the target the nearest spot on the source after mirroring. L: target object space -> source object space"""
    n = len(tb['flat']); src = np.full(n, -1, np.int64); dist = np.full(n, np.inf); M = np.array(L); Q = tb['pos'] @ M[:3, :3].T + M[:3, 3]; NM = np.linalg.pinv(M[:3, :3]); bvh, N, V, T, UV, good = ga['bvh'], ga['N'], ga['V'], ga['T'], ga['UV'], ga['ok']; ends = np.r_[tb['cut'], n]
    for a, b in zip(ends[:-1], ends[1:]):
        nd = gb['N'][tb['tri'][a]] @ NM; nd /= max(np.linalg.norm(nd), 1e-12); todo = np.arange(a, b); fail = 0
        while len(todo):
            j = todo[len(todo) // 2]; q = Vector(Q[j]); co, _, i, d = bvh.find_nearest(q, tol)
            if co is None or not good[i] or N[i] @ nd < .35:
                near = [h for h in bvh.find_nearest_range(q, tol) if good[h[2]] and N[h[2]] @ nd >= .35] if co is not None else []
                if not near:
                    todo = todo[todo != j]; fail += 1
                    if fail >= 6: break
                    continue
                co, _, i, d = min(near, key=lambda h: h[3])
            P = V[T[i]]; e1, e2 = P[1] - P[0], P[2] - P[0]; w = Q[todo] - P[0]; d00, d01, d11 = e1 @ e1, e1 @ e2, e2 @ e2; q_ = d00 * d11 - d01 * d01; w1, w2 = w @ e1, w @ e2
            if q_ < 1e-24: todo = todo[todo != j]; continue
            v, u = (d11 * w1 - d01 * w2) / q_, (d00 * w2 - d01 * w1) / q_; off = np.abs(w @ N[i]); me = todo == j; k = (v >= -1e-5) & (u >= -1e-5) & (v + u <= 1 + 1e-5) & (off <= max(d * 1.5, tol * .02)) | me
            c = np.clip(np.stack([1 - v[k] - u[k], v[k], u[k]], 1), 0, None); c /= c.sum(1)[:, None]; x = c @ UV[i]; lo = np.floor(UV[i].min(0) + 1e-4); hi = np.maximum(np.ceil(UV[i].max(0) - 1e-4) - 1, lo); x = np.clip(np.floor(x + 1e-6), lo, hi).astype(int)
            f = todo[k]; src[f] = (x[:, 1] % A.H) * A.W + x[:, 0] % A.W; dist[f] = np.where(me[k], d, off[k]); todo = todo[~k]
    return src, dist
def size(g): return float(np.ptp(g['V'], axis=0).max())
def table(sa, a, sb, b, R):
    """painting on object a: which texels of object b follow (Table), or None"""
    ga, gb = sa.geos[a.name], sb.geos[b.name]; key = (a.name, ga[0], sa.img_name, sa.W, sa.H, b.name, gb[0], sb.img_name, sb.W, sb.H, *[round(v, 5) for m in (a.matrix_world, b.matrix_world, R) for r in m for v in r])
    if key in CACHE: return CACHE[key]
    raw = lambda s, x, t, y: (lambda gx, gy, tx: (*match(s, gx, t, tx, gy, x.matrix_world.inverted_safe() @ R.inverted() @ y.matrix_world, size(gx) * REACH), x.matrix_world.median_scale))(s.geos[x.name][1], t.geos[y.name][1], texels(t, y.name))
    out = None
    if ga[1]['bvh'] is not None and gb[1]['bvh'] is not None and len(texels(sb, b.name)['flat']):
        f = texels(sb, b.name)['flat']; src, d, k = raw(sa, a, sb, b); ok = src >= 0
        if a != b:                                                                              # another object only follows where it fits, and better than it fits itself
            _, own, ko = raw(sb, b, sb, b); d = np.where(ok, d, 1e30); ok &= (d * k < max(a.dimensions) * .02) & (d * k < np.where(np.isfinite(own), own * ko, np.inf) - 1e-5)
        if ok.any(): out = Table(f[ok], src[ok], float(ok.mean()))
    while len(CACHE) > 60: CACHE.pop(next(iter(CACHE)))
    CACHE[key] = out; return out
def box(ob, M=None):
    P = np.array([(M or Matrix.Identity(4)) @ ob.matrix_world @ Vector(k) for k in ob.bound_box]); return P.min(0), P.max(0)
def partners(c, ob, R, paintable, quick=False):
    """objects that lie where the mirrored object would be"""
    key = (ob.name, *[round(v, 4) for r in R for v in r], *[round(v, 4) for r in ob.matrix_world for v in r]); was = NEAR.get(key)
    if quick and was and time.perf_counter() - was[0] < 1: return [o for o in map(bpy.data.objects.get, was[1]) if o]
    lo, hi = box(ob, R); m = max(ob.dimensions) * .02; out = [ob]
    for o in c.visible_objects:
        if o == ob or o.type != 'MESH' or not len(o.data.polygons) or abs(o.matrix_world.determinant()) < 1e-12 or o.display_type not in {'TEXTURED', 'SOLID'} or not paintable(o): continue
        a, b = box(o)
        if (a <= hi + m).all() and (b >= lo - m).all(): out.append(o)
        if len(out) > 24: break
    if len(NEAR) > 40: NEAR.clear()
    NEAR[key] = (time.perf_counter(), [o.name for o in out]); return out
def tables(c, p, ob, stay, session_of, paintable, only_ready=False):
    """[(object, Table)] for painting on ob. session_of(o): its session with the shape looked up. only_ready: None unless nothing has to be worked out"""
    out = []; sa = session_of(ob)
    if sa is None or ob.name not in sa.geos: return None if only_ready else out
    for R in reflections(c, p, ob):
        for o in [ob] if stay else partners(c, ob, R, paintable, only_ready):
            sb = session_of(o)
            if sb is None or o.name not in sb.geos:
                if only_ready: return None
                continue
            if only_ready:
                n = len(CACHE); key = (ob.name, sa.geos[ob.name][0], sa.img_name, sa.W, sa.H, o.name, sb.geos[o.name][0], sb.img_name, sb.W, sb.H, *[round(v, 5) for m in (ob.matrix_world, o.matrix_world, R) for r in m for v in r])
                if key not in CACHE: return None
                t = CACHE[key]
            else: t = table(sa, ob, sb, o, R)
            if t is not None: out.append((o, t))
    return out

# ---------------------------------------------------------------- for the preview
def edges(s, name, flat):
    """outline of a set of texels on the surface: (points n x 2 x 3 in object space, triangle of each)"""
    t = s.geos[name][1]['tex']; x, y = flat % s.W, flat // s.W; g = np.zeros((s.H + 2, s.W + 2), bool); g[y + 1, x + 1] = True; P, I = [], []
    for dx, dy, a, b in ((-1, 0, (0, 0), (0, 1)), (1, 0, (1, 0), (1, 1)), (0, -1, (0, 0), (1, 0)), (0, 1, (0, 1), (1, 1))):
        k = ~g[y + 1 + dy, x + 1 + dx]; q = np.stack([x[k], y[k]], 1).astype(float); i = t['of'][flat[k]]; P.append(np.stack([place(t, i, q + a), place(t, i, q + b)], 1)); I.append(i)
    return np.concatenate(P), np.concatenate(I)
def place(t, i, uv): return t['P0'][i] + np.einsum('nij,nj->ni', t['J'][i], uv - t['U0'][i])
def quads(s, name, flat):
    t = s.geos[name][1]['tex']; q = np.stack([flat % s.W, flat // s.W], 1).astype(float); i = t['of'][flat]; return np.stack([place(t, i, q + k) for k in ((0, 0), (1, 0), (1, 1), (0, 1))], 1), i
