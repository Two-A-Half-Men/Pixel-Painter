# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixel-aligned unwrap: every flat area becomes one straight chart on whole texels."""
import bpy, bmesh, heapq, math, numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree
from . import core

def pixel_unwrap(ob, density, angle=2.0, pad=2, snap=True, size=None, like=None, reuse=True, mir=None, half=0.):
    """like: (w, h) of the painted texture. Pieces then keep their old direction and, with reuse, their outline and pixel size, so the painting survives exactly.
    snap: stretch pieces to whole texels. Without it every piece has exactly the density, also when it is slightly bent
    mir: from middle(). The middle of the model then runs between two texels (half = 0) or through one (half = .5)"""
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.faces.ensure_lookup_table(); M = ob.matrix_world; N = M.to_3x3().inverted_safe().transposed()
    uvl = bm.loops.layers.uv.active or bm.loops.layers.uv.new('UVMap'); nor = [(N @ f.normal).normalized() if f.normal.length else Vector((0, 0, 1)) for f in bm.faces]; seen = set(); charts = []; lim = math.cos(math.radians(angle))
    old = {l: l[uvl].uv.copy() for f in bm.faces for l in f.loops} if like else None; done = {}; num = {}; k = 0
    for f in bm.faces:
        for l in f.loops: num[l] = k; k += 1
    for f in bm.faces:
        if f.index in seen: continue
        seen.add(f.index); g = [f]; st = [f]
        while st:
            for e in st.pop().edges:
                if len(e.link_faces) != 2 or e.seam: continue
                if like and reuse and torn(e, uvl, like): continue
                for o in e.link_faces:
                    if o.index not in seen and nor[o.index].dot(nor[f.index]) >= lim: seen.add(o.index); g.append(o); st.append(o)
        n = nor[f.index]; z = Vector((0, 0, 1)); u = z.cross(n).normalized() if abs(n.z) < .9 else Vector((1, 0, 0)); v = n.cross(u).normalized(); u = v.cross(n).normalized()
        if like: u, v = old_axes(max(g, key=lambda k: k.calc_area()), old, M, n, u, v)
        ls = [l for q in g for l in q.loops]; P = np.array([(u.dot(M @ l.vert.co), v.dot(M @ l.vert.co)) for l in ls]) * density
        if not snap:                                                                            # bent faces look shorter from the front: make up for it
            k = 0; flat = 0.
            for q in g: X = P[k:k + len(q.loops)]; k += len(q.loops); flat += abs(area(X))
            real = sum(world_area(q, M) for q in g) * density * density
            if flat > 1e-9: P *= math.sqrt(real / flat)
        P -= P.min(0); s = P.max(0); want = s; P0 = P
        if like and reuse:
            O = np.array([old[l] for l in ls]) * like; near = (np.abs(O - np.rint(O)) < .02).mean(0) >= .5; keep = bool(mir) or not snap; low = O.min(0); O -= np.where(near | keep, np.floor(low + 1e-3), low); o = O.max(0) - (O.min(0) if keep else 0)
            if (np.abs(o - s) <= .2 * s + .6).all(): P = O; s = want = o                       # same size as before: reuse the old outline as it was
        r = np.maximum(np.round(want), 1) if snap else np.maximum(np.ceil(s - 1e-4), 1)
        if like and reuse and P is O: s = P.max(0) if keep else s; r = np.maximum(np.where(near | keep, np.ceil(s - 1e-3), r), 1); P = P * np.where(near | keep, 1, r / np.maximum(s, 1e-6)); O = P      # already lined up: do not stretch it for a bent corner
        elif snap: P *= r / np.maximum(s, 1e-6)
        if mir and not (like and reuse and P is O):
            ids = [num[l] for l in ls]; to = [int(mir[2][i]) for i in ids]; tw = done.get(frozenset(to)) if min(to) >= 0 else None; m = beside(charts[tw[0]], P0, [tw[1][i] for i in to]) if tw else flat_center(P0, g, mir, snap, half)
            if m: P, r = m
            if frozenset(ids) != frozenset(to): done[frozenset(ids)] = (len(charts), {i: a for a, i in enumerate(ids)})
        charts.append((ls, P, (int(r[0]), int(r[1]))))
    res = core.pack([c[2] for c in charts], pad, size=size)
    if not res: bm.free(); return None
    W, H, pos = res
    for (ls, P, _), (x, y) in zip(charts, pos):
        for l, p in zip(ls, P): l[uvl].uv = ((p[0] + x) / W, (p[1] + y) / H)
    bm.to_mesh(ob.data); bm.free(); ob.data.update(); return W, H, len(charts)

def flat_center(P, g, mir, snap, half):
    """line a flat piece up with the middle of the model. P: its points in texels, face after face. None when the middle does not run straight through it"""
    ax, at = mir[0], mir[1]; pts = []; k = 0; X = [[l.vert.co[ax] - at for l in f.loops] for f in g]; eps = 1e-5 + max(abs(x) for q in X for x in q) * 1e-5
    for x in X:
        n = len(x); q = P[k:k + n]; k += n
        for i in range(n):
            j = (i + 1) % n
            if abs(x[i]) <= eps: pts.append(q[i])
            elif abs(x[j]) > eps and x[i] * x[j] < 0: pts.append(q[i] + (q[j] - q[i]) * (x[i] / (x[i] - x[j])))
    if len(pts) < 2: return None
    pts = np.array(pts); d = np.ptp(pts, axis=0); a = int(d[0] > d[1])
    if d[a] > .1 or d[1 - a] < .3: return None                                                    # slanted, or only touched in one corner
    P = P - P.min(0); s = P.max(0); m = float(pts[:, a].mean()); w = float(s[a]); r = np.maximum(np.floor(s + .5) if snap else np.ceil(s - 1e-4), 1); left, right = m, w - m
    if snap: P[:, 1 - a] *= r[1 - a] / max(s[1 - a], 1e-6)
    if min(left, right) < .02:                                                                    # half a model: the middle is the edge of the piece
        n = max(math.floor(w - half + .5), 0 if half else 1) + half if snap else w; P[:, a] *= n / max(w, 1e-6); P[:, a] += half if left < .02 else (half - n) % 1
    elif snap and abs(left - right) < max(.05, .01 * w): n = max(math.floor(w / 2 - half + .5), 0 if half else 1) + half; P[:, a] *= 2 * n / w
    else: k = r[a] / max(w, 1e-6) if snap else 1; P[:, a] *= k; P[:, a] += (half - m * k) % 1
    P[:, a] -= math.floor(P[:, a].min() + 1e-3); r[a] = max(math.ceil(P[:, a].max() - 1e-3), 1); return P, r
def beside(c, P, i):
    """the same piece on the other side gets the same grid, mirrored, without turning its picture around"""
    q = c[1][i]; out = np.empty_like(P); A = (P - P.mean(0)).T @ (q - q.mean(0))
    if abs(A[0, 0]) + abs(A[1, 1]) < abs(A[0, 1]) + abs(A[1, 0]): q = q[:, ::-1]; A = A[:, ::-1]; size = c[2][::-1]
    else: size = c[2]
    for a in range(2): out[:, a] = q[:, a] if A[a, a] >= 0 else size[a] - q[:, a]
    return (out, np.array(size, float)) if abs((out - out.mean(0)) - (P - P.mean(0))).max() < max(1.5, .1 * float(np.ptp(P, axis=0).max())) else None

def world_area(f, M):
    v = [M @ l.vert.co for l in f.loops]; return sum(((v[i] - v[0]).cross(v[i + 1] - v[0]) for i in range(1, len(v) - 1)), Vector()).length / 2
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

def mirror(ob):
    """the middle of a model that is the same on both sides: axis, position and for every loop its partner on the other side (-1: none). None when there is no middle"""
    me = ob.data; n = len(me.vertices)
    if not n or not len(me.polygons): return None
    co = np.empty(n * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3).astype(float); lo, hi = co.min(0), co.max(0); tol = max(float((hi - lo).max()) * 1e-3, 1e-7); tree = KDTree(n); best = None
    for i, c in enumerate(co): tree.insert(c, i)
    tree.balance()
    for ax in (0, 1):
        if hi[ax] - lo[ax] < tol * 4: continue
        for at in dict.fromkeys((0., float(lo[ax] + hi[ax]) / 2)):
            if not lo[ax] + tol < at < hi[ax] - tol: continue
            q = co.copy(); q[:, ax] = 2 * at - q[:, ax]; m = np.full(n, -1)
            for i, c in enumerate(q):
                _, j, d = tree.find(c)
                if d <= tol: m[i] = j
            w = (m >= 0).mean()
            if w >= .5 and (best is None or w > best[0] + .02): best = (w, ax, at, m)
    if best is None: return None
    _, ax, at, m = best; at = float(at); same = [min(k for _, k, _ in tree.find_range(c, tol * .01 + 1e-7)) for c in co]       # corners in the same spot count as one: whole faces tell them apart
    vs = [[same[v] for v in p.vertices] for p in me.polygons]; ms = [[same[m[v]] if m[v] >= 0 else -1 for v in p.vertices] for p in me.polygons]; faces = {}; lp = np.full(len(me.loops), -1); nor = np.array([p.normal for p in me.polygons]); flip = np.ones(3); flip[ax] = -1
    for i, v in enumerate(vs): faces.setdefault(tuple(sorted(v)), []).append(i)
    for i, k in enumerate(ms):
        o = faces.get(tuple(sorted(k)))
        if not o: continue
        o = max(o, key=lambda f: nor[f] @ (nor[i] * flip)); st, so = me.polygons[i].loop_start, me.polygons[o].loop_start
        for a, j in enumerate(k): lp[st + a] = so + vs[o].index(j)
    return ax, at, lp

def middle(ob):
    """like mirror(), but also for half a model with a Mirror modifier and for models whose sides are damaged. Returns (axis, position, partners), is it half a model"""
    me = ob.data; n = len(me.vertices)
    if not n or not len(me.polygons): return None, False
    co = np.empty(n * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3).astype(float); lo, hi = co.min(0), co.max(0); size = max(float((hi - lo).max()), 1e-7); none = np.full(len(me.loops), -1)
    for m in ob.modifiers:
        if m.type != 'MIRROR' or not m.show_viewport: continue
        R = ob.matrix_world.inverted_safe() @ m.mirror_object.matrix_world if m.mirror_object else None
        for k in range(3):
            if not m.use_axis[k]: continue
            v = np.array(R.to_3x3().col[k].normalized()) if R else np.eye(3)[k]; ax = int(abs(v).argmax()); at = float(R.translation[ax]) if R else 0.
            if abs(v[ax]) < .9999 or ax == 2: continue
            x = co[:, ax] - at; tol = max(m.merge_threshold if m.use_mirror_merge else 0, size * 1e-5); tol = min(tol, size * .01)
            if (x.min() > -tol or x.max() < tol) and (abs(x) <= tol).sum() > 1: return (ax, at, none), True
    r = mirror(ob)
    if r: return r, False
    tree = KDTree(n); best = None
    for i, c in enumerate(co): tree.insert(c, i)
    tree.balance()
    for ax in (0, 1):                                                                             # dented or uneven: which direction still looks about the same on both sides?
        w = hi[ax] - lo[ax]
        if w < size * .01: continue
        for at in (0., float(lo[ax] + hi[ax]) / 2):
            if not lo[ax] + w * .2 < at < hi[ax] - w * .2: continue
            q = co.copy(); q[:, ax] = 2 * at - q[:, ax]; d = np.array([tree.find(c)[2] for c in q]); fit = float((d < size * .06).mean()) - float(d.mean()) / size
            if fit > .6 and (best is None or fit > best[0] + .03): best = (fit, ax, at)
    return ((best[1], best[2], none) if best else None), False

def on_middle(ob, W, H, mir, half):
    """(how many faces have the middle of the model on the grid, how many faces it runs through)"""
    me = ob.data; uv = get_uv(me).reshape(-1, 2).astype(float) * (W, H); X = np.array([v.co[mir[0]] - mir[1] for v in me.vertices]); vi = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', vi); good = total = 0; eps = 1e-5 + abs(X).max() * 1e-5; near = np.array([X[list(p.vertices)].min() <= eps and X[list(p.vertices)].max() >= -eps for p in me.polygons], bool)
    for f in np.flatnonzero(near):
        p = me.polygons[int(f)]; l = np.arange(p.loop_start, p.loop_start + p.loop_total); m = middle_line(me, mir, [0], [l], vi, X, uv[l], {int(k): i for i, k in enumerate(l)})
        if len(m) < 2 or np.ptp(m, axis=0).max() < .3: continue
        d = np.ptp(m, axis=0); q = m[:, int(d[0] > d[1])] - half; total += 1; good += bool((abs(q - np.rint(q)) < .05).all())
    return good, total

def round_unwrap(ob, density, mir=None, whole=True, **k):
    """seam_unwrap() for any object. Half a model (whole = False) is laid out together with its mirror image, so the middle comes out straight, and only the real half gets a place"""
    if whole or not mir: return seam_unwrap(ob, density, mir=mir, **k)
    me = ob.data; n = len(me.vertices); ax, at = mir[0], mir[1]; co = np.empty(n * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3); x = co[:, ax] - at; size = float(np.ptp(co, axis=0).max()); tol = size * 1e-5
    for m in ob.modifiers:
        if m.type == 'MIRROR' and m.use_mirror_merge: tol = max(tol, min(m.merge_threshold, size * .01))
    on = abs(x) <= tol; to = np.where(on, np.arange(n), 0); to[~on] = n + np.arange(int((~on).sum())); other = co[~on].copy(); other[:, ax] = 2 * at - other[:, ax]; V = co.copy(); V[on, ax] = at; F = [list(p.vertices) for p in me.polygons]; G = []; lp = np.full(len(me.loops), -1); st = len(me.loops); more = []
    for p, f in zip(me.polygons, F):
        if on[f].all(): lp[p.loop_start:p.loop_start + len(f)] = np.arange(p.loop_start, p.loop_start + len(f)); continue
        G.append([int(to[v]) for v in reversed(f)]); lp[p.loop_start:p.loop_start + len(f)] = np.arange(st + len(f) - 1, st - 1, -1); more.extend(range(p.loop_start + len(f) - 1, p.loop_start - 1, -1)); st += len(f)
    full = bpy.data.meshes.new('pxs_whole'); full.from_pydata(np.concatenate([V, other]).tolist(), [], F + G); cut = {tuple(sorted(e.vertices)) for e in me.edges if e.use_seam}; cut |= {tuple(sorted((int(to[a]), int(to[b])))) for a, b in cut}
    for e in full.edges: e.use_seam = tuple(sorted(e.vertices)) in cut
    full.uv_layers.new(name='UVMap'); o = bpy.data.objects.new('pxs_whole', full); vl = bpy.context.view_layer; act = vl.objects.active; sp = bpy.context.space_data
    try:
        (ob.users_collection[0] if ob.users_collection else bpy.context.scene.collection).objects.link(o); o.matrix_world = ob.matrix_world.copy()
        if sp and sp.type == 'VIEW_3D' and sp.local_view: o.local_view_set(sp, True)
        vl.update(); vl.objects.active = o; r = seam_unwrap(o, density, mir=(ax, at, np.concatenate([lp, np.array(more, int)])), own=len(me.loops), **k)
        if r:
            if not me.uv_layers.active: me.uv_layers.new(name='UVMap')
            set_uv(me, get_uv(full)[:len(me.loops) * 2])
    finally: bpy.data.objects.remove(o); bpy.data.meshes.remove(full); vl.objects.active = act
    return r

def middle_line(me, mir, fs, L, vi, X, q, k0):
    """where the middle of the model runs through a piece: points in texels"""
    out = []; eps = 1e-5 + abs(X).max() * 1e-5
    for f in fs:
        l = L[f]; x = X[vi[l]]; p = q[[k0[i] for i in l]]
        for i in range(len(l)):
            j = (i + 1) % len(l)
            if abs(x[i]) <= eps: out.append(p[i])
            elif abs(x[j]) > eps and x[i] * x[j] < 0: t = x[i] / (x[i] - x[j]); out.append(p[i] + (p[j] - p[i]) * t)
    return np.unique(np.round(np.array(out).reshape(-1, 2), 6), axis=0)

def turn(q, t): c, s = math.cos(t), math.sin(t); return q @ np.array(((c, s), (-s, c)))
def quarter(t): return (t + math.pi / 4) % (math.pi / 2) - math.pi / 4                           # smallest turn that ends level or upright

def reflection(q, o):
    """is the flat piece itself the same on both sides, or was it cut open on one side only?"""
    a = q - q.mean(0); b = a[o]; A = b.T @ a; f = math.atan2(A[0, 1] + A[1, 0], A[0, 0] - A[1, 1]); c, s = math.cos(f), math.sin(f); return bool(np.percentile(np.abs(b - a @ np.array(((c, s), (s, -c)))).max(1), 98) < max(.6, .04 * float(np.ptp(a, axis=0).max())))

def center(me, mir, fs, ls, q, snap, half, L, vi, X):
    """put the middle of the model exactly between two pixels (half = 0) or through the middle of one (half = .5). Returns the points and size of the piece, or None when the middle does not run through it"""
    lp = mir[2]; k0 = {int(l): i for i, l in enumerate(ls)}; other = [k0.get(int(lp[l]), -1) for l in ls]
    if min(other) >= 0 and reflection(q, np.array(other)):                                # the piece is its own mirror image
        o = np.array(other); c = q.mean(0); a = q - c; b = a[o]; A = b.T @ a; f = math.atan2(A[0, 1] + A[1, 0], A[0, 0] - A[1, 1]); t = quarter(-f / 2); a = turn(a, t); ax = 0 if math.cos(f + 2 * t) < 0 else 1; sg = np.array((-1, 1) if ax == 0 else (1, -1))
        d = a - a[o] * sg; a[:, ax] -= d[:, ax].mean() / 2; a = (a + a[o] * sg) / 2; s = a.max(0) - a.min(0); r = np.maximum(np.floor(s + .5) if snap else np.ceil(s - 1e-4), 1); h = s[ax] / 2
        n = max(np.floor(h - half + .5) if snap else np.ceil(h - half - 1e-4), 0 if half else 1) + half
        if snap: a *= [(n / h if h > 1e-6 else 1) if i == ax else r[i] / max(s[i], 1e-6) for i in (0, 1)]
        a[:, 1 - ax] -= a[:, 1 - ax].min(); a[:, ax] += n; r[ax] = 2 * n; return a, r
    p = middle_line(me, mir, fs, L, vi, X, q, k0)
    if len(p) < 2: return None
    c = p.mean(0); _, e, V = np.linalg.svd(p - c, full_matrices=False); e = e / math.sqrt(len(p))
    if e[0] < .3 or e[1] > .25: return None                                                       # too short or too bent to be a line
    q = turn(q, quarter(-math.atan2(V[0, 1], V[0, 0]))); p = middle_line(me, mir, fs, L, vi, X, q, k0); ax = int(p[:, 0].std() > p[:, 1].std()); m = p[:, ax].mean() - q.min(0)[ax]; q = q - q.min(0); s = q.max(0)
    if snap: k = np.maximum(np.floor(s + .5), 1) / np.maximum(s, 1e-6); q = q * k; m *= k[ax]
    d = (half - m) % 1; d = 0 if min(d, 1 - d) < 1e-3 else d; q[:, ax] += d; return q, np.maximum(np.ceil(q.max(0) - 1e-3), 1)

def blender_unwrap(ob):
    """Blender's own unwrap of the whole object along its seams. Other selected objects are left alone"""
    me = ob.data; sel = np.empty(len(me.polygons), bool); me.polygons.foreach_get('select', sel); hid = np.empty(len(me.polygons), bool); me.polygons.foreach_get('hide', hid)
    if not me.uv_layers.active: me.uv_layers.new(name='UVMap')
    ts = bpy.context.tool_settings; keep = tuple(ts.mesh_select_mode); vl = bpy.context.view_layer; others = [o for o in vl.objects if o != ob and o.select_get()]; mine = ob.select_get(); picks = []
    for k in (me.vertices, me.edges): a = np.empty(len(k), bool); k.foreach_get('select', a); picks.append(a)
    for o in others: o.select_set(False)
    try:
        ob.select_set(True); bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.reveal(select=False); ts.mesh_select_mode = (False, False, True); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.uv.unwrap(method='ANGLE_BASED', fill_holes=True, correct_aspect=False, margin=.01); bpy.ops.mesh.select_all(action='DESELECT')
    finally:
        ts.mesh_select_mode = keep; bpy.ops.object.mode_set(mode='OBJECT'); ob.select_set(mine)
        for o in others: o.select_set(True)
    me.polygons.foreach_set('hide', hid); me.polygons.foreach_set('select', sel)
    for k, a in zip((me.vertices, me.edges), picks): k.foreach_set('select', a)

def regular(me):
    """is this mesh made of neat rows of four-sided faces, like a ring, a tube or a ball?"""
    n = len(me.polygons)
    if n < 12 or n > 200000: return False
    k = np.empty(n, np.int32); me.polygons.foreach_get('loop_total', k)
    if (k == 4).mean() < .85: return False
    v = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', v); e = np.empty(len(me.loops), np.int32); me.loops.foreach_get('edge_index', e); ne = np.bincount(e, minlength=len(me.edges)); ed = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ed); ed = ed.reshape(-1, 2)
    if not len(ed) or (ne > 2).any(): return False
    inner = np.ones(len(me.vertices), bool); inner[ed[ne < 2].ravel()] = False; deg = np.bincount(ed.ravel(), minlength=len(me.vertices)); return bool(inner.sum()) and bool((deg[inner] != 4).mean() <= .04)

def rows(ob, wide=2.4):
    """lay every patch of four-sided faces out as a straight grid, so the pixels run along the rows of faces. Everything else gets auto seams"""
    from . import seams
    me = ob.data; m = seams.Mesh(ob); mir = m.mir; size = max(float(np.ptp(m.lo, axis=0).max()), 1e-9); left = {f for f in range(m.nf) if len(m.L[f]) == 4 and m.fa[f] > 1e-12}; cen = np.array([m.lo[m.v[l]].mean(0) for l in m.L]); nor = np.array([p.normal for p in me.polygons]).reshape(-1, 3); mid = mir[1] if mir and mir[0] == 0 else float(m.lo[:, 0].min() + m.lo[:, 0].max()) / 2
    good = -nor[:, 1] - (2 * cen[:, 1] + 2 * abs(cen[:, 0] - mid) + .5 * abs(cen[:, 2] - float(m.lo[:, 2].min() + m.lo[:, 2].max()) / 2)) / size; order = sorted(left, key=lambda f: -round(float(good[f]), 5)); patches = []; side = ((0, -1), (1, 0), (0, 1), (-1, 0)); ln = m.len.tolist(); tw = m.tw; L = m.L; F = m.f; up = m.co[:, 2]
    def lay(start):
        l = L[start]; best = max(range(4), key=lambda r: (sum(up[m.v[l[k]]] * (1 if (k + r) % 4 > 1 else -1) for k in range(4)), -r)); heap = []; at = {}; cell = {}
        def reach(f, i, j, r, d): heapq.heappush(heap, (d, j, i, f, r))
        reach(start, 0, 0, best, 0)
        for k in range(4):                                                                        # begin on both sides of the middle at once
            t = tw[l[k]]
            if t >= 0 and mir and m.mh[l[k]] == t and F[t] in left: c = (k + best) % 4; reach(F[t], side[c][0], side[c][1], ((c + 2) - (t - L[F[t]][0])) % 4, 0)
        while heap:
            d, j, i, f, r = heapq.heappop(heap)
            if f in at or (i, j) in cell: continue
            at[f] = (i, j, r); cell[i, j] = f
            for k in range(4):
                t = tw[L[f][k]]
                if t >= 0 and F[t] in left and F[t] not in at: c = (k + r) % 4; reach(F[t], i + side[c][0], j + side[c][1], (c + 2 - (t - L[F[t]][0])) % 4, d + 1)
        return at
    def spans(at):
        A = {}, {}
        for f, (i, j, r) in at.items():
            h = [ln[L[f][(c - r) % 4]] for c in range(4)]; A[0].setdefault(i, []).append((h[0] + h[2]) / 2); A[1].setdefault(j, []).append((h[1] + h[3]) / 2)
        return [{k: float(np.mean(v)) for k, v in a.items()} for a in A], [{k: float(np.median(v)) for k, v in a.items()} for a in A]
    for start in order:
        if start not in left: continue
        at = lay(start)
        for _ in range(6):                                                                        # faces that would be squeezed too much start a patch of their own
            med = spans(at)[1]; keep = {start}
            for f, (i, j, r) in at.items():
                h = [ln[L[f][(c - r) % 4]] for c in range(4)]; a, b = (h[0] + h[2]) / 2 / max(med[0][i], 1e-12), (h[1] + h[3]) / 2 / max(med[1][j], 1e-12)
                if 1 / wide <= a <= wide and 1 / wide <= b <= wide: keep.add(f)
            seen = {start}; st = [start]
            while st:
                f = st.pop(); i, j, r = at[f]
                for k in range(4):
                    t = tw[L[f][k]]; c = (k + r) % 4
                    if t >= 0 and F[t] in keep and F[t] not in seen and at[F[t]][:2] == (i + side[c][0], j + side[c][1]): seen.add(F[t]); st.append(F[t])
            if len(seen) == len(at): break
            at = {f: at[f] for f in at if f in seen}
        left -= at.keys(); patches.append(at)
    rest = [f for f in range(m.nf) if not any(f in at for at in patches)] if len(patches) < 50 else sorted(set(range(m.nf)) - {f for at in patches for f in at}); was = np.empty(len(me.edges), bool); me.edges.foreach_get('use_seam', was); uv = np.zeros((len(me.loops), 2))
    if rest:
        P = seams.grow(m, rest, 1.15); cut = np.zeros(len(me.edges), bool); cut[list(seams.cuts(m, P))] = True
        for at in patches:
            for f in at:
                for l in L[f]: cut[m.e[l]] = True
        me.edges.foreach_set('use_seam', cut); me.update()
        try: blender_unwrap(ob); uv = get_uv(me).reshape(-1, 2).astype(float) * 4
        finally: me.edges.foreach_set('use_seam', was); me.update()
    elif not me.uv_layers.active: me.uv_layers.new(name='UVMap')
    x0 = 6.; unit = .05 / max(float(np.median(m.len)), 1e-12)
    for at in patches:
        w = spans(at)[0]; pos = []
        for a in w:
            c = {}; x = 0.
            for k in range(min(a), max(a) + 2): c[k] = x; x += a.get(k, 0) * unit
            pos.append(c)
        for f, (i, j, r) in at.items():
            for k in range(4): c = (k + r) % 4; uv[L[f][k]] = (x0 + pos[0][i + (c in (1, 2))], pos[1][j + (c in (2, 3))])
        x0 += pos[0][max(pos[0])] + .5
    set_uv(me, uv)

def seam_unwrap(ob, density, pad=2, size=None, snap=True, mir=None, half=0., follow=False, own=None):
    """Blender's unwrap along the marked seams, then every piece is straightened, scaled to the density and packed on whole texels.
    mir: from mirror(). The middle of the model then runs between two texels (half = 0) or through the middle of one (half = .5), and both sides get mirrored pieces
    own: only the first so many corners need a place on the texture"""
    me = ob.data; old = get_uv(me) if me.uv_layers.active else None; rows(ob) if follow else blender_unwrap(ob); M = ob.matrix_world; uv = get_uv(me).reshape(-1, 2).astype(float); pt = points(me, uv * 4096); isl = pieces(me, pt); L = [np.arange(p.loop_start, p.loop_start + p.loop_total) for p in me.polygons]; vi = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', vi); co = np.array([M @ v.co for v in me.vertices]); charts = []; X = np.array([v.co[mir[0]] - mir[1] for v in me.vertices]) if mir else None
    for k in np.unique(isl):
        fs = np.flatnonzero(isl == k); ls = np.concatenate([L[f] for f in fs]); wa = sum(float(np.linalg.norm(sum(np.cross(co[vi[l[i]]] - co[vi[l[0]]], co[vi[l[i + 1]]] - co[vi[l[0]]]) for i in range(1, len(l) - 1)))) / 2 for f in fs for l in (L[f],)); ua = sum(abs(area(uv[L[f]])) for f in fs); q = uv[ls] * math.sqrt(wa / ua if ua > 1e-12 else 0) * density
        e = np.concatenate([np.roll(uv[L[f]], -1, 0) - uv[L[f]] for f in fs]); w = np.hypot(e[:, 0], e[:, 1]); a4 = 4 * np.arctan2(e[:, 1], e[:, 0]); t = -math.atan2((w * w * np.sin(a4)).sum(), (w * w * np.cos(a4)).sum()) / 4; c, s = math.cos(t), math.sin(t); q = q @ np.array(((c, s), (-s, c)))        # most edges end up level or upright
        if mir:
            P = {int(mir[2][l]) for l in ls}; tw = next((c for c in charts if len(c[0]) == len(ls) and -1 not in P and P == {int(l) for l in c[0]}), None)
            if tw: at = {int(l): i for i, l in enumerate(tw[0])}; q = tw[1][[at[int(mir[2][l])] for l in ls]] * (-1, 1) + (tw[2][0], 0); charts.append((ls, q, tw[2])); continue       # the other side: the same piece, mirrored
            m = center(me, mir, fs, ls, q, snap, half, L, vi, X)
            if m: charts.append((ls, m[0], (int(round(m[1][0])), int(round(m[1][1]))))); continue
        q -= q.min(0); s = q.max(0); r = np.maximum(np.floor(s + .5) if snap else np.ceil(s - 1e-4), 1); q *= r / np.maximum(s, 1e-6) if snap else 1; charts.append((ls, q, (int(r[0]), int(r[1]))))
    if own is not None:
        cut, charts = charts, []
        for ls, q, _ in cut:
            k = ls < own
            if k.any(): q = q[k] - np.floor(q[k].min(0) + 1e-3); r = np.maximum(np.ceil(q.max(0) - 1e-3), 1); charts.append((ls[k], q, (int(r[0]), int(r[1]))))
    res = core.pack([c[2] for c in charts], pad, size=size)
    if not res:
        if old is not None: set_uv(me, old)
        return None
    W, H, pos = res; out = uv.copy()
    for (ls, q, _), p in zip(charts, pos): out[ls] = (q + p) / (W, H)
    set_uv(me, out); return W, H, len(charts)

def together(obs, one, size=None, pad=2):
    """unwrap several objects with one(ob) -> (width, height, pieces), then pack the pieces of all of them on one sheet. When something does not fit, every object keeps its old UVs"""
    vl = bpy.context.view_layer; act = vl.objects.active; had = [get_uv(o.data) if o.data.uv_layers.active else None for o in obs]; C = []; res = None
    try:
        for i, o in enumerate(obs):
            vl.objects.active = o; r = one(o); me = o.data
            if not r: return None
            uv = get_uv(me).reshape(-1, 2).astype(float) * r[:2]; n = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('loop_total', n); k = np.repeat(pieces(me, points(me, uv)), n); order = np.argsort(k, kind='stable')
            for ls in np.split(order, np.flatnonzero(np.diff(k[order])) + 1): q = uv[ls] - np.floor(uv[ls].min(0) + 1e-3); s = np.maximum(np.ceil(q.max(0) - 1e-3), 1); C.append((i, ls, q, (int(s[0]), int(s[1]))))
        res = core.pack([c[3] for c in C], pad, size=size)
        if not res: return None
        W, H, pos = res; out = [np.zeros((len(o.data.loops), 2)) for o in obs]
        for (i, ls, q, _), p in zip(C, pos): out[i][ls] = (q + p) / (W, H)
        for o, a in zip(obs, out): set_uv(o.data, a)
        return W, H, len(C)
    finally:
        vl.objects.active = act
        for o, a in zip(obs, had) if not res else ():
            if a is not None: set_uv(o.data, a)
            elif o.data.uv_layers.active: o.data.uv_layers.remove(o.data.uv_layers.active)

# ---------------------------------------------------------------- carrying textures over to new UVs
class Mover:
    """moves any texture of a mesh from its old UVs to its new ones, one new texel at a time"""
    def __init__(s, me, old):
        me.calc_loop_triangles(); n = len(me.loop_triangles); L = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('loops', L); L = L.reshape(-1, 3); T = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('vertices', T); V = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', V); s.V = V.reshape(-1, 3)[T.reshape(-1, 3)].astype(float); s.a = old.reshape(-1, 2)[L].astype(float); s.b = get_uv(me).reshape(-1, 2)[L].astype(float); mi = np.empty(n, np.int32); me.loop_triangles.foreach_get('material_index', mi); s.mi = mi; s.memo = {}
    def table(s, W, H, w, h, mats, pad=2):
        """for a W x H target and w x h source: target y, x, source y, x, triangle, and which texels are owned"""
        key = (W, H, w, h, tuple(sorted(mats)), pad)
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
        own = src[..., 0] >= 0; ys, xs = np.nonzero(own); r = s.memo[key] = (ys, xs, src[ys, xs, 0], src[ys, xs, 1], src[ys, xs, 2], core.bleed_map(own, pad)); return r
    def frames(s, uv):
        """texture directions of every triangle in object space"""
        e1, e2 = s.V[:, 1] - s.V[:, 0], s.V[:, 2] - s.V[:, 0]; d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]; det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]; det = np.where(abs(det) < 1e-14, 1, det)[:, None]
        T = (e1 * d2[:, 1:] - e2 * d1[:, 1:]) / det; B = (e2 * d1[:, :1] - e1 * d2[:, :1]) / det; u = lambda k: k / np.maximum(np.linalg.norm(k, axis=1), 1e-12)[:, None]; return u(T), u(B)
    def take(s, a, W, H, mats, normal=False, pad=2):
        """the texels this mesh owns in the new texture: y, x, color, and the padding around them"""
        ys, xs, sy, sx, t, bleed = s.table(W, H, a.shape[1], a.shape[0], mats, pad); c = a[sy, sx]
        if normal and len(t):                                                                  # a turned piece needs its bump directions turned too
            To, Bo = s.frames(s.a); Tn, Bn = s.frames(s.b); n = (c[:, :2].astype(float) - 128) / 127; v = To[t] * n[:, :1] + Bo[t] * n[:, 1:]; x, y = (v * Tn[t]).sum(1), (v * Bn[t]).sum(1); g = np.clip((Tn[t] * Bn[t]).sum(1), -.95, .95); m = np.stack([x - g * y, y - g * x], 1) / (1 - g * g)[:, None]; c = c.copy(); c[:, :2] = np.clip(np.rint(m * 127 + 128), 0, 255)
        return ys, xs, c, bleed
    def move(s, a, W, H, mats, fill, normal=False):
        ys, xs, c, (bt, bf) = s.take(a, W, H, mats, normal); out = np.empty((H, W, 4), np.uint8); out[:] = fill; out[ys, xs] = c; f = out.reshape(-1, 4); f[bt] = f[bf]; return out
def paste(parts, W, H, fill, normal=False):
    """one new texture from several meshes. parts: [(Mover, its old texture, material numbers)]"""
    out = np.empty((H, W, 4), np.uint8); out[:] = fill; own = np.zeros((H, W), bool)
    for mv, a, mats in parts: ys, xs, c, _ = mv.take(a, W, H, mats, normal, 0); out[ys, xs] = c; own[ys, xs] = True
    t, f = core.bleed_map(own, 2); o = out.reshape(-1, 4); o[t] = o[f]; return out

# ---------------------------------------------------------------- pixels that run across dents and folds
def flow(ob, density, limit, like, pad=2, only=None):
    """lay bent areas out as one connected grid: every four-sided patch gets whole rows and columns, shared with its neighbours, so pixels line up across
    every fold. Everything else keeps its place and pixels. only: faces to use, else every bent area. Returns (width, height, pieces, faces changed)"""
    me = ob.data; W, H = like; bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table(); uvl = bm.loops.layers.uv.active; num = bm.faces.layers.int.new('pp_n'); M = ob.matrix_world; old = {}
    N = M.to_3x3().inverted_safe().transposed(); nor = {f: (N @ f.normal).normalized() if f.normal.length else Vector((0, 0, 1)) for f in bm.faces}; seam = lambda e: e.seam or len(e.link_faces) != 2; lim = math.cos(math.radians(limit)); size = np.array(like, float)
    bend = lambda e: nor[e.link_faces[0]].dot(nor[e.link_faces[1]])
    # areas: faces joined over folds up to the limit
    ok = lambda f: len(f.verts) <= 4 and (only is None or only[f.index]); todo = set(); seen = set()
    for f in bm.faces:
        if f in seen or not ok(f): continue
        seen.add(f); g = [f]; st = [f]
        while st:
            for e in st.pop().edges:
                if seam(e) or bend(e) < lim: continue
                for o in e.link_faces:
                    if o not in seen and ok(o): seen.add(o); g.append(o); st.append(o)
        inner = {e for f in g for e in f.edges if not seam(e) and all(o in seen for o in e.link_faces) and bend(e) >= lim}
        if len(g) > 1 and any(torn(e, uvl, like) for e in inner): todo |= set(g)                       # already connected areas stay as they are
    if not todo: bm.free(); return None
    # the other faces keep their pixels: whole old pieces are only moved
    charts = []; left = [f for f in bm.faces if f not in todo]; seen = set(); isl = []
    for f in left:
        if f in seen: continue
        seen.add(f); g = [f]; st = [f]
        while st:
            for e in st.pop().edges:
                if len(e.link_faces) != 2 or torn(e, uvl, like): continue
                for o in e.link_faces:
                    if o not in seen and o not in todo: seen.add(o); g.append(o); st.append(o)
        isl.append(g)
    same = {}
    for g in isl:                                                                                # pieces that share the same pixels keep sharing them
        P = np.array([l[uvl].uv for f in g for l in f.loops]) * size; same.setdefault(tuple(np.round(np.r_[P.min(0), P.max(0)], 1)), []).append(g)
    for G in same.values():
        ls = [(f.index, k) for g in G for f in g for k in range(len(f.loops))]; P = np.array([l[uvl].uv for g in G for f in g for l in f.loops]) * size; P -= np.floor(P.min(0) + 1e-3); s = np.maximum(np.ceil(P.max(0) - 1e-3), 1); charts.append((ls, P, (int(s[0]), int(s[1]))))
    # triangles become four-sided patches again; remember which corner belongs to which old face
    was = {}
    for f in todo:
        for k, l in enumerate(f.loops): was.setdefault((f.index, l.vert.index), k); old[(f.index, l.vert.index)] = np.array(l[uvl].uv) * size
        f[num] = f.index
    tris = [f for f in todo if len(f.verts) == 3]; quads = [([v for v in f.verts], [f]) for f in todo if len(f.verts) == 4]; pairs = []
    P3 = {v: M @ v.co for f in todo for v in f.verts}
    def ring(a, b, e):
        """corners of two triangles that share edge e, in order"""
        x, y = [l for l in a.loops if l.edge == e][0], [v for v in b.verts if v not in e.verts][0]; return [x.vert, y, x.link_loop_next.vert, x.link_loop_prev.vert]
    for e in {e for f in tris for e in f.edges if not seam(e)}:
        a, b = e.link_faces
        if a not in todo or b not in todo or len(a.verts) != 3 or len(b.verts) != 3 or bend(e) < lim: continue
        q = ring(a, b, e); p = [P3[v] for v in q]; bad = 0.
        for i in range(4): u, w = p[i - 1] - p[i], p[(i + 1) % 4] - p[i]; bad += abs(math.pi / 2 - u.angle(w, math.pi / 2))
        d1, d2 = (p[0] - p[2]).length, (p[1] - p[3]).length; pairs.append((bad + (1 - bend(e)) * 2 + abs(d1 - d2) / max(d1, d2, 1e-9) - (.6 if not torn(e, uvl, like) else 0), e.index, q, a, b))
    used = set()
    for _, _, q, a, b in sorted(pairs, key=lambda k: k[:2]):
        if a in used or b in used: continue
        used |= {a, b}; quads.append((q, [a, b]))
    rest = [f for f in tris if f not in used]; patch = {f: i for i, (_, F) in enumerate(quads) for f in F}; nq = len(quads); quads += [(list(f.verts), [f]) for f in rest]; patch.update({f: nq + i for i, f in enumerate(rest)})
    area3 = lambda i: sum(f.calc_area() for f in quads[i][1]); link = {}
    for f in todo:
        for e in f.edges:
            if not seam(e) and bend(e) >= lim:
                a, b = [patch.get(k) for k in e.link_faces]
                if a is not None and b is not None and a != b: link.setdefault(patch[f], []).append((b if patch[f] == a else a, e, bend(e)))
    # walk over the patches, flattest folds first, and give each one its place in the grid
    where = {}; pieces_ = []; order = sorted(range(len(quads)), key=lambda i: (i >= nq, -area3(i)))
    import heapq
    for s0 in order:
        if s0 in where: continue
        cell = {}; v = quads[s0][0]; where[s0] = dict(zip(v, ((0, 0), (1, 0), (1, 1), (0, 1)))); cell[(0, 0)] = s0; mem = [s0]; heap = []; n = 0
        def push(i):
            nonlocal n
            for j, e, c in link.get(i, ()):
                if j not in where: n += 1; heapq.heappush(heap, (j >= nq, 1 - c, n, i, j, e))
        push(s0)
        while heap:
            _, _, _, i, j, e = heapq.heappop(heap)
            if j in where: continue
            a, b = e.verts
            if a not in where[i] or b not in where[i]: continue
            A, B = np.array(where[i][a]), np.array(where[i][b]); D = B - A
            if abs(D).sum() != 1: continue                                                       # a slanted side of a single triangle: nothing lines up there
            ins = np.mean([where[i][k] for k in where[i]], 0); out = np.array((-D[1], D[0])); out = out if (ins - (A + B) / 2) @ out < 0 else -out; key = tuple(np.minimum(np.minimum(A, B), np.minimum(A, B) + out))
            if key in cell: continue
            q = quads[j][0]
            if len(q) == 4:
                k = q.index(a); nb = q[(k + 1) % 4], q[k - 1]
                if b not in nb: continue
                o = q[(k + 2) % 4]; far = nb[1] if nb[0] == b else nb[0]; where[j] = {a: tuple(A), b: tuple(B), far: tuple(A + out), o: tuple(B + out)}
            else: t = next(x for x in q if x not in (a, b)); da, db = (P3[t] - P3[a]).length, (P3[t] - P3[b]).length; where[j] = {a: tuple(A), b: tuple(B), t: tuple((A if da <= db else B) + out)}
            cell[key] = j; mem.append(j); push(j)
        pieces_.append(mem)
    changed = 0
    for mem in pieces_:
        # width of every column and height of every row, in whole pixels. What was there before counts, so painting stays sharp
        side = ({}, {})
        for i in mem:
            w = where[i]; vs = list(w)
            for x in range(len(vs)):
                for y in range(x + 1, len(vs)):
                    a, b = vs[x], vs[y]; A, B = w[a], w[b]
                    if abs(A[0] - B[0]) + abs(A[1] - B[1]) != 1: continue
                    ax = 0 if A[0] != B[0] else 1; L = (P3[a] - P3[b]).length * density; f = next((f for f in quads[i][1] if a in f.verts and b in f.verts), None)
                    if f is not None: d = old[(f.index, a.index)] - old[(f.index, b.index)]; o = float(np.hypot(*d)); L = o if abs(o - L) <= .25 * L + .6 else L
                    side[ax].setdefault(min(A[ax], B[ax]), []).append((L, area3(i) + 1e-9))
        def lines(d):
            lo, hi = min(d), max(d); at = {lo: 0}
            for k in range(lo, hi + 1): v = sorted(d.get(k, [(1, 1)])); c = np.cumsum([x[1] for x in v]); at[k + 1] = at[k] + max(1, int(np.floor(v[int(np.searchsorted(c, c[-1] / 2))][0] + .5)))
            return at
        X, Y = lines(side[0] or {0: [(1, 1)]}), lines(side[1] or {0: [(1, 1)]}); put = lambda w, v: np.array((X.get(w[v][0], 0), Y.get(w[v][1], 0)), float)
        # turn it the way the largest patch was turned before
        best = max(mem, key=area3); w = where[best]; J = np.zeros((2, 2)); f = quads[best][1][0]; vs = [v for v in f.verts]
        a = np.array([put(w, vs[1]) - put(w, vs[0]), put(w, vs[2]) - put(w, vs[0])]).T; b = np.array([old[(f.index, vs[1].index)] - old[(f.index, vs[0].index)], old[(f.index, vs[2].index)] - old[(f.index, vs[0].index)]]).T
        if abs(np.linalg.det(a)) > 1e-9: J = b @ np.linalg.inv(a)
        T = max((np.array(((c, 0), (0, d))) if not r else np.array(((0, c), (d, 0))) for r in (0, 1) for c in (1, -1) for d in (1, -1)), key=lambda T: (T * J).sum())
        ls, P = [], []
        for i in mem:
            for f in quads[i][1]:
                for v in f.verts: ls.append((f.index, was[(f.index, v.index)])); P.append(T @ put(where[i], v))
                changed += 1
        P = np.array(P); P -= P.min(0); s = P.max(0); charts.append((ls, P, (int(max(s[0], 1)), int(max(s[1], 1)))))
    folds = [e.index for e in bm.edges if not seam(e) and all(f in todo for f in e.link_faces) and bend(e) >= lim]; broken = sum(torn(bm.edges[i], uvl, like) for i in folds) if folds and not bm.edges.ensure_lookup_table() else 0
    bm.free(); sizes = [c[2] for c in charts]; res = core.pack(sizes, pad, size=like) or core.pack(sizes, pad)
    if not res: return None
    W2, H2, pos = res; uv = get_uv(me).reshape(-1, 2).astype(float); start = [p.loop_start for p in me.polygons]
    for (ls, P, _), p in zip(charts, pos):
        for (f, k), q in zip(ls, P): uv[start[f] + k] = ((q[0] + p[0]) / W2, (q[1] + p[1]) / H2)
    keep = get_uv(me); set_uv(me, uv); bm = bmesh.new(); bm.from_mesh(me); bm.edges.ensure_lookup_table(); uvl = bm.loops.layers.uv.active; now = sum(torn(bm.edges[i], uvl, (W2, H2)) for i in folds); bm.free()
    if now >= broken: set_uv(me, keep); return None                                              # as good as it gets already
    return W2, H2, len(charts), changed
