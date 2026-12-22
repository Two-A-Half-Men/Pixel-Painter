# SPDX-License-Identifier: GPL-3.0-or-later
"""Auto Seams: cuts a mesh into a few pieces that lie flat with little stretch, so the pixel grid runs on unbroken as far as possible.

Every face starts as a piece. Pieces are joined along their shared edges, the most useful join first, as long as the result can still be laid flat within the limit.
How much a piece has to stretch follows from its curvature: the scale u of a flat map solves L u = K, with u = 0 along the border."""
import bpy, heapq, itertools, math, numpy as np
from . import core, unwrap

class Mesh:
    """half-edges, angles and curvature of a mesh. A half-edge has the number of the loop it starts at"""
    def __init__(s, ob, only=None, keep=False, front=True, sharp=math.pi):
        me = s.me = ob.data; s.ob = ob; n = len(me.loops); s.nf = len(me.polygons); M = np.array(ob.matrix_world.to_3x3()); co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co); s.lo = co.reshape(-1, 3).astype(float); s.co = s.lo @ M.T
        s.v = np.empty(n, np.int32); me.loops.foreach_get('vertex_index', s.v); s.e = np.empty(n, np.int32); me.loops.foreach_get('edge_index', s.e); s.L = [list(range(p.loop_start, p.loop_start + p.loop_total)) for p in me.polygons]; s.on = [only is None or bool(only[i]) for i in range(s.nf)]
        s.nx = [0] * n; s.f = [0] * n
        for i, l in enumerate(s.L):
            for a, b in zip(l, l[1:] + l[:1]): s.nx[a] = b; s.f[a] = i
        nor = np.array([p.normal for p in me.polygons]).reshape(-1, 3); wn = nor @ np.linalg.inv(M + np.eye(3) * 1e-12); wn /= np.maximum(np.linalg.norm(wn, axis=1), 1e-12)[:, None]; mark = np.empty(len(me.edges), bool); me.edges.foreach_get('use_seam', mark); E = {}
        for l in range(n): E.setdefault(int(s.e[l]), []).append(l)
        s.tw = [-1] * n; s.len = np.linalg.norm(s.co[s.v[s.nx]] - s.co[s.v], axis=1); s.val = [0.] * n; s.E = E; s.fixed = set()
        mir = unwrap.mirror(ob); s.mir = mir; s.mh = [int(mir[2][s.nx[l]]) if mir else -1 for l in range(n)]; X = abs(s.lo[:, mir[0]] - mir[1]) if mir else None; tiny = np.ptp(s.lo, axis=0).max() * 1e-3 if len(s.lo) else 0
        for e, ls in E.items():
            if len(ls) != 2: continue
            a, b = ls; fa, fb = s.f[a], s.f[b]
            if s.v[a] == s.v[b] or fa == fb or not (s.on[fa] and s.on[fb]): continue              # turned around faces can not lie in one piece
            ang = math.acos(max(-1, min(1, float(wn[fa] @ wn[fb]))))
            if keep and mark[e] or ang > sharp: s.fixed.add(e); continue
            s.tw[a], s.tw[b] = b, a; seen = max(0, -(nor[fa][1] + nor[fb][1]) / 2) if front else .5; mid = X is not None and X[s.v[a]] < tiny and X[s.v[b]] < tiny
            s.val[a] = s.val[b] = float(s.len[a]) * (.35 + 1.3 * seen) * (1.4 if ang < .35 else .8 if ang > .9 else 1) * (1.5 if mid else 1) + 1e-9
        # corners that belong together: one number per fan of faces around a vertex
        up = list(range(n))
        def top(i):
            while up[i] != i: up[i] = up[up[i]]; i = up[i]
            return i
        for a in range(n):
            if s.tw[a] >= 0: up[top(s.nx[a])] = top(s.tw[a]); up[top(a)] = top(s.nx[s.tw[a]])
        s.c = [top(i) for i in range(n)]; s.K = {}; s.W = {}; s.A = {}; s.fa = np.zeros(s.nf)
        for i, l in enumerate(s.L):
            if not s.on[i]: continue
            for k in range(1, len(l) - 1):
                t = (l[0], l[k], l[k + 1]); p = s.co[s.v[list(t)]]; ar = float(np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0]))) / 2; s.fa[i] += ar
                for j in range(3):
                    x, y = p[(j + 1) % 3] - p[j], p[(j + 2) % 3] - p[j]; cr = float(np.linalg.norm(np.cross(x, y))); d = float(x @ y); c, a, b = s.c[t[j]], s.c[t[(j + 1) % 3]], s.c[t[(j + 2) % 3]]
                    s.K[c] = s.K.get(c, 2 * math.pi) - math.atan2(cr, d); s.A[c] = s.A.get(c, 0) + ar / 3
                    w = d / cr / 2 if cr > 1e-12 else 0; s.W.setdefault(a, {}); s.W.setdefault(b, {}); s.W[a][b] = s.W[a].get(b, 0) + w; s.W[b][a] = s.W[b].get(a, 0) + w
        for c in s.W:
            for d in s.W[c]: s.W[c][d] = max(s.W[c][d], .02)                                      # thin triangles would upset the sums

class Piece:
    __slots__ = ('faces', 'rim', 'inner', 'area', 'score', 'x')
    def __init__(s, faces, rim, inner, area, score=(1., 1.), x=None): s.faces, s.rim, s.inner, s.area, s.score, s.x = faces, rim, inner, area, score, x

def stretch(m, inner, area, x0=None):
    """(stretch that 90% of the area stays below, the highest stretch) of the flattest map"""
    n = len(inner)
    if not n: return (1., 1.), None
    ids = {c: i for i, c in enumerate(inner)}; K = np.array([m.K[c] for c in inner]); A = np.array([m.A[c] for c in inner])
    if n <= 400:
        G = np.zeros((n, n))
        for i, c in enumerate(inner):
            for d, w in m.W[c].items():
                G[i, i] += w; j = ids.get(d)
                if j is not None: G[i, j] -= w
        try: u = np.linalg.solve(G, K)
        except np.linalg.LinAlgError: return (99., 99.), None
    else:                                                                                         # big pieces: conjugate gradients, starting from what the halves had
        I = []; J = []; w_ = []; D = np.zeros(n)
        for i, c in enumerate(inner):
            for d, w in m.W[c].items():
                D[i] += w; j = ids.get(d)
                if j is not None: I.append(i); J.append(j); w_.append(w)
        I, J, w_ = np.array(I), np.array(J), np.array(w_); mul = lambda x: D * x - np.bincount(I, w_ * x[J], n); u = np.array([x0.get(c, 0.) for c in inner]) if x0 else np.zeros(n); r = K - mul(u); z = r / D; p = z.copy(); rz = r @ z
        for _ in range(400):
            if np.abs(r).max() < 1e-3: break
            q = mul(p); a = rz / max(p @ q, 1e-30); u += a * p; r -= a * q; z = r / D; b = r @ z; p = z + b / max(rz, 1e-30) * p; rz = b
    # the border keeps its size; what counts is the difference to the typical size of the piece
    rest = max(area - A.sum(), 0); mean = float(A @ u) / max(area, 1e-12); d = np.append(np.abs(u - mean), abs(mean)); a = np.append(A, rest); o = np.argsort(d); c = np.cumsum(a[o]); q = float(d[o][min(len(o) - 1, np.searchsorted(c, .9 * c[-1]))])
    return (math.exp(min(q, 5)), math.exp(min(float(d.max()), 5))), dict(zip(inner, u.tolist())) if n > 200 else None

def chains(m, A, B):
    """runs of neighboring edges along which two pieces touch, as half-edges of A in order"""
    tw = m.tw; n = len(A.rim); pb = {h: i for i, h in enumerate(B.rim)}; k = len(B.rim); at = [pb.get(tw[h], -1) if tw[h] >= 0 else -1 for h in A.rim]; go = [at[i] >= 0 and at[(i + 1) % n] == (at[i] - 1) % k for i in range(n)]
    if n and all(go): i = min(range(n), key=lambda i: m.val[A.rim[i]]); return [[(i + 1 + j) % n for j in range(n - 1)]]        # closed all around: leave the least important edge open
    out = []
    for i in range(n):
        if at[i] < 0 or go[i - 1]: continue
        r = [i]
        while go[r[-1]]: r.append((r[-1] + 1) % n)
        out.append(r)
    return out

def join(m, A, B, r):
    """the piece made by sewing A and B together along one run"""
    n, k = len(A.rim), len(B.rim); pb = B.rim.index(m.tw[A.rim[r[0]]]); a = [A.rim[(r[-1] + 1 + j) % n] for j in range(n - len(r))]; b = [B.rim[(pb + 1 + j) % k] for j in range(k - len(r))]; mid = [m.c[A.rim[i]] for i in r[1:]]
    return Piece(A.faces + B.faces, a + b, A.inner + B.inner + mid, A.area + B.area, x=({**(A.x or {}), **(B.x or {})} or None))

def zips(m, P):
    """cuts that end inside a piece and could be closed from that end"""
    n = len(P.rim); tw = m.tw; out = []
    for i in range(n):
        j = (i + 1) % n
        if n > 2 and tw[P.rim[i]] == P.rim[j]:
            k = 1
            while 2 * k + 2 < n and tw[P.rim[(i - k) % n]] == P.rim[(j + k) % n]: k += 1
            out.append((i, k))
    return out
def zipped(m, P, i, k):
    n = len(P.rim); rim = [P.rim[(i + 1 + k + j) % n] for j in range(n - 2 * k)]; new = [m.c[P.rim[(i + 1 - j) % n]] for j in range(k)]; return Piece(P.faces, rim, P.inner + new, P.area, x=P.x)

def grow(m, faces, limit, top=None):
    cap = [top]
    """join the given faces into pieces. top: no piece gets a larger area than this"""
    P = {}; of = {}; num = itertools.count(); heap = []; order = itertools.count(); memo = {}
    for f in faces: i = next(num); P[i] = Piece([f], list(m.L[f]), [], float(m.fa[f])); of[f] = i
    def fine(q, lim=None): lim = lim or limit; return q.score[0] <= lim and q.score[1] <= 1 + (lim - 1) * 2.5 + .3 and (cap[0] is None or q.area <= cap[0])
    def rate(q): q.score, q.x = stretch(m, q.inner, q.area, q.x); return q
    def near(i):
        out = {}
        for h in P[i].rim:
            t = m.tw[h]
            if t >= 0:
                j = of.get(m.f[t])
                if j is not None and j != i: out[j] = 1
        return out
    def offer(i, j, lim=None):
        A, B = P[i], P[j]
        if cap[0] is not None and A.area + B.area > cap[0]: return
        for r in chains(m, A, B):
            w = sum(m.val[A.rim[k]] for k in r); q = rate(join(m, A, B, r))
            if fine(q, lim): heapq.heappush(heap, ((q.score[0] - 1 + .02) / w, next(order), i, j, [A.rim[k] for k in r], q))
    def put(q, *old):
        i = next(num)
        for o in old: P.pop(o)
        P[i] = q
        for f in q.faces: of[f] = i
        return i
    def run_of(A, B, hs):
        """the run of A that holds these half-edges"""
        g = set(hs); return next((r for r in chains(m, A, B) if g & {A.rim[k] for k in r}), None)
    def close(i):
        while True:
            for z in zips(m, P[i]):
                q = rate(zipped(m, P[i], *z))
                if fine(q): i = put(q, i); break
            else: return i
    def work(lim=None):
        while heap:
            _, _, i, j, hs, q = heapq.heappop(heap)
            if i not in P or j not in P: continue
            mh = [m.mh[h] for h in hs]; twin = None
            if min(mh) >= 0 and all(m.f[h] in of and m.tw[h] >= 0 and m.f[m.tw[h]] in of for h in mh):
                a, b = of[m.f[mh[0]]], of[m.f[m.tw[mh[0]]]]
                if set(mh) == set(hs) or set(mh) == {m.tw[h] for h in hs}: pass                   # lies on the middle
                elif {a, b} == {i, j}: continue                                                    # would leave a cut on one side only
                elif a != b: twin = (a, b, mh)
            if twin and {a, b} & {i, j}:                                                           # one of them lies on the middle: take both sides at once
                k = (i, j)[(i in (a, b)) ^ 1]; o = b if a == k else a; r = run_of(q, P[o], mh) or run_of(q, P[o], [m.tw[h] for h in mh])
                if r is None: continue
                q2 = rate(join(m, q, P[o], r))
                if not fine(q2, lim): continue
                new = [put(q2, i, j, o)]
            else:
                new = [put(q, i, j)]
                if twin and a in P and b in P:
                    r = run_of(P[a], P[b], mh)
                    if r: new.append(put(rate(join(m, P[a], P[b], r)), a, b))
            new = [close(k) for k in new]
            for k in new:
                if k in P:
                    for o in near(k): offer(k, o, lim)
    tot = sum(p.area for p in P.values()); steps = [top]
    if len(faces) > 1200:                                                                          # dense mesh: grow all pieces at the same pace, a few times larger every round
        a = tot * 24 / len(faces)
        while a < min(top or tot, tot) / 3: steps.insert(-1, a); a *= 4
    for cap[0] in steps:
        for i in list(P):
            for j in near(i):
                if i < j: offer(i, j)
        work()
    wide = 1 + (limit - 1) * 1.6                             # specks may stretch a bit more
    for i in [i for i, p in P.items() if p.area < .004 * tot]:
        if i in P:
            for j in near(i): offer(i, j, wide)
    work(wide); return list(P.values())

def cuts(m, pieces):
    """edges between the pieces, and cuts inside them"""
    out = set(m.fixed)
    for p in pieces:
        for h in p.rim:
            if len(m.E[int(m.e[h])]) > 1: out.add(int(m.e[h]))
    return out

def overlaps(m, pieces):
    """share of every piece that lies on top of itself after a real unwrap with these cuts"""
    uv = unwrap.get_uv(m.me).reshape(-1, 2).astype(float); out = []
    for p in pieces:
        if len(p.faces) < 3: out.append(0.); continue
        T = [(l[0], l[k], l[k + 1]) for f in p.faces for l in (m.L[f],) for k in range(1, len(l) - 1)]; q = uv[np.array(T)]; lo = q.reshape(-1, 2).min(0); s = 160 / max(float((q.reshape(-1, 2).max(0) - lo).max()), 1e-9); q = (q - lo) * s; d1, d2 = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]; ar = (d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / 2; hit = np.zeros((162, 162), bool)
        for t, a in zip(q, ar):
            if abs(a) < .2: continue
            x0, y0 = np.floor(t.min(0)).astype(int); x1, y1 = np.ceil(t.max(0)).astype(int) + 1; gx, gy = np.meshgrid(np.arange(x0, x1) + .5, np.arange(y0, y1) + .5); ins = np.ones(gx.shape, bool); g = 1 if a > 0 else -1
            for i in range(3): u, v = t[i], t[(i + 1) % 3]; ins &= ((v[0] - u[0]) * (gy - u[1]) - (v[1] - u[1]) * (gx - u[0])) * g > 0
            hit[y0:y1, x0:x1] |= ins
        out.append(1 - float(hit.sum()) / max(float(np.abs(ar).sum()), 1e-9))
    return out

def auto(ob, limit=1.6, only=None, keep=False, front=True, sharp=math.pi):
    """mark good seams. Returns (pieces, seams). Needs Object Mode with this object active"""
    me = ob.data; m = Mesh(ob, only, keep, front, sharp); todo = [i for i in range(m.nf) if m.on[i]]; old = unwrap.get_uv(me) if me.uv_layers.active else None
    was = np.empty(len(me.edges), bool); me.edges.foreach_get('use_seam', was); touch = np.zeros(len(me.edges), bool); el = np.zeros(len(me.edges)); el[m.e] = m.len
    for f in todo:
        for l in m.L[f]: touch[m.e[l]] = True
    def show(pieces):
        a = was.copy() if keep else np.where(touch, False, was); a[list(cuts(m, pieces))] = True; me.edges.foreach_set('use_seam', a); me.update(); return a
    def solve(limit):
        pieces = grow(m, todo, limit)
        for step in range(8):
            show(pieces); unwrap.blender_unwrap(ob); bad = {id(p) for p, k in zip(pieces, overlaps(m, pieces)) if k > .04 + .02 * (len(p.faces) < 12)}
            if not bad: break
            new = []                                                                              # lies on top of itself: be stricter, and in the end make it from smaller parts
            for p in pieces: new += [p] if id(p) not in bad else grow(m, p.faces, 1 + (limit - 1) * .6 ** (step + 1)) if step < 2 else grow(m, p.faces, limit, p.area * .62)
            pieces = new
        return pieces, float(el[show(pieces)].sum())
    try: pieces = min([solve(k) for k in ((limit, 1.15) if limit > 1.2 else (limit,))], key=lambda r: r[1])[0]
    except BaseException: me.edges.foreach_set('use_seam', was); me.update(); raise
    finally:
        if old is not None: unwrap.set_uv(me, old)
        elif me.uv_layers.active: me.uv_layers.remove(me.uv_layers.active)
    return pieces, int(show(pieces).sum())
