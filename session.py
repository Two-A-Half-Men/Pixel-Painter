# SPDX-License-Identifier: GPL-3.0-or-later
"""A painting session: the canvas, its layers, the model lookup and strokes. The modal operator only feeds it hits."""
import bpy, base64, io, math, re, time, uuid, numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from . import core

S = None                      # the session of the active object, or None
HISTORY = 100
POOL = {}                     # every session of this file, by image name; they stay alive when you switch objects
LOG, REDO = [], []            # one history for all objects: {n: number, names: images it touched, pushed: is it a Blender undo step too}
GROUP = None                  # images touched by the stroke being finished
QUIET = [False]               # true while layer properties are set by code, so they do not trigger a redraw each
CLIP = [None]                 # copied pixels, shared by all textures
COUNT = [0]

def number():
    """number of the next history entry; always above what is written in the file, also when the add-on is switched on later"""
    COUNT[0] = max([COUNT[0]] + [k.pixelation_station.step for k in bpy.data.scenes]); return COUNT[0] + 1
def note(s):
    """add the entry just put on this session's undo stack to the shared history"""
    if GROUP is None: commit([s.img_name])
    elif s.img_name not in GROUP: GROUP.append(s.img_name)
def commit(names):
    COUNT[0] = number(); LOG.append(dict(n=COUNT[0], names=list(names), pushed=False)); del LOG[:-300]; REDO.clear()
    for q in POOL.values(): q.redo_stack.clear()
def end_all(sessions):
    """finish one stroke that may run over several textures: it becomes one undo step"""
    global GROUP
    GROUP = []
    try:
        for s in sessions:
            if s.st is not None: s.end()
    finally:
        g = GROUP; GROUP = None
        if g: commit(g)
    return bool(g)

def signature(ob):
    """changes whenever shape, UVs, modifiers or materials change"""
    me = ob.data; u = 0.
    if (len(ob.modifiers) or me.shape_keys) and ob.mode == 'OBJECT': me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    v = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', v)
    if me.uv_layers.active: a = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.uv.foreach_get('vector', a); u = float((np.nan_to_num(a) * (np.arange(len(a)) % 97 + 1)).sum())
    return len(me.vertices), len(me.loops), float((np.nan_to_num(v) * (np.arange(len(v)) % 89 + 1)).sum()), u, len(ob.modifiers), tuple((m.material.name, k.image.name if (k := canvas_node(m.material)) and k.image else '') if m.material else '' for m in ob.material_slots)

def read(img):
    a = np.empty(len(img.pixels), np.float32); img.pixels.foreach_get(a); return np.rint(np.clip(a, 0, 1) * 255).astype(np.uint8).reshape(img.size[1], img.size[0], 4)

def write(img, data):
    img.pixels.foreach_set((data.astype(np.float32) / 255).ravel()); show(img)

def show(img):
    """make every viewport pick up new pixels at once: a plain redraw reuses the picture that is already on screen"""
    img.update(); img.update_tag()
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type in {'VIEW_3D', 'IMAGE_EDITOR', 'NODE_EDITOR'}:
                for r in a.regions:
                    if r.type == 'WINDOW': r.tag_redraw()

def pack(z):
    """arrays as plain text for an image property. Raw bytes are not safe there: some Blender versions cut them off at the first zero"""
    f = io.BytesIO(); np.savez_compressed(f, **z); return base64.b64encode(f.getvalue()).decode('ascii')
def unpack(b):
    b = b.encode('ascii') if isinstance(b, str) else bytes(b); return np.load(io.BytesIO(b if b[:2] == b'PK' else base64.b64decode(b)), allow_pickle=False)      # version 0.5.1 wrote raw bytes
def used(a):
    """is anything painted in this map of a layer?"""
    return bool((a if a.ndim == 2 else a[..., 3:]).any())

def checksum(a): return str(int(a.astype(np.uint64).sum())) + ':' + str(int((a.astype(np.uint64).ravel()[::7] * np.arange(1, a.size // 7 + 2, dtype=np.uint64)[:len(a.ravel()[::7])]).sum() % (1 << 61)))

def canvas_node(mat):
    """image node that feeds Base Color, else the active or first image node"""
    if not mat or not mat.node_tree: return None
    nt = mat.node_tree
    for n in nt.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            todo = [l.from_node for l in n.inputs['Base Color'].links]; seen = set()
            while todo:
                k = todo.pop()
                if k.name in seen: continue
                seen.add(k.name)
                if k.type == 'TEX_IMAGE' and k.image: return k
                todo += [l.from_node for i in k.inputs for l in i.links]
    a = nt.nodes.active
    if a and a.type == 'TEX_IMAGE' and a.image: return a
    return next((n for n in nt.nodes if n.type == 'TEX_IMAGE' and n.image), None)

MARK = 'pixelation_station_alpha'
def see_through(canvas, on, natural):
    """let empty pixels show as see-through instead of black. The material goes back to how it was once nothing is empty.
    natural: the texture came with transparency of its own, which the material may leave out on purpose"""
    done = set()
    for ob in bpy.data.objects:
        for m in (k.material for k in ob.material_slots) if ob.type == 'MESH' else ():
            if m is None or m.name in done or m.library: continue
            done.add(m.name); n = canvas_node(m)
            if n is None or n.image != canvas: continue
            a = next((k.inputs['Alpha'] for k in m.node_tree.nodes if k.type == 'BSDF_PRINCIPLED'), None); mine = m.get(MARK)
            if a is None: continue
            if on and not mine and not natural and not a.links and a.default_value >= 1: m.node_tree.links.new(n.outputs['Alpha'], a); m[MARK] = True
            elif mine and not on:
                for l in list(a.links):
                    if l.from_node == n: m.node_tree.links.remove(l)
                del m[MARK]
def footprint(h, size):
    """pixels under the cursor: x, y, width, height. size: brush size, or (width, height) of a stamp"""
    if isinstance(size, tuple): return h.x - size[0] // 2, h.y - size[1] // 2, *size
    o = (size - 1) // 2; return h.x - o, h.y - o, size, size
def settle():
    """textures may have been renamed: file every session under the name its texture has now"""
    new = {n: i.name for n, s in POOL.items() if (i := s.img) is not None and i.name != n}
    if not new: return
    old = dict(POOL); POOL.clear()
    for n, s in old.items():
        if n not in new and n in new.values(): continue                                        # its texture is gone and another one took the name
        s.img_name = new.get(n, n); POOL[s.img_name] = s
    for g in LOG + REDO: g['names'] = [new.get(k, k) for k in g['names']]
def pack_image(im, a):
    """store the pixels in the .blend. A picture that came from a file without transparency (or without color) would lose it again, so that one is written by us"""
    if im.depth < 32 and ((a[..., 3] < 255).any() or im.depth < 24 and (a[..., :1] != a[..., 1:3]).any()):
        b = core.png(a, im.colorspace_settings.name == 'sRGB', True); im.pack(data=b, data_len=len(b)); im.buffers_free()              # not reload(): that would fetch the old file from disk again
        if not np.array_equal(read(im), a): write(im, a)
    else: im.pack()
def ident(i): return getattr(i, 'session_uid', None) or i.as_pointer()
def link_maps(img, names):
    """real links to the other textures: they survive renaming, and come along when the model is appended to another file"""
    r = img.pixelation_station.refs; L = [(n, i) for n in names if (i := bpy.data.images.get(n))]
    if [(k.name, k.img) for k in r] == L: return
    r.clear()
    for n, i in L: k = r.add(); k.name = n; k.img = i
class Hit:
    __slots__ = ('x', 'y', 'isl', 'tri', 'co', 'ob', 's')
    def __init__(s, x, y, isl=-1, tri=-1, co=None): s.x, s.y, s.isl, s.tri, s.co = x, y, isl, tri, co; s.ob = s.s = None

class Session:
    def __init__(s, img, ob):
        s.geos = {}; s.maps = {}; s.mapflush = {}; s.mapdirty = set(); s.mbase = {}; s.mdata = {}; s.seg = None; s.src = None; s.owners = {}; s.nb = {}; s.dx = set(); s.ids = {}; s.root = {}; s.neutral = {}; s.anew = []; s.holes = None; s.natural = None; s.stale = False; s.img_name = img.name; s.uid = ident(img); s.W, s.H = img.size; s.ob_name = ob.name if ob else ''; s.undo_stack = []; s.redo_stack = []; s.sel = None; s.last_flush = 0.; s.cost = 0.; s.dirty = None; s.st = None; s.grid = None; s.unsaved = False; s.changed = False
        s.bvh = None; s.owner = None; s.grid_share = None; s.bleed = None; s.load_layers(img); s.out = read(img); s.buf = s.out.astype(np.float32) / 255
        s.load_maps()
        if ob: s.use(ob)
        if s.anew:                                                                              # relief that was moved to new UVs: work it out again with the new edges
            if any(s.relief(n) for n in s.anew): s.segment()
            for n in s.anew: s.compose(n); s.mapflush[n] = s.maps[n]
            s.anew = []; s.touch_all()
            s.flush(True)
        f = s.flat((0, 0, s.W, s.H)); m = (f != s.out).any(-1)                             # out always mirrors the image; padding texels may differ from the layers
        if s.bleed is not None: m.ravel()[s.bleed[0]] = False
        if m.any(): s.touch_all(); s.flush(True)
        s.remember()
    @property
    def img(s):
        i = bpy.data.images.get(s.img_name)
        return i if i is not None and ident(i) == s.uid else next((k for k in bpy.data.images if ident(k) == s.uid), None)
    @property
    def ob(s): return bpy.data.objects.get(s.ob_name)
    # ------------------------------------------------ layers
    def load_layers(s, img):
        p = img.pixelation_station; cur = read(img); s.data = {}; ok = len(p.layers) > 0
        for it in p.layers:
            im = it.ref or bpy.data.images.get(it.store); twin = next((q for q in POOL.values() if it.uid in q.data and q.img_name != img.name and (q.W, q.H) == (s.W, s.H)), None)
            if im and it.ref != im: it.ref = im
            if im and it.store != im.name: it.store = im.name
            if len(p.layers) == 1 and not it.store: s.data[it.uid] = cur.copy()
            elif im and tuple(im.size) == (s.W, s.H): s.data[it.uid] = read(im)
            elif twin: s.data[it.uid] = twin.data[it.uid].copy()                                  # a duplicate of a texture that is open right now
            else: ok = False
        if not ok:
            for it in p.layers: s.drop_store(it)
            p.layers.clear(); s.data = {}; it = s.new_item(p, 'Base'); s.data[it.uid] = cur.copy(); p.active = 0
        elif p.check and p.check != checksum(cur) and len(p.layers) > 1:          # edited elsewhere since: keep both
            it = s.new_item(p, 'Edited outside'); s.data[it.uid] = cur.copy(); p.active = len(p.layers) - 1
    # Roughness, metallic and emission are layered like the color: mbase holds each texture as it was before painting. It belongs to the layers in root
    # (the bottom layer, and copies of it): when those are hidden or deleted, neutral is what is left.
    # mdata[layer][texture] = 6 channels: value (3) and how much of it covers what lies below (3).
    # Normal maps are different: a layer keeps a height per texel (2 dimensions, whole numbers, UNIT = one texel high), and the slopes between
    # neighbours are worked out from the sum of all visible layers and added to the original normal map.
    def map_entry(s, uid, name, relief=False):
        d = s.mdata.setdefault(uid, {})
        if name not in d or (d[name].ndim == 2) != relief: H, W = s.mbase[name].shape[:2]; d[name] = np.zeros((H, W), np.int16) if relief else np.zeros((H, W, 6), np.uint8)
        return d[name]
    def names(s):
        """follow the other textures when somebody renamed them"""
        new = {}
        for n in s.mbase:
            i = bpy.data.images.get(n); u = s.ids.get(n)
            if i is not None and (u is None or ident(i) == u): s.ids[n] = ident(i); continue
            j = next((k for k in bpy.data.images if u is not None and ident(k) == u), None)
            if j is not None: new[n] = j.name
            elif i is not None: s.ids[n] = ident(i)
        if new: s.rename(new)
    def rename(s, new):
        f = lambda n: new.get(n, n); d = lambda q: {f(n): v for n, v in q.items()}; lay = lambda q: {u: d(v) for u, v in q.items()}
        s.mbase, s.maps, s.root, s.neutral, s.nb, s.mapflush, s.ids, s.mdata = d(s.mbase), d(s.maps), d(s.root), d(s.neutral), d(s.nb), d(s.mapflush), d(s.ids), lay(s.mdata); s.dx = {f(n) for n in s.dx}; s.mapdirty = {f(n) for n in s.mapdirty}; s.anew = [f(n) for n in s.anew]
        for st in (s.undo_stack, s.redo_stack):
            for i, e in enumerate(st):
                if e[0] == '#lay': st[i] = (e[0], *[(*k[:3], lay(k[3]), *[d(v) for v in k[4:]]) for k in e[1:3]], *e[3:])
                elif e[0] != '#geo' and len(e) > 5 and e[4]: st[i] = (*e[:4], [(f(q[0]), *q[1:]) for q in e[4]], *e[5:])
        if s.st:
            for k in s.st['maps']: k['name'] = f(k['name'])
    def absorb(s, name=None):
        """take over changes that other tools made to these textures since we last wrote them"""
        s.names()
        for n in ([name] if name else list(s.mbase)):
            i = bpy.data.images.get(n)
            if i is None: continue
            a = read(i)
            if n not in s.ids and bpy.data.images.get(n): s.ids[n] = ident(bpy.data.images[n])
            if n not in s.root: s.root[n] = (s.img.pixelation_station.layers[0].uid,)
            if n not in s.mbase or s.mbase[n].shape != a.shape:
                s.mbase[n] = a.copy(); s.maps[n] = a
                for d in s.mdata.values(): d.pop(n, None)
            elif not np.array_equal(a, s.maps[n]):
                k = (a != s.maps[n]).any(-1)
                if s.relief(n) and k.mean() < .5:                                               # keep the painted relief and change what lies below it
                    s.mbase[n][k] = core.tilt(a, -s.slopes(n), n in s.dx)[k]; s.maps[n] = a; s.compose(n); continue
                s.mbase[n][k] = a[k]; s.maps[n] = a
                for d in s.mdata.values():
                    if n in d: d[n][k] = 0
    def map_rect(s, n, q):
        """canvas rectangle to rectangle of a texture that may have another size"""
        H, W = s.mbase[n].shape[:2]; return q[0] * W // s.W, q[1] * H // s.H, -(-q[2] * W // s.W), -(-q[3] * H // s.H)
    FLAT = (128, 128, 255)
    def bumpy(s, n): return s.neutral.get(n) == s.FLAT or s.relief(n)
    def ground(s, n, k):
        """the original texture as far as the layers that own it are visible"""
        L = [i.opacity for i in s.img.pixelation_station.layers if i.uid in s.root[n] and i.visible and i.opacity > 0]
        return s.mbase[n][k] if L and max(L) >= 1 else s.fade(n, 1 - float(np.prod([1 - o for o in L])) if L else 0.)[k]
    def fade(s, n, o):
        b = s.mbase[n].copy(); b[..., :3] = np.rint(b[..., :3] * np.float32(o) + np.array(s.neutral.get(n, s.FLAT if s.relief(n) else (0, 0, 0)), np.float32) * np.float32(1 - o)); return b
    def whole(s, n, u):
        """everything a layer that owns the original texture shows, as layer data of its own"""
        b = s.mbase[n]; d = s.mdata.get(u, {}).get(n); v = b[..., :3].astype(np.float32)
        if d is not None: a = d[..., 3:] / np.float32(255); v = v * (1 - a) + d[..., :3] * a
        return np.concatenate([np.rint(v).astype(np.uint8), np.full((*b.shape[:2], 3), 255, np.uint8)], -1)
    def relief(s, n): return any(n in d and d[n].ndim == 2 for d in s.mdata.values())
    def segment(s):
        """which piece every texel belongs to (seg) and where padding gets its slope from (src). Slopes never run across the edge of a piece.
        Made from every object on this texture, so it does not matter which ones were looked at before"""
        s.seg = np.full((s.H, s.W), -1, np.int32); done = set(); left = 30000; k = 0
        for ob in sorted((o for o in bpy.data.objects if o.type == 'MESH' and o.users_scene and any((n := canvas_node(m.material)) and n.image and n.image.name == s.img_name for m in o.material_slots)), key=lambda o: o.name):
            if ob.data.name in done: continue
            done.add(ob.data.name); sig = signature(ob); c = s.owners.get(ob.name)
            if c is None or c[0] != sig:
                g = s.geos.get(ob.name)
                if g and g[0] == sig: own = g[1]['owner']
                else:
                    left -= len(ob.data.polygons)
                    if left < 0: continue
                    q = Session.__new__(Session); q.W, q.H, q.img_name, q.uid, q.owner = s.W, s.H, s.img_name, s.uid, None; q.build(ob); own = q.owner
                c = s.owners[ob.name] = (sig, own)
            if c[1] is not None: m = c[1] >= 0; s.seg[m] = c[1][m] + k; k += int(c[1].max()) + 1
        s.src = np.arange(s.H * s.W, dtype=np.int32); own = s.seg >= 0
        if own.any(): t, f = core.bleed_map(own, 2); s.src[t] = f
        s.nb = {}
    def around(s, n):
        """for every texel of a map: the texels left, right, below and above that its slope comes from"""
        H, W = s.mbase[n].shape[:2]
        if n not in s.nb:
            y, x = np.mgrid[0:H, 0:W]; cy, cx = y * s.H // H, x * s.W // W; q = s.src[cy * s.W + cx]; y = np.clip(y + np.rint((q // s.W - cy) * H / s.H).astype(int), 0, H - 1); x = np.clip(x + np.rint((q % s.W - cx) * W / s.W).astype(int), 0, W - 1); at = lambda b, a: s.seg[b * s.H // H, a * s.W // W]; own = at(y, x); out = []
            for dx, dy in ((-max(1, round(W / s.W)), 0), (max(1, round(W / s.W)), 0), (0, -max(1, round(H / s.H))), (0, max(1, round(H / s.H)))):
                a, b = x + dx, y + dy; ok = (a >= 0) & (a < W) & (b >= 0) & (b < H); a, b = np.where(ok, a, x), np.where(ok, b, y); ok = at(b, a) == own; out.append((np.where(ok, b, y) * W + np.where(ok, a, x)).astype(np.int32))
            s.nb[n] = out
        return s.nb[n]
    def slopes(s, n, k=np.s_[:, :]):
        """how steep the painted relief is to the right and upwards"""
        h = np.zeros(s.mbase[n].shape[:2], np.float32)
        for i in s.img.pixelation_station.layers:
            d = s.mdata.get(i.uid, {}).get(n)
            if d is not None and d.ndim == 2 and i.visible and i.opacity > 0: h += d * np.float32(i.opacity / core.UNIT)
        h = h.ravel(); l, r, b, t = (a[k] for a in s.around(n)); return np.stack([h[r] - h[l], h[t] - h[b]], -1) / 2
    def compose(s, n, q=None):
        """put a texture together from its layers inside a rectangle (in its own pixels)"""
        H, W = s.mbase[n].shape[:2]; q = q or (0, 0, W, H)
        if s.bumpy(n):
            if s.relief(n) and s.seg is None: s.segment()
            a, b = 3 * max(1, round(W / s.W)), 3 * max(1, round(H / s.H)); k = np.s_[max(q[1] - b, 0):q[3] + b, max(q[0] - a, 0):q[2] + a]; new = core.tilt(s.ground(n, k), s.slopes(n, k), n in s.dx) if s.relief(n) else s.ground(n, k)      # neighbours and padding change too
            if not np.array_equal(new, s.maps[n][k]): s.maps[n][k] = new; s.mapflush[n] = s.maps[n]
            return
        x0, y0, x1, y1 = q; k = np.s_[y0:y1, x0:x1]; o = s.mbase[n][k].astype(np.float32); any_ = np.zeros(o.shape[:2], bool); own = s.root[n]; base = o[..., :3].copy(); o[..., :3] = s.neutral.get(n, (0, 0, 0))
        for i in s.img.pixelation_station.layers:
            d = s.mdata.get(i.uid, {}).get(n)
            if not i.visible or i.opacity <= 0: continue
            if i.uid in own:
                t = base
                if d is not None: a = d[k][..., 3:] / np.float32(255); t = t * (1 - a) + d[k][..., :3] * a; any_ |= (d[k][..., 3:] > 0).any(-1)
                o[..., :3] = t if i.opacity >= 1 else o[..., :3] * (1 - i.opacity) + t * i.opacity
                continue
            if d is None: continue
            v = d[k].astype(np.float32); a = v[..., 3:] / 255 * i.opacity; o[..., :3] = o[..., :3] * (1 - a) + v[..., :3] * a; any_ |= (d[k][..., 3:] > 0).any(-1)
        o[any_, 3] = 255; new = np.rint(o).astype(np.uint8)
        if not np.array_equal(new, s.maps[n][k]): s.maps[n][k] = new; s.mapflush[n] = s.maps[n]
    def merge_maps(s, a, va, oa, b, ob):
        """layer b (opacity ob) down into a (visible va, opacity oa); the result looks the same at full opacity"""
        A, B, out = s.mdata.get(a, {}), s.mdata.get(b, {}), {}
        for n in {*A, *B} | {n for n, r in s.root.items() if a in r or b in r}:
            H, W = s.mbase[n].shape[:2]; r = s.root[n]; rest = tuple(u for u in r if u not in (a, b)); ka = oa if va else 0.
            if s.bumpy(n):
                o = 1 - (1 - (ka if a in r else 0.)) * (1 - (ob if b in r else 0.)); s.root[n] = (*rest, a) if o > 0 else rest
                if 0 < o < 1: s.mbase[n] = s.fade(n, o)
                if n not in A and n not in B: continue
                z = np.zeros((H, W), np.int16); out[n] = np.rint(np.clip(A.get(n, z) * (oa if va else 0.) + B.get(n, z) * float(ob), -32000, 32000)).astype(np.int16); continue
            z = np.zeros((H, W, 6), np.uint8); keep = a in r and ka >= 1; p, q = (s.whole(n, a) if a in r and not keep else A.get(n, z)).astype(np.float32), (s.whole(n, b) if b in r else B.get(n, z)).astype(np.float32); s.root[n] = (*rest, a) if keep else rest; ca, cb = p[..., 3:] / 255 * (oa if va else 0), q[..., 3:] / 255 * ob; c = cb + ca * (1 - cb)
            out[n] = np.rint(np.concatenate([(q[..., :3] * cb + p[..., :3] * ca * (1 - cb)) / np.maximum(c, 1e-6), c * 255], -1)).clip(0, 255).astype(np.uint8)
        s.mdata[a] = out; s.mdata.pop(b, None)
    def pack_maps(s):
        """the layered textures as bytes, stored with the image"""
        z = {}; L = [i.uid for i in s.img.pixelation_station.layers]
        for n, a in s.mbase.items(): z['b|' + n] = a; z['c|' + n] = s.maps[n]                     # c: the finished picture, to recognize a copy
        for k, u in enumerate(L):
            for n, a in s.mdata.get(u, {}).items():
                if used(a): z['l|%d|%s' % (k, n)] = a
        if s.seg is not None: z['s|seg'] = s.seg; z['s|src'] = s.src - np.arange(len(s.src), dtype=np.int32)
        for n in s.dx: z['d|' + n] = np.zeros(1)
        for n in s.mbase:
            z['r|' + n] = np.array([L.index(u) for u in s.root[n] if u in L], np.int32)
            if n in s.neutral: z['u|' + n] = np.array(s.neutral[n], np.uint8)
        return pack(z)
    def resolve(s, z):
        """stored under old names? Find the textures that these are now: by link, else the one of this material that looks the same"""
        from . import maps
        img = s.img; link = {r.name: r.img.name for r in img.pixelation_station.refs if r.img}; lay = maps.layout(img, canvas_node); B = [k[2:] for k in z if k[:2] == 'b|']; to = {}
        for n in B:
            m = link.get(n, n)
            if m in bpy.data.images and (m in lay or not lay): to[n] = m
        for n in B:
            if n in to: continue
            H, W = z['b|' + n].shape[:2]
            for m in lay:
                i = bpy.data.images[m]
                if m in to.values() or m in B and m in link.values() or tuple(i.size) != (W, H): continue
                if np.array_equal(read(i), z.get('c|' + n, z['b|' + n])) or re.sub(r'\.\d{3}$', '', m) == re.sub(r'\.\d{3}$', '', n): to[n] = m; break
            else:
                m = link.get(n, n)
                if m in bpy.data.images and m not in to.values(): to[n] = m
        def key(k):
            t, _, n = k.partition('|')
            if t in 'bdnruc': return t + '|' + to.get(n, n)
            if t == 'l': i, _, n = n.partition('|'); return 'l|%s|%s' % (i, to.get(n, n))
            return k
        return {key(k): v for k, v in z.items()}
    def load_maps(s):
        """read them back. Layers are found by their place in the list"""
        s.mbase, s.mdata, s.maps, s.dx, s.anew, s.root, s.neutral = {}, {}, {}, set(), [], {}, {}; b = s.img.get('pixelation_station_maps'); L = [i.uid for i in s.img.pixelation_station.layers]
        twin = next((q for q in POOL.values() if q.img_name != s.img_name and q.mbase and set(q.data) == set(L)), None)
        if twin: b = twin.pack_maps()                                                           # a duplicate of a texture that is open right now
        if not b: return
        try:
            z = unpack(b); L = [i.uid for i in s.img.pixelation_station.layers]
            z = s.resolve({k: z[k] for k in z.files})
            for k in z:
                if k[:2] == 'b|' and bpy.data.images.get(k[2:]): s.mbase[k[2:]] = z[k]
            for k in z:
                if k[0] == 'l':
                    _, i, n = k.split('|', 2)
                    if n in s.mbase and int(i) < len(L) and z[k].shape in ((*s.mbase[n].shape[:2], 6), s.mbase[n].shape[:2]): s.mdata.setdefault(L[int(i)], {})[n] = z[k]
                elif k[0] == 'd' and k[2:] in s.mbase: s.dx.add(k[2:])
                elif k[0] == 'n' and k[2:] in s.mbase: s.anew.append(k[2:])
                elif k[0] == 'r' and k[2:] in s.mbase: s.root[k[2:]] = tuple(L[i] for i in z[k] if i < len(L))
                elif k[0] == 'u' and k[2:] in s.mbase: s.neutral[k[2:]] = tuple(int(v) for v in z[k])
            for n in s.mbase:
                if n not in s.root: s.root[n] = (L[0],); s.anew += [n] if n not in s.anew else []                 # written before 0.7.2: the original belonged to no layer
            if 's|seg' in z and z['s|seg'].shape == (s.H, s.W): s.seg = z['s|seg']; s.src = z['s|src'] + np.arange(s.H * s.W, dtype=np.int32)
            if twin: s.anew = list(s.mbase)                                                     # Blender copies the last saved pixels, not the current ones
        except Exception as x: print('Pixelation Station: could not read the layered maps:', x); s.mbase, s.mdata, s.anew = {}, {}, []; return
        for n in s.mbase:
            s.maps[n] = s.mbase[n].copy()
            if n not in s.anew: s.compose(n)
        s.mapflush = {}
        for n in s.mbase:
            if n not in s.anew: s.absorb(n)
        s.ids = {n: ident(bpy.data.images[n]) for n in s.mbase}
        link_maps(s.img, s.mbase)
    @staticmethod
    def new_item(p, name): it = p.layers.add(); it.uid = uuid.uuid4().hex[:10]; it.name = name; return it
    @staticmethod
    def drop_store(it):
        im = it.ref or (bpy.data.images.get(it.store) if it.store else None)
        if im and im.name.startswith('.pp_') and not Session.shared(im, it): bpy.data.images.remove(im)
    @staticmethod
    def shared(im, it):
        """a duplicated texture still uses the same stored layer"""
        return sum(k.ref == im or k.store == im.name for i in bpy.data.images for k in i.pixelation_station.layers) > 1
    KEEP = ('uid', 'name', 'store', 'visible', 'locked', 'opacity', 'mode')
    def remember(s):
        L = s.img.pixelation_station.layers
        if len(L) and all(i.uid in s.data for i in L): s.meta = [{k: getattr(i, k) for k in s.KEEP} for i in L]; s.meta_active = s.img.pixelation_station.active
    def restore(s, force=False):
        """put the layer list back if something outside the session removed or changed its entries"""
        p = s.img.pixelation_station
        if not force and len(p.layers) and {i.uid for i in p.layers} == {m['uid'] for m in s.meta}: return
        was = QUIET[0]; QUIET[0] = True
        try:
            p.layers.clear()
            for m in s.meta:
                it = p.layers.add()
                for k, v in m.items(): setattr(it, k, v)
                it.ref = bpy.data.images.get(it.store) if it.store else None
            p.active = min(s.meta_active, len(p.layers) - 1)
        finally: QUIET[0] = was
    def state(s): s.remember(); return [dict(m) for m in s.meta], s.meta_active, dict(s.data), {u: dict(d) for u, d in s.mdata.items()}, dict(s.root), dict(s.mbase)      # arrays are shared on purpose: undoing the strokes first brings them back
    def log_layers(s, before):
        """make a change to the layer list one undo step"""
        s.undo_stack.append(('#lay', before, s.state(), None, number())); del s.undo_stack[:-HISTORY]; s.redo_stack.clear(); note(s)
    def stack(s): return [(s.data[i.uid], i.visible, i.opacity, i.mode) for i in s.img.pixelation_station.layers if i.uid in s.data]
    def item(s): p = s.img.pixelation_station; return p.layers[min(max(p.active, 0), len(p.layers) - 1)]
    @property
    def cur(s): return s.data[s.item().uid]
    def flat(s, r):
        L = s.stack(); return core.composite(L, r) if L else np.zeros((r[3] - r[1], r[2] - r[0], 4), np.uint8)
    # ------------------------------------------------ model lookup
    GEO = ('bvh', 'owner', 'bleed', 'grid', 'grid_share', 'V', 'T', 'UV', 'N', 'ok', 'isl')
    def use(s, ob, check=True):
        """look up pixels on this object; several objects can share one texture"""
        g = s.geos.get(ob.name)
        if g and check and g[0] != signature(ob): s.geos.clear(); g = None                       # UVs or shape changed: padding of its neighbours is out of date too
        if g is None:
            for k in s.GEO: setattr(s, k, None)
            s.build(ob)
            if s.owner is not None:
                m = s.owner >= 0
            s.geos[ob.name] = g = (signature(ob), {k: getattr(s, k) for k in s.GEO}); s.ob_name = ob.name
            if s.seg is not None and s.st is None:
                s.segment()
                for n in s.mbase:
                    if s.relief(n) and n not in s.anew: s.compose(n)
                s.flush_maps()
            if s.owner is not None and (s.flat((0, 0, s.W, s.H)) != s.out)[m].any(): k = s.unsaved; s.touch_all(); s.flush(True); s.unsaved = k      # pixels that were padding before the UVs changed
        elif s.ob_name != ob.name or s.bvh is not g[1]['bvh']:
            o = s.geos.get(s.ob_name)
            if o and o[1]['bvh'] is s.bvh: o[1]['grid'] = s.grid                                   # keep the drawn grid for when we come back
            for k, v in g[1].items(): setattr(s, k, v)
        s.ob_name = ob.name
    def pads(s):
        """padding of every object on this texture"""
        out = []
        for n, (sig, g) in sorted(s.geos.items()):
            ob = bpy.data.objects.get(n)
            if ob is None or ob.type != 'MESH' or signature(ob) != sig: del s.geos[n]
            elif g['bleed'] is not None: out.append(g['bleed'])                                # always the same order, so undo gives back exactly the same picture
        if len(out) > 1:                                                                        # one model's padding never covers another model's pixels
            own = np.zeros(s.W * s.H, bool)
            for _, g in s.geos.values():
                if g['owner'] is not None: own |= g['owner'].ravel() >= 0
            out = [(b[0][k], b[1][k]) for b in out for k in (~own[b[0]],)]
        return out
    def build(s, ob):
        dg = bpy.context.evaluated_depsgraph_get(); ev = ob.evaluated_get(dg) if ob.mode != 'EDIT' else ob; me = ev.to_mesh() if ev is not ob else ob.data
        s.bvh = None; s.grid = None
        uvl = me.uv_layers.active
        if not uvl or not len(me.polygons): 
            if ev is not ob: ev.to_mesh_clear()
            return False
        me.calc_loop_triangles(); n = len(me.loop_triangles); V = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', V); s.V = V.reshape(-1, 3).astype(float); T = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('vertices', T); s.T = T.reshape(-1, 3); L = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('loops', L)
        U = np.empty(len(me.loops) * 2, np.float32); uvl.uv.foreach_get('vector', U); U = np.clip(np.nan_to_num(U, nan=0., posinf=0., neginf=0.), -1e4, 1e4); s.UV = U.reshape(-1, 2)[L].reshape(-1, 3, 2).astype(float) * (s.W, s.H); mi = np.empty(n, np.int32); me.loop_triangles.foreach_get('material_index', mi)
        good = [bool((k := canvas_node(m.material)) and k.image and k.image.name == s.img_name) for m in ob.material_slots] or [True]; s.ok = np.array([good[min(i, len(good) - 1)] for i in mi], bool)
        if not s.ok.any(): s.ok[:] = True
        s.grid_share = float((np.abs(s.UV[s.ok] - np.rint(s.UV[s.ok])).max(-1) < .02).mean())
        s.UV -= np.floor(s.UV.mean(1) / (s.W, s.H))[:, None] * (s.W, s.H)                # tiles outside 0..1 wrap back
        s.bvh = BVHTree.FromPolygons([Vector(v) for v in s.V], [tuple(map(int, t)) for t in s.T], all_triangles=True); a, b, c = s.V[s.T[:, 0]], s.V[s.T[:, 1]], s.V[s.T[:, 2]]; s.N = np.cross(b - a, c - a); s.N /= np.maximum(np.linalg.norm(s.N, axis=1), 1e-12)[:, None]
        if ev is not ob: ev.to_mesh_clear()
        par = list(range(n))
        def find(i):
            while par[i] != i: par[i] = par[par[i]]; i = par[i]
            return i
        E = {}
        for i in range(n):
            for k in range(3):
                j = (k + 1) % 3; e = tuple(sorted(((int(s.T[i, k]), *np.round(s.UV[i, k], 2)), (int(s.T[i, j]), *np.round(s.UV[i, j], 2)))))
                if e in E: par[find(i)] = find(E[e])
                else: E[e] = i
        s.owner = np.full((s.H, s.W), -1, np.int32)
        for i in np.flatnonzero(s.ok):
            ys, xs = core.raster(s.UV[i], s.W, s.H); r = find(int(i))
            for o in np.unique(s.owner[ys, xs]):
                if o >= 0 and find(int(o)) != r: par[find(int(o))] = r
            s.owner[ys, xs] = r
        lut = np.array([find(i) for i in range(n)], np.int32); s.isl = lut; m = s.owner >= 0; s.owner[m] = lut[s.owner[m]]; s.bleed = core.bleed_map(m, 2); o = s.others(ob)
        if o is not None: k = ~o.ravel()[s.bleed[0]]; s.bleed = (s.bleed[0][k], s.bleed[1][k])          # padding never covers another model's pixels
        return True
    def others(s, ob):
        """texels that other models use on this same texture"""
        out = None; done = {ob.data.name}; left = 30000
        for k in bpy.data.objects:
            if k.type != 'MESH' or not k.users_scene or k.data.name in done or not k.data.uv_layers.active: continue
            use = [i for i, m in enumerate(k.material_slots) if (n := canvas_node(m.material)) and n.image and n.image.name == s.img_name]
            if not use: continue
            me = k.data; done.add(me.name); me.calc_loop_triangles(); left -= len(me.loop_triangles)
            if left < 0: break
            if out is None: out = np.zeros((s.H, s.W), bool)
            U = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.uv.foreach_get('vector', U); U = np.clip(np.nan_to_num(U, nan=0., posinf=0., neginf=0.), -1e4, 1e4).reshape(-1, 2) * (s.W, s.H)
            for t in me.loop_triangles:
                if t.material_index in use or len(k.material_slots) == 1: q = U[list(t.loops)].astype(float); q -= np.floor(q.mean(0) / (s.W, s.H)) * (s.W, s.H); ys, xs = core.raster(q, s.W, s.H); out[ys, xs] = True
        return out
    def texel(s, tri, co):
        a, b, c = s.V[s.T[tri]]; p = np.array(co); v0, v1, v2 = b - a, c - a, p - a; d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1; q = d00 * d11 - d01 * d01
        if abs(q) < 1e-20: return None
        v = (d11 * d20 - d01 * d21) / q; w = (d00 * d21 - d01 * d20) / q; return s.UV[tri, 0] * (1 - v - w) + s.UV[tri, 1] * v + s.UV[tri, 2] * w
    def hit_at(s, tri, co):
        if not s.ok[tri]: return None
        u = s.texel(tri, co)
        if u is None: return None
        x, y = int(math.floor(u[0])), int(math.floor(u[1])); lo, hi = np.floor(s.UV[tri].min(0) + 1e-4), np.ceil(s.UV[tri].max(0) - 1e-4) - 1; x = int(min(max(x, lo[0]), max(hi[0], lo[0]))); y = int(min(max(y, lo[1]), max(hi[1], lo[1]))); return Hit(x % s.W, y % s.H, int(s.isl[tri]), int(tri), tuple(co))
    def ray(s, o, d, cull=True):
        """origin and direction in object space. cull: skip faces that point away, as with backface culling on"""
        if s.bvh is None: return None
        o, d = Vector(o), Vector(d)
        if d.length < 1e-12: return None
        d.normalize()
        if not cull:                                                                            # what you see is the first face, unless a front face lies right on it
            co, n, i, dist = s.bvh.ray_cast(o, d)
            if co is None: return None
            if float(s.N[i] @ np.array(d)) >= 0:
                near = max(float(np.ptp(s.V, axis=0).max()) * 1e-4, 1e-5); p = co + d * near * .01
                for _ in range(4):
                    q = s.bvh.ray_cast(p, d, near)
                    if q[0] is None: break
                    if float(s.N[q[2]] @ np.array(d)) < 0: return s.hit_at(q[2], q[0])
                    p = q[0] + d * near * .01
            return s.hit_at(i, co)
        for _ in range(64):
            co, n, i, dist = s.bvh.ray_cast(o, d)
            if co is None: return None
            if float(s.N[i] @ np.array(d)) < 0: return s.hit_at(i, co)
            o = co + d * max(1e-5, dist * 1e-6)
        return None
    # ------------------------------------------------ screen output
    def touch(s, r):
        r = (max(r[0], 0), max(r[1], 0), min(r[2], s.W), min(r[3], s.H))
        if r[2] <= r[0] or r[3] <= r[1]: return
        d = s.dirty; s.dirty = r if d is None else (min(d[0], r[0]), min(d[1], r[1]), max(d[2], r[2]), max(d[3], r[3]))
    def touch_all(s): s.stale = True; s.touch((0, 0, s.W, s.H))
    def flush_maps(s):
        if s.mapflush: s.names()
        for n, a in s.mapflush.items():
            i = bpy.data.images.get(n)
            if i and tuple(i.size) == (a.shape[1], a.shape[0]): write(i, a); s.mapdirty.add(n)
        s.mapflush = {}
    def flush(s, force=False, bleed=True):
        im = s.img
        if s.dirty is None or im is None: return
        now = time.perf_counter()
        if not force and now - s.last_flush < max(.012, 2 * s.cost): return
        if s.st and s.st['maps']: s.map_update(s.dirty)
        elif s.stale:
            for n in s.mbase: s.compose(n, s.map_rect(n, s.dirty))
        s.stale = False; s.flush_maps()
        x0, y0, x1, y1 = s.dirty; c = s.flat(s.dirty); s.out[y0:y1, x0:x1] = c; s.buf[y0:y1, x0:x1] = c.astype(np.float32) / 255
        for t, f in (s.pads() if bleed and force else ()):
            s.out.reshape(-1, 4)[t] = s.out.reshape(-1, 4)[f]; s.buf.reshape(-1, 4)[t] = s.buf.reshape(-1, 4)[f]
        im.pixels.foreach_set(s.buf.ravel()); show(im); s.dirty = None; s.unsaved = s.changed = True; s.last_flush = time.perf_counter(); s.cost = s.last_flush - now
        if force: s.alpha()
    def alpha(s):
        """does the model have empty pixels now?"""
        G = [g['owner'] for _, g in s.geos.values() if g['owner'] is not None]
        if not G or s.st is not None: return
        own = np.any([g >= 0 for g in G], 0); h = bool((s.out[..., 3][own] < 255).any())
        if s.natural is None: d = s.data.get(s.img.pixelation_station.layers[0].uid) if len(s.img.pixelation_station.layers) else None; s.natural = bool(h and d is not None and (d[..., 3][own] < 255).any())
        if h or s.holes is not False: see_through(s.img, h, s.natural)
        s.holes = h
    # ------------------------------------------------ strokes
    def begin(s, color, erase=False, opacity=1., pat='SOLID', lock=False, shade=0, pal=None, keep_inside=True, paint=True, maps=()):
        """paint: change the color. maps: (image name, channels, times brush color?, value) of other textures to paint along. For a normal map: (image name, 'RELIEF', green points down?, (height to add, what sets it: SHAPE, LIGHT or BOTH, darkest, lightest))"""
        s.restore(); s.names(); it = s.item()
        if it.locked or not it.visible: return False
        s.remember(); s.st = dict(uid=it.uid, before=s.cur.copy(), mask=np.zeros((s.H, s.W), bool), color=np.array(color, np.uint8), erase=erase, op=opacity, pat=pat, lock=lock, shade=shade, pal=pal, inside=keep_inside, r=None, paint=paint, maps=[], ink=None)
        new, fresh = [], []
        for n, ch, ink, v in maps:
            if bpy.data.images.get(n) is None: continue
            if n not in s.mbase: fresh.append(n)
            k = next((k for k in s.st['maps'] if k['name'] == n), None)
            if k is None: s.absorb(n); a = s.map_entry(it.uid, n, ch == 'RELIEF'); k = dict(name=n, before=a.copy(), now=a, sets=[]); s.st['maps'].append(k)
            if ch == 'RELIEF':
                k['lift'] = v; s.neutral[n] = s.FLAT; (s.dx.add if ink else s.dx.discard)(n)
                if n not in new: new.append(n)
            else: k['sets'].append((ch, ink, v)); s.neutral.setdefault(n, (0, 0, 0) if ink else (255, 128, 0) if len(ch) == 1 else (128,) * 3)
        if new and s.seg is None: s.segment()
        for n in fresh: s.compose(n)
        s.flush_maps()
        if erase:                                                                               # erasing a layer also takes away the shine and glow painted on it
            for n in s.mbase:                                                                       # on the layer that owns the original texture, that goes as well
                if it.uid in s.root[n] and not s.bumpy(n): s.map_entry(it.uid, n)
            for n, a in s.mdata.get(it.uid, {}).items():
                if bpy.data.images.get(n) and (used(a) or it.uid in s.root[n]): s.absorb(n); s.st['maps'].append(dict(name=n, before=a.copy(), now=a, sets=None))
        if s.st['maps']: s.st['ink'] = np.zeros((s.H, s.W, 4), np.uint8)
        return True
    def map_update(s, q):
        """bring the other textures up to date inside a canvas rectangle. They may have another size than the canvas"""
        t = s.st
        for k in t['maps']:
            B, A = k['before'], k['now']; H, W = B.shape[:2]; u0, v0, u1, v1 = R = s.map_rect(k['name'], q); yy, xx = ((np.arange(v0, v1) + .5) * s.H / H).astype(int), ((np.arange(u0, u1) + .5) * s.W / W).astype(int)
            ink = t['ink'][yy][:, xx].astype(np.float32); a = ink[..., 3] / 255 * t['mask'][yy][:, xx]; o = B[v0:v1, u0:u1].astype(np.float32)
            if B.ndim == 2:
                o = o * (1 - a) if k['sets'] is None else np.where(a > 0, np.clip(o + s.height(k['lift'], ink, a), -core.LIMIT, core.LIMIT), o); A[v0:v1, u0:u1] = np.rint(o).astype(np.int16); s.compose(k['name'], R); continue
            if k['sets'] is None and t['uid'] in s.root[k['name']]:
                c = o[..., 3:] / 255; cov = a[..., None] + c * (1 - a[..., None]); o[..., :3] = (np.array(s.neutral.get(k['name'], (0, 0, 0)), np.float32) * a[..., None] + o[..., :3] * c * (1 - a[..., None])) / np.maximum(cov, 1e-6); o[..., 3:] = cov * 255
            elif k['sets'] is None: o[..., 3:] *= (1 - a)[..., None]
            for ch, color, v in k['sets'] or ():
                for c in ch: under = o[..., 3 + c] / 255 * (1 - a); cov = a + under; o[..., c] = ((ink[..., c] * v if color else 255 * v) * a + o[..., c] * under) / np.maximum(cov, 1e-6); o[..., 3 + c] = cov * 255
            A[v0:v1, u0:u1] = np.rint(o).clip(0, 255).astype(np.uint8); s.compose(k['name'], R)
    @staticmethod
    def height(lift, ink, a):
        """how much every pixel is raised. For stamps the light parts can stand higher than the dark ones"""
        v, how, lo, hi = lift; f = np.ones(a.shape, np.float32)
        if how != 'SHAPE' and hi - lo >= 12: f = np.clip((core.luma(ink) - lo) / (hi - lo), 0, 1); f = f if how == 'LIGHT' else .5 + f / 2
        return v * a * f
    def _allowed(s, xs, ys, isl):
        m = (xs >= 0) & (ys >= 0) & (xs < s.W) & (ys < s.H); xs, ys, isl = xs[m], ys[m], isl[m] if isinstance(isl, np.ndarray) else isl
        if s.st['inside'] and s.owner is not None:
            i = isl if isinstance(isl, np.ndarray) else np.full(len(xs), isl); k = (i < 0) | (s.owner[ys, xs] == i); xs, ys = xs[k], ys[k]
        if s.sel is not None: k = s.sel[ys, xs]; xs, ys = xs[k], ys[k]
        k = core.pattern(s.st['pat'], xs, ys); return xs[k], ys[k]
    def put(s, xs, ys, isl=-1, colors=None, copy=False):
        """paint texels once per stroke. colors: optional RGBA per texel. copy: these are the mirrored texels of another put"""
        xs, ys = np.asarray(xs, int).ravel(), np.asarray(ys, int).ravel()
        if colors is not None:                                                              # keep colours lined up with the texels that survive
            tmp = np.zeros((s.H, s.W, 4), np.uint8); k = (xs >= 0) & (ys >= 0) & (xs < s.W) & (ys < s.H); tmp[ys[k], xs[k]] = np.asarray(colors)[k]
        xs, ys = (xs, ys) if copy else s._allowed(xs, ys, isl); t = s.st; k = ~t['mask'][ys, xs]; xs, ys = xs[k], ys[k]
        if not len(xs): return
        if t.get('mirror') and not copy: t['mirror'](s, xs, ys, None if colors is None else tmp[ys, xs])
        d = s.data[t['uid']]; old = t['before'][ys, xs]
        if t['lock']: k = old[:, 3] > 0; xs, ys, old = xs[k], ys[k], old[k]
        if not len(xs): return
        if t['shade']: new = core.shade(old, t['pal'], t['shade'])
        elif t['erase']:
            if t['ink'] is not None: t['ink'][ys, xs, 3] = np.rint(255 * t['op'])
            new = old.copy(); new[:, 3] = np.rint(old[:, 3] * (1 - t['op'])); new[new[:, 3] == 0] = 0
        else:
            c = np.broadcast_to(t['color'], old.shape) if colors is None else tmp[ys, xs]
            if t['ink'] is not None: t['ink'][ys, xs] = c; t['ink'][ys, xs, 3] = np.rint(np.asarray(c)[..., 3] * t['op'])
            new = c if t['op'] >= 1 and colors is None else np.rint(core.over(old / 255., c / 255., t['op']) * 255).astype(np.uint8)
        if t['paint']: d[ys, xs] = new
        t['mask'][ys, xs] = True; r = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1); q = t['r']; t['r'] = r if q is None else (min(q[0], r[0]), min(q[1], r[1]), max(q[2], r[2]), max(q[3], r[3])); s.touch(r)
    def reset_stroke(s):
        t = s.st
        if t['r']: x0, y0, x1, y1 = t['r']; s.data[t['uid']][y0:y1, x0:x1] = t['before'][y0:y1, x0:x1]; s.touch(t['r'])
        t['mask'][:] = False; t['r'] = None
        for k in t['maps']: k['now'][:] = k['before']; H, W = k['now'].shape[:2]; s.compose(k['name'], (0, 0, W, H))
    def dab(s, hits, size, shape):
        o = core.brush(size, shape)
        for h in hits:
            if h is None: continue
            s.put(h.x + o[:, 0], h.y + o[:, 1], s.home(h))
    def home(s, h):
        """piece that limits the brush; none where UVs repeat outside the texture"""
        return h.isl if h.isl >= 0 and s.owner is not None and 0 <= h.x < s.W and 0 <= h.y < s.H and s.owner[h.y, h.x] == h.isl else -1
    def join(s, a, b):
        """fill the gap between two samples if they are on the same island"""
        if a is None or b is None or a.isl != b.isl or (a.isl >= 0 and max(abs(a.x - b.x), abs(a.y - b.y)) > 24): return [b] if b else []
        return [Hit(x, y, b.isl, b.tri, b.co) for x, y in core.line(a.x, a.y, b.x, b.y)[1:-1]] + [b]
    def end(s):
        t = s.st; maps = []
        if t and t['r'] and t['maps']:
            f = t['mask'].ravel(); ink = t['ink'].reshape(-1, 4)
            for a, b in s.pads(): k = f[b]; f[a[k]] = True; ink[a[k]] = ink[b[k]]                 # padding of the painted pixels too
            s.map_update((0, 0, s.W, s.H))
            for k in t['maps']:
                d = k['now'] != k['before']; d = np.argwhere(d if d.ndim == 2 else d.any(-1))
                if len(d): (v0, u0), (v1, u1) = d.min(0), d.max(0) + 1; maps.append((k['name'], (int(u0), int(v0), int(u1), int(v1)), k['before'][v0:v1, u0:u1].copy(), k['now'][v0:v1, u0:u1].copy())); bpy.data.images[k['name']].pixelation_station.painted = True
        s.st = None
        if t and t['r'] and (t['paint'] or maps):
            x0, y0, x1, y1 = t['r']; q = np.s_[y0:y1, x0:x1]; s.undo_stack.append((t['uid'], t['r'], t['before'][q].copy(), s.data[t['uid']][q].copy(), maps, number())); del s.undo_stack[:-HISTORY]; s.redo_stack.clear(); s.touch(t['r']); note(s)
        s.flush(True)
    def _swap(s, a, b, k, n):
        s.names()
        while a and (n is None or a[-1][-1] == n):
            if a[-1][0] == '#geo': return 'GEO'                                                 # a UV change: the operator swaps meshes, materials and session
            e = a.pop()
            if e[0] == '#lay':
                m, act, data, maps, *more = e[k - 1]; now = s.state(); e = (e[0], e[1], now, None, e[-1]) if k == 2 else (e[0], now, e[2], None, e[-1])      # opacity or names changed since: redo brings them back
                for i in (s.img.pixelation_station.layers if s.img else ()):
                    if i.uid not in data: s.drop_store(i)                                       # no hidden leftovers in the file
                s.meta = [dict(q) for q in m]; s.meta_active = act; s.data = dict(data); s.mdata = {u: dict(d) for u, d in maps.items()}; b.append(e)
                r, o = more if more else ({}, {}); s.mbase = {**s.mbase, **o}; s.root = {n: r.get(n, (m[0]['uid'],)) for n in s.mbase}      # a map that came in later belonged to the bottom layer then
                if s.img: s.restore(True); s.touch_all(); s.flush(True)
                return True
            if e[0] in s.data:
                x0, y0, x1, y1 = e[1]; s.data[e[0]][y0:y1, x0:x1] = e[k]; b.append(e)
                for q in (e[4] if len(e) > 5 else ()):
                    if q[0] not in s.mbase: continue
                    a = s.map_entry(e[0], q[0], q[k].ndim == 2); u = q[1]
                    if a.shape[0] >= u[3] and a.shape[1] >= u[2]: a[u[1]:u[3], u[0]:u[2]] = q[k]; s.compose(q[0], u)
                s.touch(e[1]); s.flush(True); return True
        return False
    def undo(s, n=None): return s._swap(s.undo_stack, s.redo_stack, 2, n)                       # n: only the entry of this history number
    def redo(s, n=None): return s._swap(s.redo_stack, s.undo_stack, 3, n)
    def fill(s, h, mode, tol):
        ref = s.out; al = np.ones((s.H, s.W), bool); h = Hit(h.x, h.y, s.home(h))
        if h.isl >= 0: al = s.owner == h.isl
        if s.sel is not None: al &= s.sel
        if mode == 'ISLAND': m = al
        elif mode == 'COLOR': m = core.similar(ref, h.x, h.y, tol, None if s.sel is None else s.sel); h = Hit(h.x, h.y)
        else: m = core.flood(core.similar(ref, h.x, h.y, tol, al), h.x, h.y)
        ys, xs = np.nonzero(m); s.put(xs, ys, h.isl)
    # ------------------------------------------------ overlays (object space)
    def quad(s, h, size):
        """corners of the brush footprint on the face under the cursor"""
        if h.tri < 0: return None
        U = s.UV[h.tri]; P = s.V[s.T[h.tri]]; A = np.stack([U[1] - U[0], U[2] - U[0]], 1)
        if abs(np.linalg.det(A)) < 1e-9: return None
        x, y, w, hh = footprint(h, size); off = s.N[h.tri] * np.ptp(s.V, axis=0).max() * 6e-4; out = []
        base = np.floor(U.mean(0) / (s.W, s.H)) * (s.W, s.H)
        for cx, cy in ((x, y), (x + w, y), (x + w, y + hh), (x, y + hh)): k = np.linalg.solve(A, np.array((cx, cy), float) + base - U[0]); out.append(tuple(P[0] + k[0] * (P[1] - P[0]) + k[1] * (P[2] - P[0]) + off))
        return out
    def sel_edges(s):
        """outline of the selection in texels, straight runs as one line: (n, 2, 2)"""
        k = getattr(s, '_edges', None)
        if k and k[0] is s.sel: return k[1]
        x0, y0, x1, y1 = s.sel_box; m = np.pad(s.sel[y0:y1, x0:x1], 1); out = []
        for flip in (False, True):
            g = m.T if flip else m; e = np.pad((g[1:-1, 1:] != g[1:-1, :-1]).T, ((0, 0), (1, 1))); c, a = np.nonzero(e[:, 1:] & ~e[:, :-1]); _, b = np.nonzero(~e[:, 1:] & e[:, :-1])      # c: which line, a to b: along it
            q = np.stack([np.stack([c, a], 1), np.stack([c, b], 1)], 1); out.append(q[..., ::-1] if flip else q)
        L = (np.concatenate(out) + (x0, y0)).astype(float); s._edges = (s.sel, L); return L
    def box_lines(s):
        """the outline of the selection drawn over the faces it covers"""
        k = getattr(s, '_box', None)
        if k and k[0] is s.sel and k[1] is s.UV: return k[2]
        L = s.sel_edges(); a0, b0 = L.min(1), L.max(1); x0, y0, x1, y1 = s.sel_box; out = [np.zeros((0, 3))]; eps = np.ptp(s.V, axis=0).max() * 8e-4; lo, hi = s.UV.min(1), s.UV.max(1)
        for i in np.flatnonzero(s.ok & (lo[:, 0] <= x1) & (hi[:, 0] >= x0) & (lo[:, 1] <= y1) & (hi[:, 1] >= y0)):
            U = s.UV[i]; A = np.stack([U[1] - U[0], U[2] - U[0]], 1)
            if abs(np.linalg.det(A)) < 1e-9: continue
            E = L[((a0 <= hi[i]) & (b0 >= lo[i])).all(1)]
            if not len(E): continue
            K = (E - U[0]) @ np.linalg.inv(A).T; p, q = K[:, 0], K[:, 1]; f, g = (np.column_stack([v, 1 - v.sum(1)]) for v in (p, q)); d = np.where(f == g, 1, f - g)      # clip to the triangle
            t0 = np.where((f < 0) & (g >= 0), f / d, 0).max(1); t1 = np.where((g < 0) & (f >= 0), f / d, 1).min(1); ok = ~((f < 0) & (g < 0)).any(1) & (t1 - t0 > 1e-6)
            k = np.stack([p + (q - p) * t0[:, None], p + (q - p) * t1[:, None]], 1)[ok].reshape(-1, 2); Q = s.V[s.T[i]] + s.N[i] * eps; out.append(Q[0] + k[:, :1] * (Q[1] - Q[0]) + k[:, 1:] * (Q[2] - Q[0]))
        s._box = (s.sel, s.UV, np.concatenate(out).astype(np.float32)); return s._box[2]
    def sel_pixels(s, a):
        """copy of the selected part of a picture; what is not selected is see-through"""
        x0, y0, x1, y1 = s.sel_box; a = a[y0:y1, x0:x1].copy(); a[~s.sel[y0:y1, x0:x1]] = 0; return a
    def grid_lines(s, cap=160000):
        if s.grid is None:
            out = []; eps = np.ptp(s.V, axis=0).max() * 4e-4
            for i in np.flatnonzero(s.ok):
                U, P = s.UV[i], s.V[s.T[i]] + s.N[i] * eps
                for ax in (0, 1):
                    for k in range(int(np.ceil(U[:, ax].min() - 1e-6)), int(np.floor(U[:, ax].max() + 1e-6)) + 1):
                        pts = []
                        for a, b in ((0, 1), (1, 2), (2, 0)):
                            p, q = U[a, ax] - k, U[b, ax] - k
                            if p * q <= 0 and p != q: t = p / (p - q); pts.append(P[a] + t * (P[b] - P[a]))
                        if len(pts) >= 2:
                            d = [np.sum((w - pts[0]) ** 2) for w in pts]; j = int(np.argmax(d))
                            if d[j] > 0: out += [tuple(pts[0]), tuple(pts[j])]
                if len(out) > cap: break
            s.grid = out
        return s.grid
    # ------------------------------------------------ keeping the work
    def store(s):
        """write layers into the .blend and pack the painted image, so saving the file keeps everything"""
        im = s.img
        if im is None: return
        s.flush(True); p = im.pixelation_station; many = len(p.layers) > 1
        if many or any(i.opacity < 1 or not i.visible for i in p.layers):
            for it in p.layers:
                st = it.ref or (bpy.data.images.get(it.store) if it.store else None)
                if st is None or tuple(st.size) != (s.W, s.H) or s.shared(st, it): st = bpy.data.images.new('.pp_' + it.uid, s.W, s.H, alpha=True); st.use_fake_user = True; it.store = st.name; it.ref = st
                write(st, s.data[it.uid]); pack_image(st, s.data[it.uid])
        else:
            for it in p.layers: s.drop_store(it); it.store = ''; it.ref = None
        p.check = checksum(s.out)
        s.names()
        if s.mbase and (s.changed or s.mapdirty): im['pixelation_station_maps'] = s.pack_maps(); link_maps(im, s.mbase)
        for n in s.mapdirty:
            i = bpy.data.images.get(n)
            if i: pack_image(i, s.maps[n] if n in s.maps else read(i))
        s.mapdirty = set()
        if s.changed: pack_image(im, s.out); s.changed = False
