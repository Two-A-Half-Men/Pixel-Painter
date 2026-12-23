# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixelation Station - paint pixel art textures directly on low-poly models."""
import bpy, blf, json, math, os, re, time, traceback, numpy as np, gpu
from bpy.props import *
from bpy.app.handlers import persistent
from bpy_extras import view3d_utils as v3
from bpy_extras.io_utils import ImportHelper, ExportHelper
from gpu_extras.batch import batch_for_shader
from . import core, legacy, unwrap, seams, session, stamps, maps, symmetry, filters
from .session import Session, Hit, canvas_node

def version():
    """from the manifest, so there is one place to change it"""
    try:
        with open(os.path.join(os.path.dirname(__file__), 'blender_manifest.toml'), encoding='utf8') as f: return re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.M).group(1)
    except (OSError, AttributeError): return ''
VERSION = version()
for k in stamps.UI:
    if k.bl_label == 'Stamps': k.bl_label = ('Stamps  ' + VERSION).strip()
TOOL_3D, TOOL_2D = 'pixelation_station.tool_3d', 'pixelation_station.tool_2d'
TRUCK = '''0f2229 17343c 22505a 33717a 559097 8dbcb8  2c3038 4a5058 6f767d 969c9f b9bdbb d9dad3  10141b 1a212b 28323e 3a4855 52636f 7a8b93
2a1512 4a2318 74361c a04f22 c87533 e09a52  2a2410 5a4a14 94781a c9a227 e8c94a f8e68a  2a0a10 4e0f16 7f1a1c b02a22 d9493a f58a6a'''
GREYS = '000000 1c1c1c 383838 555555 717171 8d8d8d aaaaaa c6c6c6 e2e2e2 ffffff'
TOOLS = [('PENCIL', 'Pencil', 'Draw pixels (B)', 'GREASEPENCIL', 0), ('ERASER', 'Eraser', 'Erase to transparent, showing the layer below (E)', 'X', 1), ('LINE', 'Line', 'Drag a straight line (L)', 'IPO_LINEAR', 2), ('RECT', 'Rectangle', 'Drag a rectangle (U)', 'MESH_PLANE', 3), ('ELLIPSE', 'Ellipse', 'Drag an ellipse (O)', 'MESH_CIRCLE', 4),
         ('FILL', 'Fill', 'Fill an area (G)', 'IMAGE', 5), ('SHADE', 'Shade', 'Left button lighter, right button darker, along the palette ramp (H)', 'SHADING_RENDERED', 6), ('NORMAL', 'Normal', 'Like Shade, but for the normal map: left button raises, right button presses in, one step per stroke (J)', 'NORMALS_FACE', 10), ('STAMP', 'Stamp', 'Place a stamp or what you copied (K)', 'IMAGE_DATA', 7), ('PICK', 'Pick', 'Pick a color (I, or Alt+click)', 'EYEDROPPER', 8), ('SELECT', 'Select', 'Drag a box; painting then stays inside it. Shift+drag adds another box to it (M)', 'SELECT_SET', 9)]
KEYS = dict(PENCIL='B', ERASER='E', LINE='L', RECT='U', ELLIPSE='O', FILL='G', SHADE='H', NORMAL='J', STAMP='K', PICK='I', SELECT='M')
ERR = []                                                                                     # drawing errors, readable for debugging
icons = None

def P(c=None): return (c or bpy.context).scene.pixelation_station
def rgb8(c): return [int(round(min(max(v, 0), 1) * 255)) for v in c[:3]]
def redraw():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type in {'VIEW_3D', 'IMAGE_EDITOR'}: a.tag_redraw()
def pal_array(p): return np.array([rgb8(c.color) for c in p.palette], np.uint8).reshape(-1, 3)
def set_palette(p, arr):
    p.palette.clear()
    for c in arr: p.palette.add().color = [v / 255 for v in c[:3]]
GONE = [None]                                                                                # last removed color and its place, so Add can put it back there
def chosen(p):
    """place of the main color in the palette, or -1. With doubles: the one that was clicked"""
    L = [i for i, k in enumerate(p.palette) if rgb8(k.color) == rgb8(p.main)]; return p.swatch if p.swatch in L else L[0] if L else -1
def remove_color(p, i): GONE[0] = (i, rgb8(p.palette[i].color)); p.palette.remove(i)
def icon(c):
    k = '%02x%02x%02x' % tuple(rgb8(c))
    if k not in icons:
        i = icons.new(k); i.icon_size = (16, 16); a = np.ones((16, 16, 4), np.float32); a[..., :3] = [v / 255 for v in rgb8(c)]; a[0] = a[-1] = a[:, 0] = a[:, -1] = (0, 0, 0, 1); i.icon_pixels_float = a.ravel()
    return icons[k].icon_id

# ---------------------------------------------------------------- session control
def active_canvas(c):
    ob = c.active_object
    if ob is None or ob.type != 'MESH': return None, None, None
    n = canvas_node(ob.active_material) or next((k for m in ob.material_slots if (k := canvas_node(m.material))), None); return ob, n, n.image if n else None

def ensure(c, area=None, check=True):
    """session for what the user is looking at. Returns (session, message)"""
    area = area or c.area; ob, node, img = active_canvas(c)
    if area and area.type == 'IMAGE_EDITOR':
        im = area.spaces.active.image
        if im is None: im = img
        if im != img: ob = node = None
        img = im
    elif ob is None: return None, 'Select a mesh object first'
    m = problem(img)
    if m: return None, m
    s = session.S = attach(img, ob, node, check); return s, ''

def problem(img):
    """why this image cannot be painted, or None"""
    if img is None: return 'No color texture here yet: use Quick Setup'
    if img.source == 'TILED': return 'UDIM textures are not supported yet'
    if img.source not in {'FILE', 'GENERATED'}: return 'Movies, sequences and render results cannot be painted'
    if img.library: return 'This texture is linked from another file'
    if img.channels != 4: return 'Only RGBA textures are supported'
    if img.is_float: return 'Only 8-bit textures are supported'
    if not img.size[0] or not img.has_data and not len(img.pixels): return 'The texture could not be loaded'
    if max(img.size) > 4096: return 'Texture is larger than 4096 px'

def attach(img, ob, node=None, check=True):
    """the session of a texture, looking at one of the objects that use it"""
    if legacy.group(img) is not None: legacy.move()                                                # appended from a file painted with an older version
    if node and node.interpolation != 'Closest' and not node.id_data.library: node.interpolation = 'Closest'
    session.settle(); s = session.POOL.get(img.name)
    if s is not None and s.img != img: s = None
    if s is None: s = renamed(img)
    if s and ((s.W, s.H) != tuple(img.size) or s.st is None and not len(img.pixelation_station.layers) and not np.array_equal(session.read(img), s.out)): s = None       # another image took this name
    if s is None:
        s = session.POOL[img.name] = Session(img, ob); return s
    if s.st is None:
        s.restore()
        if ob: s.use(ob, check)
        if check and s.dirty is None and s.W * s.H <= 1 << 20 and not np.array_equal(session.read(img), s.out):
            it = s.new_item(img.pixelation_station, 'Edited outside'); s.data[it.uid] = session.read(img); img.pixelation_station.active = len(img.pixelation_station.layers) - 1; s.remember(); s.touch_all(); s.flush(True)
    return s

def renamed(img):
    """the session of a texture that got a new name"""
    session.settle(); s = session.POOL.get(img.name)
    if s: return s
    u = {i.uid for i in img.pixelation_station.layers}
    for n, s in list(session.POOL.items()):
        if u and u == set(s.data) and s.img is None:
            s.uid = session.ident(img); session.settle(); return session.POOL.get(img.name)
def close(): session.S = None
def forget(): filters.LIVE.clear(); PUSH[0] = 0.; session.S = None; session.POOL.clear(); session.LOG.clear(); session.REDO.clear()
def store_all():
    session.settle()
    for s in list(session.POOL.values()):
        if s.img and s.st is None and s.changed: s.store()

def adopt(s):
    """the bottom layer takes over the roughness, metallic, emission and normal textures the material already has"""
    for n, v in maps.layout(s.img, canvas_node).items():
        if n not in s.mbase: s.absorb(n)
        elif s.neutral.get(n) == v: continue
        s.neutral[n] = v
        if s.st is None: s.compose(n)
    if s.st is None: s.flush_maps()
def refresh(self=None, c=None):
    session.settle(); s = session.S
    if session.QUIET[0]: return
    if s and s.img and s.st is None:
        adopt(s); s.absorb(); s.remember(); s.touch_all(); s.flush(True); redraw()

# ---------------------------------------------------------------- data
class PXS_Color(bpy.types.PropertyGroup): color: FloatVectorProperty(subtype='COLOR_GAMMA', size=3, min=0, max=1)
class PXS_Ref(bpy.types.PropertyGroup): img: PointerProperty(type=bpy.types.Image)                                             # (name is built in)
class PXS_Layer(bpy.types.PropertyGroup):
    ref: PointerProperty(type=bpy.types.Image); uid: StringProperty(); store: StringProperty(); name: StringProperty(default='Layer'); locked: BoolProperty(description='Protect this layer from painting')
    visible: BoolProperty(default=True, update=refresh, description='Show this layer'); opacity: FloatProperty(default=1, min=0, max=1, subtype='FACTOR', update=refresh)
    mode: EnumProperty(items=[('NORMAL', 'Normal', ''), ('MULTIPLY', 'Multiply', 'Good for shadows'), ('SCREEN', 'Screen', 'Good for glow'), ('ADD', 'Add', ''), ('OVERLAY', 'Overlay', '')], update=refresh)
class PXS_Image(bpy.types.PropertyGroup): layers: CollectionProperty(type=PXS_Layer); refs: CollectionProperty(type=PXS_Ref); active: IntProperty(); check: StringProperty(); export_path: StringProperty(subtype='FILE_PATH'); stamp_on: BoolProperty(); stamp_name: StringProperty(name='Name', maxlen=60, description='Name of the stamp'); stamp_old: StringProperty(); painted: BoolProperty()
class PXS_Scene(bpy.types.PropertyGroup):
    tool: EnumProperty(items=TOOLS); last: StringProperty(default='PENCIL')
    main: FloatVectorProperty(name='Main', subtype='COLOR_GAMMA', size=3, min=0, max=1, default=(.788, .635, .153), description='Left button color'); second: FloatVectorProperty(name='Second', subtype='COLOR_GAMMA', size=3, min=0, max=1, default=(.1, .13, .17), description='Right button color')
    size: IntProperty(name='Size', default=1, min=1, max=64); shape: EnumProperty(items=[('SQUARE', 'Square', ''), ('ROUND', 'Round', '')]); opacity: FloatProperty(name='Opacity', default=1, min=.01, max=1, subtype='FACTOR')
    pattern: EnumProperty(name='Pattern', items=[('SOLID', 'Solid', ''), ('CHECKER', 'Checker 50%', ''), ('LIGHT', 'Dots 25%', ''), ('SPARSE', 'Dots 12%', ''), ('HEAVY', 'Dots 75%', ''), ('LINES', 'Lines', '')])
    filled: BoolProperty(name='Filled', default=False); lock_alpha: BoolProperty(name='Lock transparency', description='Only repaint pixels that already have color'); stay: BoolProperty(name='Stay on this piece', default=False, description='Lock painting to the active object. Other objects are left alone, also when a stroke runs over them', update=lambda s, c: redraw()); inside: BoolProperty(name='Stop at panel edges', default=True, description='Keep the brush from spilling onto unrelated parts of the texture')
    use_color: BoolProperty(name='Color', default=True, description='Paint the color. Turn off to change only roughness, metallic or emission')
    use_rough: BoolProperty(name='Paint roughness', description='Also paint roughness into the material'); rough: FloatProperty(name='Roughness', default=.5, min=0, max=1, subtype='FACTOR', description='0 is mirror smooth, 1 is fully matte')
    use_metal: BoolProperty(name='Paint metallic', description='Also paint metallic into the material'); metal: FloatProperty(name='Metallic', default=0, min=0, max=1, subtype='FACTOR', description='0 is paint, plastic or rust, 1 is bare metal')
    use_emit: BoolProperty(name='Paint emission', description='Also paint glow into the material, in the brush color'); emit: FloatProperty(name='Emission', default=1, min=0, max=1, subtype='FACTOR', description='How strongly the brush color glows. 0 removes glow')
    bump: FloatProperty(name='Strength', default=.5, min=.05, max=1, subtype='FACTOR', description='How far one stroke raises or presses in. Go over it again for more')
    use_bump: BoolProperty(name='Stamp normals', description='Press the stamp into the normal map: left button raises, right button presses in'); stamp_color: BoolProperty(name='Stamp color too', description='Also put down the colors of the stamp, not only its relief')
    relief: EnumProperty(name='Height from', default='BOTH', items=[('BOTH', 'Shape and brightness', 'The whole stamp stands out, its light parts most'), ('SHAPE', 'Shape only', 'The whole stamp gets the same height'), ('LIGHT', 'Brightness only', 'Light parts stand out, the darkest parts stay level')])
    mx: BoolProperty(name='X', description='Also paint on the other side, left to right along X', update=lambda s, c: redraw()); my: BoolProperty(name='Y', description='Also paint on the other side along Y', update=lambda s, c: redraw()); mz: BoolProperty(name='Z', description='Also paint on the other side along Z (top and bottom)', update=lambda s, c: redraw())
    sym_center: EnumProperty(name='Center', items=[('OBJECT', 'Object origin', 'The origin and directions of the object you paint on'), ('BOUNDS', 'Middle of object', 'The middle of its size. Use this when the origin is not in the middle'), ('CURSOR', '3D cursor', 'The place and rotation of the 3D cursor. One shared center for several objects'), ('WORLD', 'World center', 'One shared center for several objects')], description='Where the mirror stands', update=lambda s, c: redraw()); sym_show: BoolProperty(name='Show mirror', default=True, description='Draw the mirror in the 3D View', update=lambda s, c: redraw())
    fill: EnumProperty(name='Fill', items=[('AREA', 'Area', 'Connected pixels of the same color'), ('COLOR', 'Same color', 'Every pixel of this color in the whole texture'), ('ISLAND', 'Whole piece', 'The whole panel under the cursor')]); tol: IntProperty(name='Tolerance', default=0, min=0, max=255)
    ramp: IntProperty(name='Colors per row', default=6, min=2, max=32, description='How the palette is laid out here. It does not change what Shade does'); palette: CollectionProperty(type=PXS_Color); swatch: IntProperty(default=-1, options={'HIDDEN'})
    stamp_id: StringProperty(default='BIOHAZARD'); rot: IntProperty(name='Turns', default=0, min=0, max=3); flip: BoolProperty(name='Flip')
    step: IntProperty(options={'HIDDEN'}); grid: BoolProperty(name='Pixel grid', update=lambda s, c: redraw()); filters: PointerProperty(type=filters.PXS_Filter)

# ---------------------------------------------------------------- finding the texel under the mouse
def hit_3d(s, region, rv, xy, M=None):
    ob = s.ob
    if ob is None or s.bvh is None: return None
    I = M or ob.matrix_world.inverted_safe(); o = v3.region_2d_to_origin_3d(region, rv, xy); d = v3.region_2d_to_vector_3d(region, rv, xy); return s.ray(I @ o, I.to_3x3() @ d, culling())
def culling():
    sp = bpy.context.space_data; return bool(sp and sp.type == 'VIEW_3D' and sp.shading.type == 'SOLID' and sp.shading.show_backface_culling)
def see(c, region, rv, xy):
    """the mesh you actually see under the mouse. Wire and bounds displays are looked through"""
    o = v3.region_2d_to_origin_3d(region, rv, xy); d = v3.region_2d_to_vector_3d(region, rv, xy); dg = c.evaluated_depsgraph_get(); space = c.space_data if c.space_data and c.space_data.type == 'VIEW_3D' else None
    for _ in range(64):
        ok, co, n, i, ob, M = c.scene.ray_cast(dg, o, d)
        if not ok: return None, None, o, d
        ob = ob.original
        shown = space is None or ob.visible_in_viewport_get(space) or M != ob.matrix_world                 # local view hides objects that a ray still hits
        if shown and ob.type == 'MESH' and ob.display_type in {'TEXTURED', 'SOLID'}: return ob, M.copy(), o, d
        o = co + d * max(1e-4, co.length * 1e-6)
    return None, None, o, d
def canvas_of(ob):
    n = canvas_node(ob.active_material) or next((k for m in ob.material_slots if (k := canvas_node(m.material))), None); return n, n.image if n else None
def hit_2d(s, region, xy): u, v = region.view2d.region_to_view(*xy); x, y = int(np.floor(u * s.W)), int(np.floor(v * s.H)); return Hit(x, y)
def sym_ok(o): return problem(canvas_of(o)[1]) is None
def sym_session(o):
    """session of this object with its shape looked up; the session keeps looking at the object it was on"""
    n, img = canvas_of(o)
    if problem(img): return None
    s = session.POOL.get(img.name); was = s.ob if s else None
    if s is None: s = attach(img, o, n)
    elif s.st is None: s.use(o)
    elif o.name not in s.geos: s.use(o, False)
    if was is not None and was != o: s.use(was, False)
    return s
def sym_known(o):
    """the same without doing any work"""
    img = canvas_of(o)[1]; return session.POOL.get(img.name) if img else None
class PXS_OT_stroke(bpy.types.Operator):
    """Paint with the chosen tool"""
    bl_idname = 'pixelation_station.stroke'; bl_label = 'Pixel Paint'; bl_options = {'INTERNAL', 'BLOCKING'}
    second: BoolProperty(options={'SKIP_SAVE'}); pick: BoolProperty(options={'SKIP_SAVE'}); more: BoolProperty(options={'SKIP_SAVE'})
    @classmethod
    def poll(cls, c): return c.area and c.area.type in {'VIEW_3D', 'IMAGE_EDITOR'} and c.region and c.region.type == 'WINDOW'
    def find(self, xy):
        """pixel under the mouse. Freehand tools look at whatever object is there, the others stay on the first one"""
        if self.two_d: h = hit_2d(self.s, self.region, xy); h.s = self.s; return h
        if not self.multi:
            h = hit_3d(self.s, self.region, self.rv, xy, self.inv)
            if h: h.s, h.ob = self.s, self.ob
            return h
        ob, M, o, d = see(self.c, self.region, self.rv, xy)
        if ob is not None and self.p.stay and self.t != 'PICK' and ob != self.ob: return None
        s = self.part(ob) if ob else None
        if s is None: return None
        s.use(ob, False); I = M.inverted_safe(); h = s.ray(I @ o, I.to_3x3() @ d, culling())
        if h: h.s, h.ob = s, ob
        return h
    def part(self, ob):
        """session for another object that the stroke runs onto; None if it cannot be painted"""
        if ob.name in self.parts: return self.parts[ob.name]
        n, img = canvas_of(ob); s = None
        if problem(img) is None:
            s = attach(img, ob, n)
            if self.t != 'PICK' and s.st is None:
                s.sel = None
                extra = self.extra(ob, s)
                if not self.color and not extra: s = None
                elif s.begin(*self.how, self.color, extra): s.st['mirror'] = self.mirror
                else: s = None; self.report({'WARNING'}, 'The layer on %s is locked or hidden' % ob.name)
        self.parts[ob.name] = s; return s
    def extra(self, ob, s):
        """roughness, metallic and emission textures of this object, made when they are missing"""
        if self.t == 'ERASER': adopt(s)
        if not self.want: return []
        m = next((k.material for k in ob.material_slots if (n := canvas_node(k.material)) and n.image == s.img), None) if ob else None
        if m is None: L, bad = [], ['Roughness, metallic, emission and normals need the texture of the active object']
        else: L, bad = maps.targets(m, canvas_node(m), self.want)
        if L: adopt(s)
        if bad and not self.told: self.told = True; self.report({'WARNING'}, bad[0])
        return L
    def prepare(self, ob, s):
        """work out where the other side of this object is, before anything is painted on it"""
        if ob is None or ob.name in self.sym or not symmetry.axes(self.p): return
        self.sym[ob.name] = symmetry.tables(self.c, self.p, ob, self.p.stay, sym_session, sym_ok) if s.bvh is not None else []; s.use(ob, False)
        if not self.sym[ob.name] and not self.told: self.told = True; self.report({'INFO'}, 'Nothing on %s matches on the other side of the mirror. Try another Center' % ob.name)
    def mirror(self, s, xs, ys, cols):
        """repeat painted texels on the other side"""
        ob = s.ob if s.bvh is not None else None
        if ob is None:                                                                          # a stamp canvas or a texture without a model: flip the picture
            for k in ((1, 0), (0, 1), (1, 1)):
                if (k[0] and not self.p.mx) or (k[1] and not self.p.my): continue
                s.put(s.W - 1 - xs if k[0] else xs, s.H - 1 - ys if k[1] else ys, -1, cols, True)
            return
        f = ys * s.W + xs
        for o, t in self.sym.get(ob.name, ()):
            q = s if o == ob else self.part(o)
            if q is None or q.st is None: continue
            d, i = t.of(f)
            if len(d): q.put(d % q.W, d // q.W, -1, None if cols is None else cols[i], True)
    def sessions(self):
        out = [self.s]
        for s in self.parts.values():
            if s is not None and s not in out: out.append(s)
        return out
    def paint(self, pts, *how):
        """dab a run of hits, object by object"""
        i = 0
        while i < len(pts):
            j = i
            while j < len(pts) and pts[j].ob == pts[i].ob and pts[j].s is pts[i].s: j += 1
            s = pts[i].s or self.s
            if pts[i].ob is not None: s.use(pts[i].ob, False); self.prepare(pts[i].ob, s)
            s.dab(pts[i:j], *how); i = j
        if self.ob is not None: self.s.use(self.ob, False)
    @staticmethod
    def join(a, b):
        if a.ob != b.ob: return [b]
        q = (b.s).join(a, b)
        for k in q: k.ob, k.s = b.ob, b.s
        return q
    def trace(self, a, b):
        """samples between two mouse positions, so fast strokes and seams have no gaps"""
        n = min(max(int(np.hypot(b[0] - a[0], b[1] - a[1])), 1), 600); return [self.find((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)) for i in range(1, n + 1)]
    def under(self, c, xy):
        """make the mesh under the mouse the active one. Returns why it cannot be painted, if so"""
        ob = see(c, c.region, c.region_data, xy)[0]
        if ob is None or ob == c.active_object and problem(canvas_of(ob)[1]) is None: return
        a = c.active_object
        if P(c).stay and a is not None and a.type == 'MESH' and problem(canvas_of(a)[1]) is None: self.report({'INFO'}, 'Locked to %s. Turn off "Stay on this piece" to paint other objects' % a.name); return
        m = problem(canvas_of(ob)[1])
        if m: return '%s: %s' % (ob.name, m)
        if c.view_layer.objects.get(ob.name) != ob: return '%s: part of a collection instance, paint the original' % ob.name
        for k in c.selected_objects: k.select_set(False)
        ob.select_set(True); c.view_layer.objects.active = ob
    def invoke(self, c, e):
        if self.more and P(c).tool != 'SELECT': return {'PASS_THROUGH'}                            # Shift+drag only means something to Select
        if c.area.type == 'VIEW_3D' and not (self.pick and P(c).stay):
            m = self.under(c, (e.mouse_region_x, e.mouse_region_y))
            if m: self.report({'WARNING'}, m); return {'CANCELLED'}
        s, msg = ensure(c)
        if s is None: self.report({'WARNING'}, msg); return {'CANCELLED'}
        p = P(c); t = 'PICK' if self.pick else p.tool; self.t = t; self.btn = e.type; self.c = c; self.s = s; self.p = p; self.region = c.region; self.two_d = c.area.type == 'IMAGE_EDITOR'; self.ob = None if self.two_d else s.ob; self.rv = c.region_data; self.inv = s.ob.matrix_world.inverted_safe() if s.ob else None; xy = (e.mouse_region_x, e.mouse_region_y); self.parts = {self.ob.name: s} if self.ob else {}; self.multi = not self.two_d and self.ob is not None and (t == 'PICK' or p.stay); h = self.find(xy); self.multi = False; self.start = self.last = xy; self.h0 = self.prev = h
        if t == 'SELECT':
            if h is None: return {'CANCELLED'}
            self.old = (s.sel, s.sel_box) if s.sel is not None else (None, None); self.sel(h); c.window_manager.modal_handler_add(self); return {'RUNNING_MODAL'}
        if h is None and not self.two_d and t not in {'LINE', 'PENCIL', 'ERASER', 'SHADE', 'NORMAL'}: return {'CANCELLED'}
        if t == 'PICK':
            self.multi = not self.two_d; self.do_pick(h); c.window_manager.modal_handler_add(self); return {'RUNNING_MODAL'}
        if s.sel is not None and h and not (0 <= h.x < s.W and 0 <= h.y < s.H and s.sel[h.y, h.x]): s.sel = None; self.report({'INFO'}, 'Selection cleared')     # a click outside the box always paints
        col = rgb8(p.second if self.second else p.main) + [255]
        self.how = (col, t == 'ERASER', p.opacity if t != 'NORMAL' else 1., p.pattern if t != 'STAMP' else 'SOLID', p.lock_alpha and t != 'NORMAL' and (p.stamp_color or not normal_stamp(p)), (-1 if self.second else 1) if t == 'SHADE' else 0, pal_array(p), p.inside)
        lift = round(p.bump * 4 * core.UNIT) * (-1 if self.second else 1); self.want = {k: getattr(p, k) for k, _, _ in maps.KINDS if getattr(p, 'use_' + k)} if t not in {'ERASER', 'SHADE', 'NORMAL'} else {'bump': lift} if t == 'NORMAL' else {}; self.told = False; color = t in {'ERASER', 'SHADE'} or t != 'NORMAL' and (p.use_color or not self.want)
        if normal_stamp(p) and stamps.canvas_here(c) is None:
            a = stamps.turned(p); v = core.luma(a[a[..., 3] > 0]) if a is not None and a[..., 3].any() else np.zeros(1); self.want['bump'] = (lift, p.relief, float(v.min()), float(v.max())); color = p.stamp_color
        self.color = color; extra = self.extra(self.ob or (active_canvas(c)[0] if active_canvas(c)[2] == s.img else None), s)
        if not color and not extra: return {'CANCELLED'}
        self.sym = {}; self.prepare(s.ob, s)
        if not s.begin(*self.how, color, extra): self.report({'WARNING'}, 'This layer is locked or hidden'); return {'CANCELLED'}
        if symmetry.axes(p): s.st['mirror'] = self.mirror
        if t == 'FILL':
            if 0 <= h.x < s.W and 0 <= h.y < s.H:
                s.fill(h, p.fill, p.tol)
            return self.done(c)
        self.multi = not self.two_d and (s.sel is None or p.stay) and t in {'PENCIL', 'ERASER', 'SHADE', 'NORMAL', 'LINE'}                  # with a selection the stroke stays in it
        self.apply(xy, h, True); s.flush(); c.area.tag_redraw(); self.timer = c.window_manager.event_timer_add(.03, window=c.window); c.window_manager.modal_handler_add(self); return {'RUNNING_MODAL'}
    def do_pick(self, h):
        s = h.s if h and h.s else self.s
        if h and 0 <= h.x < s.W and 0 <= h.y < s.H and s.out[h.y, h.x, 3]: setattr(self.p, 'second' if self.second else 'main', s.out[h.y, h.x, :3] / 255)
    def sel(self, h):
        """select the box from the first pixel to this one, on top of what was selected with Shift"""
        s = self.s; a, b = self.h0, h; x0, x1 = sorted((a.x, b.x)); y0, y1 = sorted((a.y, b.y)); m = self.old[0].copy() if self.more and self.old[0] is not None else np.zeros((s.H, s.W), bool); m[max(y0, 0):max(y1 + 1, 0), max(x0, 0):max(x1 + 1, 0)] = True
        if not m.any(): s.sel = None; return
        ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0)); s.sel_box = (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1); s.sel = m
    def again(self):
        for k in self.sessions():
            if k.st: k.reset_stroke()
    def shape(self, h):
        a = self.h0; p = self.p
        if a is None or h is None or a.isl != h.isl: return []
        return (core.rect_pts if self.t == 'RECT' else core.ellipse_pts)(a.x, a.y, h.x, h.y, p.filled)
    def apply(self, xy, h, first=False):
        s, p, t = self.s, self.p, self.t
        if t in {'PENCIL', 'ERASER', 'SHADE', 'NORMAL'}:
            pts = []; last = self.prev if not first else None
            for q in ([h] if first else self.trace(self.last, xy)):
                if q is None: last = None; continue
                if last is not None and (q.x, q.y, q.isl, q.ob) == (last.x, last.y, last.isl, last.ob): continue
                pts += self.join(last, q) if last else [q]; last = q
            self.prev = last; self.paint(pts, p.size, p.shape)
        elif t == 'LINE':
            self.again()
            if self.two_d: pts = [Hit(x, y) for x, y in core.line(self.h0.x, self.h0.y, h.x, h.y)]
            else:
                pts = []; last = self.h0
                if last: pts.append(last)
                for q in self.trace(self.start, xy):
                    if q is None: last = None; continue
                    pts += self.join(last, q) if last else [q]; last = q
                if self.h0 and h and all(q.isl == h.isl and q.ob == h.ob for q in [self.h0] + pts) and h.ob == self.ob: pts = [Hit(x, y, h.isl, h.tri, h.co if i else self.h0.co) for i, (x, y) in enumerate(core.line(self.h0.x, self.h0.y, h.x, h.y))]
            for q in pts: q.ob, q.s = q.ob or self.ob, q.s or self.s
            self.paint(pts, p.size, p.shape)
        elif t in {'RECT', 'ELLIPSE'}:
            if h is None or self.h0 is None or h.isl != self.h0.isl: return
            self.again(); q = self.shape(h); o = core.brush(p.size if not p.filled else 1, p.shape); a = np.array(q).reshape(-1, 2); a = (a[:, None] + o[None]).reshape(-1, 2); s.put(a[:, 0], a[:, 1], h.isl)
        elif t == 'STAMP':
            if h is None: return
            self.again(); a = stamps.turned(p)
            if a is None: return
            ys, xs = np.nonzero(a[..., 3]); s.put(xs + h.x - a.shape[1] // 2, ys + h.y - a.shape[0] // 2, h.isl, a[ys, xs])
    def modal(self, c, e):
        try: return self.event(c, e)
        except Exception:                                                                       # never leave a half finished stroke or a running timer behind
            ERR.append(traceback.format_exc()); del ERR[:-5]
            try: self.drop()
            finally: self.untime(c)
            self.report({'ERROR'}, 'The stroke was cancelled: ' + ERR[-1].strip().splitlines()[-1]); return {'CANCELLED'}
    def event(self, c, e):
        s = self.s
        if session.S is not s or any(k.img is None for k in self.sessions()) or self.t not in {'PICK', 'SELECT'} and s.st is None: self.drop(); self.untime(c); return {'CANCELLED'}
        if e.type == 'TIMER':
            if any([k.dirty and (k.flush() or True) for k in self.sessions()]): redraw()
            return {'RUNNING_MODAL'}
        if e.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            xy = (e.mouse_x - self.region.x, e.mouse_y - self.region.y); h = self.find(xy)
            if self.t == 'PICK': self.do_pick(h)
            elif self.t == 'SELECT':
                if h: self.sel(h)
            else:
                self.apply(xy, h)
                for k in self.sessions(): k.flush()
            self.last = xy; redraw(); return {'RUNNING_MODAL'}
        if e.type == self.btn and e.value == 'RELEASE':
            if self.t in {'PICK', 'SELECT'}:
                if self.t == 'SELECT' and self.start == self.last and not self.more: s.sel = None            # a click deselects, Shift+click adds one pixel
                redraw(); return {'FINISHED'}
            return self.done(c)
        if e.type == 'ESC' and e.value == 'PRESS':
            self.drop()
            if self.t == 'SELECT':
                s.sel = self.old[0]
                if s.sel is not None: s.sel_box = self.old[1]
            self.untime(c); redraw(); return {'CANCELLED'}
        return {'RUNNING_MODAL'}
    def drop(self):
        for k in self.sessions():
            if k.st:
                if k.img: k.reset_stroke()
                k.st = None; k.flush(True)
    timer = None
    def untime(self, c):
        if self.timer: c.window_manager.event_timer_remove(self.timer); self.timer = None
    def done(self, c):
        self.untime(c)
        if session.end_all(self.sessions()): push(c)
        redraw(); return {'FINISHED'}

# ---------------------------------------------------------------- one undo history for every object
PUSH = [0.]
def mark(c):
    """write down in the scene how far the history goes. Blender's undo turns this number back, and sync() follows it"""
    p = P(c); p.step = session.LOG[-1]['n'] if session.LOG else 0
def push(c):
    """make the stroke a normal Blender undo step, so Ctrl+Z works with every tool"""
    mark(c)
    if PUSH[0] > .2 and bpy.data.is_dirty: return                                             # huge scene: do not slow down painting; Ctrl+Z in this tool still works
    t = time.perf_counter()
    try: bpy.ops.ed.undo_push(message='Pixelation Station stroke'); session.LOG[-1]['pushed'] = True
    except RuntimeError: pass
    PUSH[0] = time.perf_counter() - t
def step(c, again=False):
    """undo or redo the newest stroke, whatever object it is on"""
    session.settle(); A, B = (session.REDO, session.LOG) if again else (session.LOG, session.REDO)
    while A:
        g = A.pop(); names = []
        for n in g['names']:
            s = session.POOL.get(n)
            if s is None: continue
            r = s.redo(g['n']) if again else s.undo(g['n'])
            if r == 'GEO': n = geo_step(c, s, again); r = True
            if r: names.append(n)
        if names: B.append(dict(g, names=names)); return True
    return False
def sync(c, again):
    """after Blender's own undo or redo: bring the strokes to the same point in time"""
    n = P(c).step; L, R = session.LOG, session.REDO
    if again:
        while R and R[-1]['n'] <= n and R[-1]['pushed'] and step(c, True): pass
    else:
        while L and L[-1]['n'] > n and L[-1]['pushed'] and step(c): pass

# ---------------------------------------------------------------- small operators
class Base:
    bl_options = {'INTERNAL'}
    def need(self, c):
        s, m = ensure(c)
        if s is None: self.report({'WARNING'}, m)
        return s
class PXS_OT_tool(Base, bpy.types.Operator):
    """Switch tool"""
    bl_idname = 'pixelation_station.set_tool'; bl_label = 'Pixelation Station Tool'; tool: StringProperty()
    def execute(self, c): P(c).tool = self.tool; redraw(); return {'FINISHED'}
class PXS_OT_undo(Base, bpy.types.Operator):
    """Undo or redo the last stroke"""
    bl_idname = 'pixelation_station.undo'; bl_label = 'Undo Stroke'; again: BoolProperty()
    def invoke(self, c, e):
        if step(c, self.again): mark(c); redraw(); return {'FINISHED'}
        return {'PASS_THROUGH'}                                                               # no strokes left: let Blender undo what came before
    def execute(self, c):
        if step(c, self.again): mark(c); redraw(); return {'FINISHED'}
        self.report({'INFO'}, 'Nothing to redo' if self.again else 'No more strokes to undo'); return {'CANCELLED'}
class PXS_OT_size(Base, bpy.types.Operator):
    """Change brush size"""
    bl_idname = 'pixelation_station.size'; bl_label = 'Brush Size'; by: IntProperty()
    def execute(self, c): p = P(c); p.size += self.by; redraw(); return {'FINISHED'}
class PXS_OT_swap(Base, bpy.types.Operator):
    """Swap main and second color"""
    bl_idname = 'pixelation_station.swap'; bl_label = 'Swap Colors'
    def execute(self, c): p = P(c); a, b = p.main[:], p.second[:]; p.main, p.second = b, a; redraw(); return {'FINISHED'}
class PXS_OT_swatch(Base, bpy.types.Operator):
    """Click: main color. Shift+click: second color. Ctrl+click: remove from the palette"""
    bl_idname = 'pixelation_station.swatch'; bl_label = 'Palette Color'; i: IntProperty()
    def invoke(self, c, e):
        p = P(c)
        if not 0 <= self.i < len(p.palette): return {'CANCELLED'}
        if e.ctrl: remove_color(p, self.i)
        elif e.shift: p.second = p.palette[self.i].color
        else: p.main = p.palette[self.i].color; p.swatch = self.i
        redraw(); return {'FINISHED'}
class PXS_OT_palette(Base, bpy.types.Operator):
    """Change the palette"""
    bl_idname = 'pixelation_station.palette'; bl_label = 'Palette'; do: StringProperty()
    @classmethod
    def description(cls, c, pr): return {'ADD': 'Add the main color', 'DEL': 'Remove the main color from the palette. What you painted with it stays. Ctrl+click on any color removes it too', 'IMAGE': 'Take the most used colors from this texture', 'TRUCK': 'Teal, off-white, dark steel, rust, hazard yellow and red ramps', 'GREYS': 'Ten greys', 'CLEAR': 'Empty the palette'}.get(pr.do, '')
    def execute(self, c):
        p = P(c)
        if self.do == 'ADD':
            p.palette.add().color = p.main; n = len(p.palette) - 1
            if GONE[0] and GONE[0][1] == rgb8(p.main) and GONE[0][0] < n: p.palette.move(n, GONE[0][0]); n = GONE[0][0]
            p.swatch = n; GONE[0] = None
        elif self.do == 'DEL':
            i = chosen(p)
            if i < 0: self.report({'INFO'}, 'Click a color in the palette first'); return {'CANCELLED'}
            remove_color(p, i)
        elif self.do == 'CLEAR': p.palette.clear()
        elif self.do == 'IMAGE':
            s = self.need(c)
            if s: set_palette(p, core.palette_from(s.out))
        else: set_palette(p, core.parse_palette(TRUCK if self.do == 'TRUCK' else GREYS))
        redraw(); return {'FINISHED'}
class PXS_OT_load(bpy.types.Operator, ImportHelper):
    """Load a palette: .hex, .gpl, .pal or .txt, or a PNG"""
    bl_idname = 'pixelation_station.load_palette'; bl_label = 'Load Palette'; filter_glob: StringProperty(default='*.hex;*.gpl;*.pal;*.txt;*.png', options={'HIDDEN'})
    def execute(self, c):
        try:
            if self.filepath.lower().endswith('.png'): im = bpy.data.images.load(self.filepath); a = core.palette_from(session.read(im), 256); bpy.data.images.remove(im)
            else:
                with open(self.filepath, encoding='utf-8', errors='ignore') as f: a = core.parse_palette(f.read())
        except (OSError, RuntimeError) as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        if not len(a): self.report({'WARNING'}, 'No colors found in that file'); return {'CANCELLED'}
        set_palette(P(c), a[:256]); return {'FINISHED'}
class PXS_OT_save_pal(bpy.types.Operator, ExportHelper):
    """Save the palette as .hex, which Aseprite and most pixel tools can open"""
    bl_idname = 'pixelation_station.save_palette'; bl_label = 'Save Palette'; filename_ext = '.hex'
    def execute(self, c):
        try:
            with open(self.filepath, 'w') as f: f.write('\n'.join('%02x%02x%02x' % tuple(q) for q in pal_array(P(c))) + '\n')
        except OSError as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        return {'FINISHED'}
class PXS_OT_clip(Base, bpy.types.Operator):
    """Copy, clear or deselect the selected pixels"""
    bl_idname = 'pixelation_station.clip'; bl_label = 'Selection'; do: StringProperty()
    def execute(self, c):
        s = session.S
        if s is None or s.sel is None: self.report({'INFO'}, 'Drag a box with the Select tool first'); return {'CANCELLED'}
        if self.do in {'COPY', 'CUT'}: session.CLIP[0] = s.sel_pixels(s.cur); P(c).stamp_id = 'COPY'; P(c).rot = 0; P(c).flip = False
        if self.do in {'CUT', 'CLEAR'}:
            if not s.begin([0, 0, 0, 0], True, keep_inside=False): self.report({'WARNING'}, 'This layer is locked or hidden'); return {'CANCELLED'}
            ys, xs = np.nonzero(s.sel); s.put(xs, ys)
            if session.end_all([s]): push(c)
        if self.do in {'COPY', 'CUT'}: P(c).tool = 'STAMP'; s.sel = None
        if self.do == 'NONE': s.sel = None
        redraw(); return {'FINISHED'}
class PXS_OT_layer(Base, bpy.types.Operator):
    """Change the layers"""
    bl_idname = 'pixelation_station.layer'; bl_label = 'Layer'; do: StringProperty()
    @classmethod
    def description(cls, c, pr): return {'ADD': 'New empty layer above', 'DEL': 'Delete this layer', 'UP': 'Move up', 'DOWN': 'Move down', 'COPY': 'Duplicate this layer', 'MERGE': 'Merge into the layer below'}.get(pr.do, '')
    def execute(self, c):
        s = self.need(c)
        if s is None: return {'CANCELLED'}
        q = s.img.pixelation_station; L = q.layers; i = min(max(q.active, 0), len(L) - 1); d = self.do; adopt(s); s.absorb(); before = s.state(); session.QUIET[0] = True
        try: r = self.change(s, q, L, i, d)
        finally: session.QUIET[0] = False
        if r is None: return {'CANCELLED'}
        s.touch_all(); s.flush(True); s.log_layers(before); push(c); redraw(); return {'FINISHED'}
    def change(self, s, q, L, i, d):
        if d in {'ADD', 'COPY'}:
            src = L[i]; n, v, o, m, uid = src.name, src.visible, src.opacity, src.mode, src.uid; it = s.new_item(q, 'Layer %d' % (len(L) + 1) if d == 'ADD' else n + ' copy')
            if d == 'COPY': it.visible, it.opacity, it.mode = v, o, m
            s.data[it.uid] = s.data[uid].copy() if d == 'COPY' else np.zeros((s.H, s.W, 4), np.uint8); s.mdata[it.uid] = {n: a.copy() for n, a in s.mdata.get(uid, {}).items()} if d == 'COPY' else {}; s.root = {n: (*r, it.uid) if d == 'COPY' and uid in r else r for n, r in s.root.items()}; L.move(len(L) - 1, i + 1); q.active = i + 1
        elif d == 'DEL':
            if len(L) < 2: self.report({'INFO'}, 'The last layer stays'); return
            s.data.pop(L[i].uid, None); s.mdata.pop(L[i].uid, None); s.drop_store(L[i]); L.remove(i); q.active = max(i - 1, 0)
        elif d == 'UP' and i < len(L) - 1: L.move(i, i + 1); q.active = i + 1
        elif d == 'DOWN' and i > 0: L.move(i, i - 1); q.active = i - 1
        elif d == 'MERGE' and i > 0:
            a, b = L[i - 1], L[i]
            if b.visible:                                                                      # bake both opacities so the picture does not change
                s.data[a.uid] = core.composite([(s.data[a.uid], a.visible, a.opacity, 'NORMAL'), (s.data[b.uid], True, b.opacity, b.mode)], (0, 0, s.W, s.H)); s.merge_maps(a.uid, a.visible, a.opacity, b.uid, b.opacity); a.opacity = 1.; a.visible = True
            s.data.pop(b.uid); s.mdata.pop(b.uid, None); s.drop_store(b); L.remove(i); q.active = i - 1
        else: return
        return True
def hang(m, im):
    """show this texture as the color of a material"""
    nt = m.node_tree; b = maps.shader(m); t = nt.nodes.new('ShaderNodeTexImage'); t.image = im; t.interpolation = 'Closest'; t.location = (b.location.x - 330, b.location.y); nt.links.new(t.outputs[0], b.inputs['Base Color']); nt.nodes.active = t
def plain(name, im):
    """a new sharp-pixel material"""
    m = bpy.data.materials.new(name)
    if m.node_tree is None: m.use_nodes = True
    hang(m, im); maps.shader(m).inputs['Roughness'].default_value = .8; return m
class PXS_OT_setup(bpy.types.Operator):
    """Make pixel-aligned UVs, a new texture and a sharp-pixel material for this object. With several objects selected, all of them share one texture"""
    bl_idname = 'pixelation_station.setup'; bl_label = 'Quick Setup'; bl_options = {'REGISTER', 'UNDO'}
    fit: EnumProperty(name='Pixel size', default='WHOLE', items=[('WHOLE', 'Fit whole pixels', 'Stretch every piece a little so its edges end on whole pixels. Clean edges, but the pixel size varies, most on small pieces'), ('EXACT', 'Exact size', 'Every pixel has exactly the size you typed. The edges of a piece can cut through a pixel')])
    follow: BoolProperty(name='Follow the faces', default=False, description='Pixels run along the rows of four-sided faces. Best for rings, tubes, balls and other shapes made of neat rows')
    density: FloatProperty(name='Pixels per meter', default=12, min=.5, max=1024); uvs: BoolProperty(name='Make new pixel-aligned UVs', default=True); angle: FloatProperty(name='Flat area angle', default=2, min=0, max=60, description='Faces within this many degrees share one piece'); size: EnumProperty(name='Texture size', items=[(str(k), str(k) + ' px', '') for k in (32, 64, 128, 256, 512, 1024)], default='128'); color: FloatVectorProperty(name='Base color', subtype='COLOR_GAMMA', size=3, min=0, max=1, default=(.6, .61, .62))
    @classmethod
    def poll(cls, c): return c.active_object and c.active_object.type == 'MESH' and c.mode == 'OBJECT' and not c.active_object.data.library
    def invoke(self, c, e):
        me = c.active_object.data; self.has = bool(me.uv_layers) and canvas_node(c.active_object.active_material) is not None; self.uvs = not self.has; G = group(c); self.count = sum(map(len, G)); self.follow = all(unwrap.regular(g[0].data) for g in G) if G else False; return c.window_manager.invoke_props_dialog(self, width=320)
    def draw(self, c):
        l = self.layout; l.use_property_split = True; l.prop(self, 'uvs')
        if self.uvs:
            l.prop(self, 'density'); l.prop(self, 'follow')
            if not self.follow: l.prop(self, 'fit'); l.prop(self, 'angle', text='Flat angle (degrees)')
        else: l.prop(self, 'size')
        l.prop(self, 'color'); b = l.box(); n = getattr(self, 'count', 1)
        if n > 1: b.label(text='%d selected objects go onto one texture.' % n, icon='UV')
        if self.uvs and any(o.data.uv_layers for g in group(c) for o in g): b.label(text='This replaces the current UVs.', icon='ERROR')
        b.label(text='A new material is added. The old texture is not changed.')
    def execute(self, c):
        ob = c.active_object; close()
        if not len(ob.data.polygons): self.report({'ERROR'}, 'This object has no faces'); return {'CANCELLED'}
        every = [o for g in group(c) for o in g]; obs = list({o.data: o for o in reversed(every)}.values())[::-1]; bare = next((o for o in every if not o.data.uv_layers.active), None)
        if not self.uvs and bare: self.report({'ERROR'}, 'This object has no UVs yet' if bare == ob else '%s has no UVs yet' % bare.name); return {'CANCELLED'}
        if self.uvs:
            one = lambda o: (lambda m: unwrap.round_unwrap(o, self.density, m[0], not m[1], follow=True))(unwrap.middle(o)) if self.follow else unwrap.pixel_unwrap(o, self.density, self.angle, snap=self.fit == 'WHOLE'); r = unwrap.together(obs, one) if len(obs) > 1 else one(ob)
            if r is None: self.report({'ERROR'}, 'Needs a texture over 4096 px: lower the pixels per meter'); return {'CANCELLED'}
            W, H, n = r; msg = '%d pieces on a %d x %d texture' % (n, W, H)
        else: W = H = int(self.size); msg = 'New %d px texture' % W
        im = bpy.data.images.new('T_%s_BC' % ob.name, W, H, alpha=True); a = np.empty((H, W, 4), np.uint8); a[:] = rgb8(self.color) + [255]; session.write(im, a); im.pack(); session.POOL.pop(im.name, None)
        if len(every) > 1: msg = '%d objects: ' % len(every) + msg
        if self.uvs: wish(every if len(every) > 1 else ob, im, [self.density, self.angle, self.fit, 'GRID' if self.follow else 'FLAT'])
        m = plain('M_%s' % ob.name, im)
        if self.uvs or not len(ob.material_slots):
            for o in obs: o.data.materials.clear() if self.uvs or not len(o.material_slots) else None
        for o in every:
            if len(o.material_slots) == 0: o.data.materials.append(m)
            else: o.material_slots[o.active_material_index].material = m
        self.report({'INFO'}, msg); redraw(); return {'FINISHED'}
# ---------------------------------------------------------------- UVs
def found(coll, name, u):
    """the thing with this name, or the same thing under the name it has now"""
    i = coll.get(name); return i if i is not None and session.ident(i) == u else next((k for k in coll if session.ident(k) == u), i)
def geo_state(obs, img):
    return dict(ids={o.name: session.ident(o) for o in obs}, mids={o.name: [session.ident(k.material) if k.material else 0 for k in o.material_slots] for o in obs}, iid=session.ident(img), uv={o.name: unwrap.get_uv(o.data) for o in obs}, mats={o.name: [k.material.name if k.material else '' for k in o.material_slots] for o in obs}, img=img.name)
def show_image(old, new):
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'IMAGE_EDITOR' and a.spaces.active.image == old: a.spaces.active.image = new
def geo_step(c, s, again):
    """undo or redo a UV change. Its strokes live with the texture it belonged to. Returns the name of that texture"""
    e = (s.redo_stack if again else s.undo_stack).pop(); d = e[2] if again else e[1]; was = s.img; obs = []
    for n, a in d['uv'].items():
        ob = found(bpy.data.objects, n, d['ids'][n])
        if ob and ob.data.uv_layers.active and len(ob.data.loops) * 2 == len(a): unwrap.set_uv(ob.data, a); obs.append(ob)
        for i, m in enumerate(d['mats'].get(n, []) if ob else []):
            if i < len(ob.material_slots) and (m == '' or found(bpy.data.materials, m, d['mids'][n][i])): ob.material_slots[i].material = found(bpy.data.materials, m, d['mids'][n][i]) if m else None
    new = found(bpy.data.images, d['img'], d['iid'])
    if new is None: return s.img_name
    if was and new != was: show_image(was, new)
    q = attach(new, next((o for o in obs if canvas_of(o)[1] == new), None)); (q.undo_stack if again else q.redo_stack).append(e); k = q.unsaved; q.touch_all(); q.flush(True); q.unsaved = k
    if session.S is s and q is not s: session.S = q
    edges(); return q.img_name
def log_geo(c, s, was, now): s.undo_stack.append(('#geo', was, now, None, session.number())); s.redo_stack.clear(); session.note(s); session.LOG[-1]['pushed'] = True; mark(c)       # the operator itself is a Blender undo step
def edges():
    """pieces came or went on a texture: painted relief ends at other edges now"""
    for q in session.POOL.values():
        if q.seg is None or q.img is None or q.st is not None or not any(canvas_of(o)[1] == q.img for o in bpy.data.objects if o.type == 'MESH' and o.users_scene): continue
        q.segment()
        for n in q.mbase: q.compose(n)
        q.flush_maps()
def fresh(c):
    """session for the current UVs, with the padding around every piece brought up to date"""
    s, m = ensure(c)
    if s and s.bvh: s.touch_all(); k = s.unsaved; s.flush(True); s.unsaved = k
    edges()
    redraw(); return s
def wish(ob, img, new=None):
    """the unwrap settings that made this texture: [pixels per meter, angle, fit, pieces], or None. ob: one object, or a list of all that were unwrapped together"""
    if new is not None: img['pixelation_station_unwrap'] = json.dumps([[o.name for o in ob] if isinstance(ob, list) else ob.name, *[round(v, 4) if isinstance(v, float) else v for v in new]]); return
    try: k = json.loads(img.get('pixelation_station_unwrap', '')); return k[1:] if (ob.name in k[0] if isinstance(k[0], list) else k[0] == ob.name) and len(k) in (5, 6, 7) else None
    except (ValueError, TypeError): return None
def group(c):
    """the active mesh and the other selected ones. Linked duplicates that look the same go together: [[object, its duplicates]]"""
    L = {}
    for o in dict.fromkeys((c.active_object, *c.selected_objects)):
        if o and o.type == 'MESH' and not o.library and not o.data.library and len(o.data.polygons): L.setdefault((o.data, tuple(k.material for k in o.material_slots)), []).append(o)
    return list(L.values())
def seamless(me):
    """closed and without a single marked seam: cannot be laid flat"""
    if any(e.use_seam for e in me.edges): return False
    n = {}
    for p in me.polygons:
        for k in p.edge_keys: n[k] = n.get(k, 0) + 1
    return all(v > 1 for v in n.values())
class UVOp:
    bl_options = {'REGISTER', 'UNDO'}
    @classmethod
    def poll(cls, c): return c.active_object and c.active_object.type == 'MESH' and c.mode in {'OBJECT', 'EDIT_MESH'} and not c.active_object.data.library and not (session.S and session.S.st)
    def execute(self, c):
        ed = c.mode == 'EDIT_MESH'
        if ed: bpy.ops.object.mode_set(mode='OBJECT')
        try: return self.run(c, ed)
        finally:
            if ed: bpy.ops.object.mode_set(mode='EDIT')
class PXS_OT_snap(UVOp, bpy.types.Operator):
    """Line the UVs up with the texture's pixels, so painted pixels match the edges of the model. In Edit Mode only the selected faces move"""
    bl_idname = 'pixelation_station.snap_uvs'; bl_label = 'Snap UVs to Grid'
    how: EnumProperty(name='Snap', items=[('CORNER', 'Every corner', 'Each UV corner goes to the nearest pixel corner. Best for panels and boxes'), ('PIECE', 'Whole pieces', 'Each piece moves and fits as one block and keeps its shape. Best for round or bent parts')])
    def run(self, c, ed):
        todo = [o for o in {c.active_object, *c.selected_objects} if o.type == 'MESH' and o.data.uv_layers.active]; seen = set(); L = []
        for o in todo:
            img = next((k.image for m in o.material_slots if (k := canvas_node(m.material))), None)
            if o == c.active_object: img = active_canvas(c)[2] or img
            if img and img.size[0] and o.data not in seen: seen.add(o.data); L.append((o, *img.size))
        if c.active_object not in [k[0] for k in L]: self.report({'ERROR'}, 'This object needs UVs and a texture first: use Pixel Unwrap'); return {'CANCELLED'}
        s, m = ensure(c); img = s.img if s else active_canvas(c)[2]; was = geo_state([k[0] for k in L], img); a = b = stay = 0; tot = 0
        for o, W, H in L:
            only = None
            if ed: only = np.empty(len(o.data.polygons), bool); o.data.polygons.foreach_get('select', only)
            if only is not None and not only.any(): continue
            n = len(o.data.loops); tot += n; a += unwrap.on_grid(o.data, W, H) * n; stay += unwrap.snap(o.data, W, H, self.how == 'PIECE', only); b += unwrap.on_grid(o.data, W, H) * n
        if not tot: self.report({'WARNING'}, 'Select the faces to snap first'); return {'CANCELLED'}
        s = fresh(c)
        if s: log_geo(c, s, was, geo_state([k[0] for k in L], img))
        self.report({'INFO'}, 'UV corners on the grid: %d%% before, %d%% now' % (a / tot * 100, b / tot * 100) + ('. %d stayed because their faces are too thin' % stay if stay else '')); return {'FINISHED'}
def switched(p, c):
    if p.auto and p.how != 'FLAT' and p.middle == 'NONE': p.auto = False; p.middle = 'LINE'
class PXS_OT_unwrap(UVOp, bpy.types.Operator):
    """Unwrap this object onto the pixel grid. Your painting can move along to the new UVs. With several objects selected, all of them go onto one texture"""
    bl_idname = 'pixelation_station.unwrap'; bl_label = 'Pixel Unwrap'
    how: EnumProperty(name='Pieces', items=[('FLAT', 'Flat areas', 'Every flat area becomes a straight piece. Marked seams also split pieces'), ('SEAMS', 'My seams', 'Cut only along the seams you marked. Good for round parts'), ('GRID', 'Follow the faces', 'Pixels run along the rows of four-sided faces, straight around rings, tubes and balls. Marked seams are not used')], update=switched)
    fit: EnumProperty(name='Pixel size', default='WHOLE', items=[('WHOLE', 'Fit whole pixels', 'Stretch every piece a little so its edges end on whole pixels. Clean edges, but the pixel size varies, most on small pieces'), ('EXACT', 'Exact size', 'Every pixel has exactly the size you typed. The edges of a piece can cut through a pixel')])
    middle: EnumProperty(name='Middle', items=[('LINE', 'Between two pixels', 'The middle of the model runs exactly between two pixels, and both sides get the same grid, mirrored. Best for symmetric painting'), ('PIXEL', 'Through a pixel', 'One column of pixels sits exactly on the middle of the model, for a one pixel wide line down the center'), ('NONE', 'Off', 'Pieces line up by their outer edge only')])
    density: FloatProperty(name='Pixels per meter', default=12, min=.5, max=1024); angle: FloatProperty(name='Flat area angle', default=15, min=0, max=60, description='Faces within this many degrees share one piece')
    paint: EnumProperty(name='Painting', items=[('KEEP', 'Move it to the new UVs', 'Makes a new texture and material with your painting, layers and the other maps in their new places. The old ones stay in the file'), ('LEAVE', 'Leave the texture alone', 'Only the UVs change, so what is painted will not line up any more')])
    auto: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    corners: BoolProperty(name='Snap every corner too', default=False, description='Also round the corners inside each piece. Slightly bends slanted and round shapes')
    def invoke(self, c, e):
        G = group(c); self.count = sum(map(len, G)) if len(G) > 1 and G[0][0] == c.active_object else 1; ob, n, img = active_canvas(c)
        if self.count > 1 and (img is None or not ob.data.uv_layers.active): ob, img = next(((g[0], i) for g in G if (i := canvas_of(g[0])[1]) and g[0].data.uv_layers.active), (ob, None))      # start from one that has a texture
        if img is None or not ob.data.uv_layers.active:
            if c.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
            return bpy.ops.pixelation_station.setup('INVOKE_DEFAULT')
        k = unwrap.density_of(ob, *img.size); self.now = k; w = wish(ob, img); self.density = w[0] if w else round(k, 1) if k > .5 else 12
        if w: self.fit = w[2]; self.angle = w[1]
        if w and len(w) > 4: self.middle = w[4]
        flat = not w or w[3] == 'FLAT'; self.auto = flat and (not w or len(w) < 6)              # Off to begin with: flat areas that are painted already keep every pixel
        if self.auto: self.middle = 'NONE'
        self.neat = all(unwrap.regular(g[0].data) for g in G) if self.count > 1 else unwrap.regular(ob.data)
        if self.neat and (not w or w[3] != 'SEAMS'): self.how = 'GRID'
        elif self.how == 'GRID' and not self.neat: self.how = 'SEAMS' if w and w[3] == 'SEAMS' else 'FLAT'
        if self.auto and self.how != 'FLAT': self.middle = 'LINE'
        return c.window_manager.invoke_props_dialog(self, width=340)
    def draw(self, c):
        l = self.layout; l.use_property_split = True; l.prop(self, 'how'); l.prop(self, 'density')
        if self.how != 'GRID': l.prop(self, 'fit')
        if self.how == 'FLAT': l.prop(self, 'angle', text='Flat angle (degrees)')
        l.prop(self, 'middle')
        q = l.row(); q.active = (self.fit == 'WHOLE' or self.how == 'GRID') and self.middle != 'PIXEL'; q.prop(self, 'corners'); l.prop(self, 'paint'); b = l.box(); n = getattr(self, 'count', 1)
        if n > 1: b.label(text='%d selected objects go onto one texture.' % n, icon='UV')
        if getattr(self, 'neat', 0) and self.how != 'GRID': b.label(text='This model has neat rows: try Follow the faces.', icon='INFO')
        if getattr(self, 'now', 0): b.label(text='Now: %.1f pixels per meter (typical)' % self.now)
        if self.paint == 'KEEP': b.label(text='Makes a new texture. The old one stays in the file.')
        else: b.label(text='What is painted will not line up any more.', icon='ERROR')
    def mid(self): return self.middle != 'NONE' and (self.how != 'FLAT' or self.properties.is_property_set('middle'))
    def one(self, ob, img, size, keep):
        """unwrap one object. img: its texture, or None. Returns (width, height, pieces) or None, and what went wrong with the middle: NONE, BENT or nothing"""
        me = ob.data; whole = self.fit == 'WHOLE' or self.how == 'GRID'; same = False; w, h = img.size if img else (0, 0); mid = self.mid(); mir, part = unwrap.middle(ob) if mid else (None, False); half = .5 if self.middle == 'PIXEL' else 0.
        if img:                                                                                 # nothing new asked for: keep every painted pixel. Otherwise the size that was typed counts
            q = wish(ob, img); k = unwrap.density_of(ob, w, h); same = [round(v, 4) if isinstance(v, float) else v for v in q[:4]] == [round(self.density, 4), round(self.angle, 4), self.fit, self.how] if q else whole and (abs(self.density - round(k, 1)) < 1e-3 or abs(self.density - k) < .004 * k)
            if same and mir and self.how == 'FLAT': a, b = unwrap.on_middle(ob, w, h, mir, half); same = a == b or bool(q and len(q) > 5 and q[4] == self.middle)
        r = unwrap.round_unwrap(ob, self.density, mir, not part, size=size, snap=whole, half=half, follow=self.how == 'GRID') if self.how != 'FLAT' else unwrap.pixel_unwrap(ob, self.density, self.angle, size=size, like=(w, h) if keep and img else None, snap=whole, reuse=same, mir=mir, half=half)
        if r is None: return None, ''
        if self.corners and whole and not (mir and half): unwrap.snap(me, *r[:2])
        a, b = unwrap.on_middle(ob, *r[:2], mir, half) if mir else (0, 0); return r, 'NONE' if mid and not mir else 'BENT' if b and a < b * .5 else ''
    def many(self, c, G):
        """all selected objects on one texture"""
        obs = [g[0] for g in G]; every = [o for g in G for o in g]; keep = self.paint == 'KEEP'; img = next((i for o in obs if (i := canvas_of(o)[1]) and o.data.uv_layers.active), None); no = lambda m: (self.report({'ERROR'}, m), {'CANCELLED'})[1]
        if img is None: return no('No texture here yet: use Quick Setup')
        for o in obs:
            if self.how == 'SEAMS' and seamless(o.data): return no('%s has no seams yet: select it and click Auto Seams, or use Edge > Mark Seam in Edit Mode' % o.name)
            for i in {n.image for k in o.material_slots if (n := canvas_node(k.material))} if keep else (img,):
                if problem(i): return no('%s: %s' % (o.name, problem(i)))
        S = {}; made = []; bare = []; copies = []; seen = set(); bent = {}
        for o in obs:
            for k in o.material_slots if keep else ():
                n = canvas_node(k.material)
                if n and n.image not in S: S[n.image] = attach(n.image, o); S[n.image].flush(True)
        if not keep: S[img] = attach(img, next(o for o in obs if canvas_of(o)[1] == img)); S[img].flush(True)
        for g in G:                                                                             # linked duplicates with other materials need UVs of their own
            if g[0].data in seen:
                d = g[0].data; n = d.copy(); copies.append((g, d, n))
                for o in g: o.data = n
            seen.add(g[0].data)
        for o in obs:
            if not o.data.uv_layers.active: o.data.uv_layers.new(name='UVMap'); unwrap.set_uv(o.data, np.zeros(len(o.data.loops) * 2)); made.append(o)
            if keep and not len(o.material_slots): o.data.materials.append(None); bare.append(o)
        was = geo_state(every, img)
        def one(o): r, bent[o] = self.one(o, None if o in made else canvas_of(o)[1], None, keep); return r
        r = None
        try: r = unwrap.together(obs, one, None if keep else tuple(img.size))
        finally:
            if r is None:                                                                       # leave everything as it was
                for o in made: o.data.uv_layers.remove(o.data.uv_layers.active)
                for o in bare: o.data.materials.pop()
                for g, d, n in copies:
                    for o in g: o.data = d
                    bpy.data.meshes.remove(n)
        if r is None: return no('Together these %d objects need a texture over 4096 px: lower the pixels per meter' % len(obs) if keep else 'These %d objects do not fit this texture together: lower the pixels per meter, or choose to move the painting' % len(obs))
        W, H, n = r; new = img; msg = '%d objects on one %d x %d texture, %d pieces, %.1f pixels per meter' % (len(every), W, H, n, unwrap.density_of(obs[0], W, H))
        for k, t in (('NONE', 'No middle found on %s'), ('BENT', 'The middle is bent or slanted on %s')):
            L = [o.name for o in obs if bent[o] == k]
            if L: msg += '. ' + t % (', '.join(L[:3]) + (' and %d more' % (len(L) - 3) if len(L) > 3 else ''))
        if keep:
            close(); new, more = carry_all(G, was['uv'], W, H, S, img); msg += more
            for i in S: show_image(i, new)
        wish(every, new, [self.density, self.angle, self.fit, self.how, self.middle if self.mid() else 'NONE', 1]); s = fresh(c)
        if s is None or s.img != new: s = attach(new, next(o for o in every if canvas_of(o)[1] == new))
        log_geo(c, s, was, geo_state(every, new)); s.unsaved |= keep; self.report({'INFO'}, msg); return {'FINISHED'}
    def run(self, c, ed):
        G = group(c)
        if len(G) > 1 and G[0][0] == c.active_object: return self.many(c, G)
        ob, node, img = active_canvas(c); me = ob.data
        if img is None or not me.uv_layers.active: self.report({'ERROR'}, 'No texture here yet: use Quick Setup'); return {'CANCELLED'}
        if self.how == 'SEAMS' and seamless(me): self.report({'ERROR'}, 'Mark some seams first: click Auto Seams, or use Edge > Mark Seam in Edit Mode'); return {'CANCELLED'}
        s, m = ensure(c)
        if s is None: self.report({'ERROR'}, m); return {'CANCELLED'}
        s.flush(True); keep = self.paint == 'KEEP'; was = geo_state([ob], img); old = was['uv'][ob.name]; w, h = img.size; mid = self.mid()
        r, bent = self.one(ob, img, None if keep else (w, h), keep)
        if r is None: unwrap.set_uv(me, old); self.report({'ERROR'}, 'Needs a texture over 4096 px: lower the pixels per meter' if keep else 'Does not fit this texture: lower the pixels per meter, or choose to move the painting'); return {'CANCELLED'}
        W, H, n = r
        msg = '%.1f pixels per meter, %d pieces on a %d x %d texture' % (unwrap.density_of(ob, W, H), n, W, H) + {'NONE': '. No middle found: the two sides of this model differ', 'BENT': '. The middle is bent or slanted in most places, so it could not sit on the grid there'}.get(bent, ''); new = img
        if keep:
            layers = [({k: getattr(i, k) for k in ('name', 'visible', 'opacity', 'mode', 'locked')}, s.data[i.uid]) for i in img.pixelation_station.layers]; active = img.pixelation_station.active; close(); new, more = carry(ob, img, old, W, H, layers, active, s); show_image(img, new); msg += more
        wish(ob, new, [self.density, self.angle, self.fit, self.how, self.middle if mid else 'NONE', 1]); s = fresh(c)
        if s: log_geo(c, s, was, geo_state([ob], new)); s.unsaved |= keep
        self.report({'INFO'}, msg); return {'FINISHED'}
class PXS_OT_seams(UVOp, bpy.types.Operator):
    """Mark good seams for round and odd shapes: few cuts, kept away from the front, the same on both sides. In Edit Mode only the selected faces are used"""
    bl_idname = 'pixelation_station.auto_seams'; bl_label = 'Auto Seams'
    goal: EnumProperty(name='Aim for', default='BALANCED', items=[('EVEN', 'Even pixels', 'More cuts, pixels stay closest to the same size'), ('BALANCED', 'Balanced', 'Few cuts and little stretching. Good for most models'), ('LONG', 'Long lines', 'As few cuts as possible. Pixels stretch and shrink more')])
    front: BoolProperty(name='Keep the front clean', default=True, description='Put cuts on the sides and back where possible. The front is the side you see with numpad 1')
    corners: BoolProperty(name='Cut sharp corners', default=False, description='Always cut where faces meet at 80 degrees or more, like the corners of a box')
    keep: BoolProperty(name='Keep my seams', default=False, description='Seams you marked yourself stay, and new ones are added to them')
    def invoke(self, c, e): return c.window_manager.invoke_props_dialog(self, width=320)
    def draw(self, c):
        l = self.layout; l.use_property_split = True; l.prop(self, 'goal'); l.prop(self, 'front'); l.prop(self, 'corners'); l.prop(self, 'keep'); b = l.box()
        if c.mode == 'EDIT_MESH': b.label(text='Only the selected faces.')
        b.label(text='Only marks seams. Your painting stays as it is.'); b.label(text='Then use Pixel Unwrap with Pieces: My seams.')
    def run(self, c, ed):
        ob = c.active_object; me = ob.data; n = len(me.polygons); only = None
        if not n: self.report({'ERROR'}, 'This object has no faces'); return {'CANCELLED'}
        if ed:
            only = np.empty(n, bool); me.polygons.foreach_get('select', only)
            if not only.any(): self.report({'WARNING'}, 'Select some faces first'); return {'CANCELLED'}
        k = int(only.sum()) if ed else n
        if k > 20000: self.report({'ERROR'}, 'Too many faces (%d). Auto Seams works up to 20000; select a part in Edit Mode' % k); return {'CANCELLED'}
        c.window.cursor_set('WAIT') if c.window else None
        try: P, cut = seams.auto(ob, {'EVEN': 1.07, 'BALANCED': 1.15, 'LONG': 1.5}[self.goal], only, self.keep, self.front, math.radians(80) if self.corners else math.pi)
        finally: c.window.cursor_set('DEFAULT') if c.window else None
        neat = not ed and unwrap.regular(me)
        try: c.window_manager.operator_properties_last('pixelation_station.unwrap').how = 'GRID' if neat else 'SEAMS'       # what the next Pixel Unwrap starts with
        except Exception: pass
        redraw(); self.report({'INFO'}, '%d pieces. Next: Pixel Unwrap with Pieces set to %s' % (len(P), 'Follow the faces. This model has neat rows, so that looks smoother than seams' if neat else 'My seams')); return {'FINISHED'}
class PXS_OT_flow(UVOp, bpy.types.Operator):
    """Make pixels run straight across dents and folds. Bent areas become one connected piece on the texture, flat pieces stay as they are. In Edit Mode only the selected faces are used"""
    bl_idname = 'pixelation_station.line_up'; bl_label = 'Line Up Pixels'
    angle: FloatProperty(name='Connect folds up to', default=60, min=5, max=89, description='Faces that meet at a sharper angle than this stay separate, like the corners of a box. Raise it to run pixels around sharper folds')
    def invoke(self, c, e): return c.window_manager.invoke_props_dialog(self, width=340)
    def draw(self, c):
        l = self.layout; l.use_property_split = True; l.prop(self, 'angle', text='Connect up to (degrees)'); b = l.box(); b.label(text='Only the selected faces.' if c.mode == 'EDIT_MESH' else 'All bent areas of this object.'); b.label(text='Your painting moves along to a new texture. The old one stays.'); b.label(text='Dents may need a touch-up where pieces used to end.')
    def run(self, c, ed):
        ob, node, img = active_canvas(c); me = ob.data
        if img is None or not me.uv_layers.active: self.report({'ERROR'}, 'No texture here yet: use Quick Setup'); return {'CANCELLED'}
        only = None
        if ed:
            only = np.empty(len(me.polygons), bool); me.polygons.foreach_get('select', only)
            if not only.any(): self.report({'WARNING'}, 'Select the bent faces first'); return {'CANCELLED'}
        s, m = ensure(c)
        if s is None: self.report({'ERROR'}, m); return {'CANCELLED'}
        s.flush(True); was = geo_state([ob], img); old = was['uv'][ob.name]; w, h = img.size; q = wish(ob, img); k = q[0] if q else unwrap.density_of(ob, w, h); r = unwrap.flow(ob, k, self.angle, (w, h), only=only)
        if r is None: unwrap.set_uv(me, old); self.report({'INFO'}, 'These faces already line up' + ('' if ed else '. For sharper folds, raise the angle')); return {'CANCELLED'}
        W, H, n, cnt = r; layers = [({q: getattr(i, q) for q in ('name', 'visible', 'opacity', 'mode', 'locked')}, s.data[i.uid]) for i in img.pixelation_station.layers]; active = img.pixelation_station.active; close(); new, more = carry(ob, img, old, W, H, layers, active, s); show_image(img, new); wish(ob, new, [k, q[1] if q else 15., 'WHOLE', 'FLOW']); s = fresh(c)
        if s: log_geo(c, s, was, geo_state([ob], new)); s.unsaved = True
        self.report({'INFO'}, '%d faces lined up on a %d x %d texture%s' % (cnt, W, H, more)); return {'FINISHED'}
class Same:
    """stands in for unwrap.Mover when nothing has to move: every pixel stays where it is, also the ones this object does not use"""
    def move(self, a, W, H, mats, fill, normal=False): return a.copy()
def bumpy(mats):
    """images that these materials use as normal maps"""
    out = set()
    for m in mats:
        for n in (m.node_tree.nodes if m and m.node_tree else ()):
            if n.type != 'TEX_IMAGE': continue
            todo = [l.to_node for o in n.outputs for l in o.links]; seen = set()
            while todo:
                k = todo.pop()
                if k.name in seen: continue
                seen.add(k.name)
                if k.type == 'NORMAL_MAP': out.add(n.image)
                elif not k.type.startswith('BSDF'): todo += [l.to_node for o in k.outputs for l in o.links]
    return out
def fresh_name(n, pool, tag):
    n = re.sub(r'\.\d{3}$', '', n); b, x = os.path.splitext(n); b, x = (b, x) if x.lower() in {'.png', '.tga', '.jpg', '.tif', '.bmp'} else (n, ''); b = re.sub(r'_%s(_\d+)?$' % tag, '', b) + '_' + tag; k = b + x; i = 2
    while k in pool: k = '%s_%d%s' % (b, i, x); i += 1
    return k
def carry(ob, canvas, old, W, H, layers, active, s, tag='unwrapped'):
    """copies of the object's materials and textures, rearranged to fit its new UVs. Without old UVs they are exact copies"""
    uids = [i.uid for i in canvas.pixelation_station.layers]; mv = unwrap.Mover(ob.data, old) if old is not None else Same(); w, h = canvas.size; use = {}; mats = {}; bad = 0; slots = [k.material for k in ob.material_slots]
    for i, m in enumerate(slots):
        for n in (m.node_tree.nodes if m and m.node_tree else ()):
            if n.type == 'TEX_IMAGE' and n.image: use.setdefault(n.image, set()).add(i)
            bad += n.type == 'GROUP' and any(k.type == 'TEX_IMAGE' for k in (n.node_tree.nodes if n.node_tree else ()))
    bumps = bumpy(slots)
    new = {}; name = lambda n, pool: fresh_name(n, pool, tag)
    for im, ids in use.items():
        if im.source == 'TILED' or im.is_float or not im.size[0]: bad += 1; continue
        w2, h2 = max(1, round(W * im.size[0] / w)), max(1, round(H * im.size[1] / h))
        if max(w2, h2) > 8192: bad += 1; continue
        a = session.read(im); fill = (128, 128, 255, 255) if im in bumps else [int(v) for v in np.median(a.reshape(-1, 4), 0)]; k = bpy.data.images.new(name(im.name, bpy.data.images), w2, h2, alpha=True); k.colorspace_settings.name = im.colorspace_settings.name; k.alpha_mode = im.alpha_mode; session.write(k, mv.move(a, w2, h2, ids, fill, im in bumps)); k.pack(); k.pixelation_station.painted = im.pixelation_station.painted; new[im] = k
    k = new[canvas]; ids = use[canvas]; session.POOL.pop(k.name, None)
    if len(layers) > 1 or s.mbase or any(not q['visible'] or q['opacity'] < 1 for q, _ in layers):
        p = k.pixelation_station
        for q, d in layers:
            it = session.Session.new_item(p, q['name']); st = bpy.data.images.new('.pp_' + it.uid, W, H, alpha=True); st.use_fake_user = True; it.store = st.name; it.ref = st; session.write(st, mv.move(d, W, H, ids, (0, 0, 0, 0) if len(p.layers) > 1 else usual(session.read(canvas)))); st.pack(); session.QUIET[0] = True; it.opacity, it.visible, it.locked, it.mode = q['opacity'], q['visible'], q['locked'], q['mode']; session.QUIET[0] = False
        p.active = active; p.check = session.checksum(session.read(k)); z = {}
        for n, a in s.mbase.items():
            im = bpy.data.images.get(n)
            if im not in new: continue
            m2 = new[im]; w2, h2 = m2.size; z['b|' + m2.name] = mv.move(a, w2, h2, use[im], (128, 128, 255, 255) if im in bumps else [int(v) for v in np.median(a.reshape(-1, 4), 0)], im in bumps)
            if n in s.dx: z['d|' + m2.name] = np.zeros(1)
            z['r|' + m2.name] = np.array([uids.index(u) for u in s.root[n] if u in uids], np.int32)
            if n in s.neutral: z['u|' + m2.name] = np.array(s.neutral[n], np.uint8)
            if s.relief(n): z['n|' + m2.name] = np.zeros(1)
            for j, q in enumerate(uids):
                d = s.mdata.get(q, {}).get(n)
                if d is not None and d.ndim == 2:
                    if d.any(): u = (d.astype(np.int32) + 32768).astype(np.uint16); v = mv.move(np.dstack([u >> 8, u & 255, u * 0, u * 0]).astype(np.uint8), w2, h2, use[im], (128, 0, 0, 0)).astype(np.int32); z['l|%d|%s' % (j, m2.name)] = (v[..., 0] * 256 + v[..., 1] - 32768).astype(np.int16)
                elif d is not None and d[..., 3:].any(): v, c = [mv.move(np.dstack([x, np.full(x.shape[:2], 255, np.uint8)]), w2, h2, use[im], (0, 0, 0, 0))[..., :3] for x in (d[..., :3], d[..., 3:])]; z['l|%d|%s' % (j, m2.name)] = np.dstack([v, c])
        if z: k['pixelation_station_maps'] = session.pack(z); session.link_maps(k, [q[2:] for q in z if q[:2] == 'b|'])
    for i, m in enumerate(slots):
        if not m or not m.node_tree or not any(n.type == 'TEX_IMAGE' and n.image in new for n in m.node_tree.nodes): continue
        if m not in mats:
            m.use_fake_user |= old is not None; c = mats[m] = m.copy(); c.use_fake_user = False; c.name = name(m.name, bpy.data.materials)
            for n in c.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image in new: n.image = new[n.image]
        ob.material_slots[i].material = mats[m]
    if old is None: return k, '. %d textures copied' % len(new) + ('. %d could not be copied and stay shared' % bad if bad else '')
    return k, '. %d textures moved along' % len(new) + ('. %d could not be moved' % bad if bad else '')

def usual(a): return [int(v) for v in np.median(a.reshape(-1, 4), 0)]
def carry_all(G, olds, W, H, S, canvas):
    """like carry(), for several objects with textures of their own: everything goes to its new place on one color texture. G: from group(), olds: {object name: UVs before},
    S: {color texture: its session}. The other maps keep a texture per material, arranged the same way. Objects without a texture start with the plain color of their material"""
    META = ('name', 'visible', 'opacity', 'mode', 'locked'); BASE = dict(name='Base', visible=True, opacity=1., mode='NORMAL', locked=False); units = []; stack = []; flat = {}; bad = 0; clear = np.zeros((1, 1, 4), np.uint8)
    def join(src, L):
        """add the layers of one texture. Layers with the same name and settings become one, and the order of each texture stays"""
        out = []; at = -1
        for meta, _ in L:
            j = next((j for j in range(at + 1, len(stack)) if stack[j]['meta'] == meta), None); out.append(None if j is None else stack[j]); at = at if j is None else j
        for i in range(len(L) - 1, -1, -1):                                                     # the others go right below the next one of this texture, or on top
            if out[i] is None: k = next((j for j, q in enumerate(stack) if i + 1 < len(L) and q is out[i + 1]), len(stack)); out[i] = dict(meta=L[i][0], data={}); stack.insert(k, out[i])
            out[i]['data'][src] = L[i][1]
        return out
    lay = {}                                                                                    # {texture: [its layers in the stack]}
    for im in sorted(S, key=lambda i: i != canvas): lay[im] = join(im, [({k: getattr(i, k) for k in META}, S[im].data[i.uid]) for i in im.pixelation_station.layers])
    for g in G:                                                                                 # a unit: the faces of one object that show the same color texture
        ob = g[0]; mv = unwrap.Mover(ob.data, olds[ob.name]); mv.mi = np.clip(mv.mi, 0, len(ob.material_slots) - 1); by = {}
        for i, k in enumerate(ob.material_slots):
            n = canvas_node(k.material); src = n.image if n else None
            if src is None:
                b = maps.shader(k.material); v = b.inputs['Base Color'].default_value if b else k.material.diffuse_color if k.material else None
                src = tuple(int(round(min(max(12.92 * x if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055, 0), 1) * 255)) for x in v[:3]) if v else (153, 156, 158)
                if src not in flat: flat[src] = np.array([[[*src, 255]]], np.uint8); lay[src] = join(src, [(dict(BASE), flat[src])])
            by.setdefault(src, set()).add(i)
        units += [(mv, src, ids, ob) for src, ids in by.items()]
    mats = {k.material for g in G for k in g[0].material_slots if k.material}; bumps = bumpy(mats); use = {}; ratio = {}; new = {}
    for m in mats: bad += sum(n.type == 'GROUP' and any(k.type == 'TEX_IMAGE' for k in (n.node_tree.nodes if n.node_tree else ())) for n in (m.node_tree.nodes if m.node_tree else ()))
    for mv, src, ids, ob in units:
        for i in ids if src in S else ():
            for n in ob.material_slots[i].material.node_tree.nodes:
                if n.type != 'TEX_IMAGE' or not n.image or n.image == src: continue
                q = use.setdefault(n.image, []); u = next((u for u in q if u[0] is mv and u[1] == src), None); r = [n.image.size[k] / src.size[k] for k in (0, 1)]; ratio[n.image] = [max(x) for x in zip(ratio.get(n.image, r), r)]
                if u: u[2].add(i)
                else: q.append((mv, src, {i}))
    def image(im, w, h, a): k = bpy.data.images.new(fresh_name(im.name, bpy.data.images, 'unwrapped'), w, h, alpha=True); k.colorspace_settings.name = im.colorspace_settings.name; k.alpha_mode = im.alpha_mode; session.write(k, a); k.pack(); session.POOL.pop(k.name, None); return k
    pix = {**{im: session.read(im) for im in S}, **flat}; new_canvas = image(canvas, W, H, unwrap.paste([(mv, pix[src], ids) for mv, src, ids, _ in units], W, H, usual(pix[canvas]))); new_canvas.pixelation_station.painted = any(i.pixelation_station.painted for i in S)
    for im, parts in use.items():
        w2, h2 = [max(1, round(s * r)) for s, r in zip((W, H), ratio[im])]
        if im.source == 'TILED' or im.is_float or not im.size[0] or max(w2, h2) > 8192: bad += 1; continue
        a = session.read(im); new[im] = image(im, w2, h2, unwrap.paste([(mv, a, ids) for mv, _, ids in parts], w2, h2, (128, 128, 255, 255) if im in bumps else usual(a), im in bumps)); new[im].pixelation_station.painted = im.pixelation_station.painted
    if len(stack) > 1 or any(s.mbase for s in S.values()) or any(not q['meta']['visible'] or q['meta']['opacity'] < 1 for q in stack):
        p = new_canvas.pixelation_station; z = {}
        for j, q in enumerate(stack):
            it = session.Session.new_item(p, q['meta']['name']); st = bpy.data.images.new('.pp_' + it.uid, W, H, alpha=True); st.use_fake_user = True; it.store = st.name; it.ref = st
            session.write(st, unwrap.paste([(mv, q['data'].get(src, clear), ids) for mv, src, ids, _ in units], W, H, usual(pix[canvas]) if j == 0 else (0, 0, 0, 0))); st.pack(); session.QUIET[0] = True
            for k in META[1:]: setattr(it, k, q['meta'][k])
            session.QUIET[0] = False
        place = lambda im, uid: next(j for j, q in enumerate(stack) if q is lay[im][[i.uid for i in im.pixelation_station.layers].index(uid)])
        p.active = place(canvas, S[canvas].item().uid); p.check = session.checksum(session.read(new_canvas))
        for im, m2 in new.items():
            n = im.name; own = list(dict.fromkeys(src for _, src, _ in use[im] if n in S[src].mbase)); w2, h2 = m2.size
            if not own: continue
            a = session.read(im); base = {src: S[src].mbase[n] if src in own else a for _, src, _ in use[im]}; high = any(S[i].relief(n) for i in own)
            z['b|' + m2.name] = unwrap.paste([(mv, base[src], ids) for mv, src, ids in use[im]], w2, h2, (128, 128, 255, 255) if im in bumps else usual(base[own[0]]), im in bumps)
            z['r|' + m2.name] = np.array(sorted({place(i, u) for i in own for u in S[i].root[n] if u in {k.uid for k in i.pixelation_station.layers}}), np.int32)
            if any(n in S[i].dx for i in own): z['d|' + m2.name] = np.zeros(1)
            c = next((S[i].neutral[n] for i in own if n in S[i].neutral), None)
            if c is not None: z['u|' + m2.name] = np.array(c, np.uint8)
            if high: z['n|' + m2.name] = np.zeros(1)
            data = {}                                                                          # {layer in the stack: {texture: what is painted in this map}}
            for i in own:
                for k in i.pixelation_station.layers:
                    d = S[i].mdata.get(k.uid, {}).get(n)
                    if d is not None and (d.ndim == 2) == high and session.used(d): data.setdefault(place(i, k.uid), {})[i] = d
            for j, D in data.items():
                if high:
                    f = lambda d: np.dstack([d >> 8, d & 255, d * 0, d * 0]).astype(np.uint8); none = np.array([[[128, 0, 0, 0]]], np.uint8); D = {i: f((d.astype(np.int32) + 32768).astype(np.uint16)) for i, d in D.items()}
                    v = unwrap.paste([(mv, D.get(src, none), ids) for mv, src, ids in use[im]], w2, h2, (128, 0, 0, 0)).astype(np.int32); z['l|%d|%s' % (j, m2.name)] = (v[..., 0] * 256 + v[..., 1] - 32768).astype(np.int16)
                else: z['l|%d|%s' % (j, m2.name)] = np.dstack([unwrap.paste([(mv, np.dstack([D[src][..., o:o + 3], np.full(D[src].shape[:2], 255, np.uint8)]) if src in D else clear, ids) for mv, src, ids in use[im]], w2, h2, (0, 0, 0, 0))[..., :3] for o in (0, 3)])
        if z: new_canvas['pixelation_station_maps'] = session.pack(z); session.link_maps(new_canvas, [q[2:] for q in z if q[:2] == 'b|'])
    done = {}
    def dressed(m):
        """the same material with the new textures"""
        if m not in done:
            n = canvas_node(m)
            if n is None and maps.shader(m) is None: done[m] = done[None] if None in done else plain('M_%s' % G[0][0].name, new_canvas); done.setdefault(None, done[m]); return done[m]
            src = n.image if n else None; m.use_fake_user = True; c = done[m] = m.copy(); c.use_fake_user = False; c.name = fresh_name(m.name, bpy.data.materials, 'unwrapped')
            for k in c.node_tree.nodes:
                if k.type == 'TEX_IMAGE' and k.image: k.image = new_canvas if k.image == src else new.get(k.image, k.image)
            if n is None: hang(c, new_canvas)
            else: canvas_node(c).interpolation = 'Closest'
        return done[m]
    for g in G:
        want = [dressed(k.material) for k in g[0].material_slots]
        for o in g:
            for k, m in zip(o.material_slots, want): k.material = m
    return new_canvas, ('. %d textures moved along' % (len(S) + len(new))) + ('. %d could not be moved' % bad if bad else '')

def sharers(ob, img):
    """the other objects that show the same color texture"""
    if ob is None or img is None or ob.type != 'MESH': return []
    ms = {k.material for k in ob.material_slots if k.material}
    if ob.data.users < 2 and all(m.users < 2 for m in ms) and img.users < 2: return []             # the usual case: nothing to look for
    return [o for o in bpy.data.objects if o.type == 'MESH' and o != ob and o.users_scene and canvas_of(o)[1] == img]
class PXS_OT_separate(UVOp, bpy.types.Operator):
    """Give this object its own copy of the texture, with all layers, roughness, metallic, emission and normals. The other objects keep the one they have"""
    bl_idname = 'pixelation_station.separate'; bl_label = 'Separate Texture'
    def run(self, c, ed):
        ob, node, img = active_canvas(c)
        if img is None: self.report({'ERROR'}, 'No texture here yet: use Quick Setup'); return {'CANCELLED'}
        L = sharers(ob, img)
        if not L: self.report({'INFO'}, 'This object already has its own texture'); return {'CANCELLED'}
        s, m = ensure(c)
        if s is None: self.report({'ERROR'}, m); return {'CANCELLED'}
        s.flush(True); was = geo_state([ob], img); w, h = img.size; own = img.get('pixelation_station_unwrap')
        if ob.data.users > 1: ob.data = ob.data.copy()                                             # a linked duplicate: its materials hang on the shared mesh
        layers = [({k: getattr(i, k) for k in ('name', 'visible', 'opacity', 'mode', 'locked')}, s.data[i.uid]) for i in img.pixelation_station.layers]; active = img.pixelation_station.active; close(); new, more = carry(ob, img, None, w, h, layers, active, s, 'copy'); show_image(img, new)
        try: k = json.loads(own or ''); wish(ob, new, k[1:])
        except (ValueError, TypeError): pass
        s = fresh(c)
        if s: log_geo(c, s, was, geo_state([ob], new)); s.unsaved = True
        self.report({'INFO'}, '%s now has its own texture: %s%s' % (ob.name, new.name, more)); return {'FINISHED'}

class PXS_OT_save(bpy.types.Operator, ExportHelper):
    """Write the finished texture to a PNG. Shift+click to choose a different file"""
    bl_idname = 'pixelation_station.save_png'; bl_label = 'Save PNG'; filename_ext = '.png'; filter_glob: StringProperty(default='*.png', options={'HIDDEN'}); others: BoolProperty(name='Also save the painted maps', default=True, description='Roughness, metallic, emission and normal textures that you painted, into the same folder')
    def painted(self, s): return [i for i in maps.used_by(s.ob, s.img, canvas_node) if i.pixelation_station.painted] if s and s.img and s.ob else []
    def draw(self, c):
        L = self.painted(session.S)
        if L:
            b = self.layout.box(); b.prop(self, 'others')
            for i in L: b.label(text=self.file(i))
    @staticmethod
    def file(i): return bpy.path.clean_name(os.path.splitext(i.name)[0]) + '.png'
    def invoke(self, c, e):
        s, m = ensure(c)
        if s is None: self.report({'WARNING'}, m); return {'CANCELLED'}
        k = s.img.pixelation_station.export_path
        if k and not e.shift: self.filepath = bpy.path.abspath(k); return self.execute(c)
        self.filepath = bpy.path.clean_name(os.path.splitext(s.img.name)[0]) + '.png'; return ExportHelper.invoke(self, c, e)
    def execute(self, c):
        s = session.S
        if s is None: return {'CANCELLED'}
        s.flush(True)
        try: write_png(self.filepath, s.out)
        except OSError as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        s.img.pixelation_station.export_path = self.filepath; s.unsaved = False; done = [os.path.basename(self.filepath)]
        for i in self.painted(s) if self.others else ():
            f = os.path.join(os.path.dirname(self.filepath), self.file(i))
            if os.path.normcase(f) == os.path.normcase(self.filepath): continue
            try: write_png(f, session.read(i), i.colorspace_settings.name == 'sRGB'); done.append(os.path.basename(f))
            except OSError as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        self.report({'INFO'}, 'Saved ' + ', '.join(done)); return {'FINISHED'}
def write_png(path, a, srgb=True):
    """exact pixels, no color conversion"""
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f: f.write(core.png(a, srgb))
    try: os.replace(tmp, path)
    except OSError:
        os.remove(tmp); raise
class PXS_OT_flat(Base, bpy.types.Operator):
    """Show the texture without lighting, so colors look exactly as painted. Click again to go back"""
    bl_idname = 'pixelation_station.flat_view'; bl_label = 'Flat View'
    def execute(self, c):
        for a in c.screen.areas:
            if a.type == 'VIEW_3D':
                h = a.spaces.active.shading
                if clay(h): unclay(h, a.as_pointer()); h.type = 'MATERIAL'
                if h.type == 'SOLID' and h.light == 'FLAT' and h.color_type == 'TEXTURE': h.light = 'STUDIO'; h.color_type = 'MATERIAL'; h.type = 'MATERIAL'
                else: h.type = 'SOLID'; h.light = 'FLAT'; h.color_type = 'TEXTURE'
        ob, n, im = active_canvas(c)
        if n: n.id_data.nodes.active = n
        return {'FINISHED'}
SEEN = {}                                                                                    # how each view looked before Show Normals
def clay(h): return h.type == 'MATERIAL' and h.render_pass == 'DIFFUSE_LIGHT'
def unclay(h, key):
    """back to how this view looked before"""
    was = SEEN.pop(key, None); h.render_pass = 'COMBINED'
    if was:
        for k, v in was['light'].items(): setattr(h, k, v)
        h.type = was['type']
class PXS_OT_stamp_normals(Base, bpy.types.Operator):
    """Switch to the Stamp tool and let it raise or press in the normal map in the shape of your stamp"""
    bl_idname = 'pixelation_station.stamp_normals'; bl_label = 'Use a Stamp'
    def execute(self, c): p = P(c); p.tool = 'STAMP'; p.use_bump = True; p.stamp_color = False; redraw(); return {'FINISHED'}
class PXS_OT_see(Base, bpy.types.Operator):
    """Show the model in plain grey, so you see exactly what the normal map does. Click again to go back"""
    bl_idname = 'pixelation_station.see_normals'; bl_label = 'Show Normals'
    def execute(self, c):
        L = [a for a in c.screen.areas if a.type == 'VIEW_3D']; me = c.area if c.area in L else L[0] if L else None
        if me is None: return {'CANCELLED'}
        on = not clay(me.spaces.active.shading)
        for a in L:
            h = a.spaces.active.shading; key = a.as_pointer()
            if clay(h):
                if not on: unclay(h, key)
                continue
            if not on: continue
            kind = h.type; h.type = 'MATERIAL'; SEEN[key] = dict(type=kind, light={k: getattr(h, k) for k in ('studio_light', 'studiolight_rotate_z', 'studiolight_intensity', 'use_scene_lights', 'use_scene_world')})
            h.use_scene_lights = h.use_scene_world = False
            try: h.studio_light = 'city.exr'
            except TypeError: pass                                                              # light files were removed from this Blender
            h.studiolight_rotate_z = 0; h.studiolight_intensity = .4; h.render_pass = 'DIFFUSE_LIGHT'
        redraw(); return {'FINISHED'}
class PXS_OT_start(bpy.types.Operator):
    """Turn on the Pixelation Station tool"""
    bl_idname = 'pixelation_station.start'; bl_label = 'Start Painting'
    def execute(self, c):
        two = c.area.type == 'IMAGE_EDITOR'
        if not two and c.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
        s, m = ensure(c)
        if s is None: self.report({'WARNING'}, m); return {'CANCELLED'}
        if two and c.space_data.image is None: c.space_data.image = s.img
        bpy.ops.wm.tool_set_by_id(name=TOOL_2D if two else TOOL_3D); redraw(); return {'FINISHED'}

# ---------------------------------------------------------------- toolbar tools
def kmi(op, key, props=(), **mod): return (op, dict(type=key, value='PRESS', **mod), {'properties': list(props)} if props else None)
KEYMAP = tuple([kmi('pixelation_station.stroke', 'LEFTMOUSE', [('pick', True)], alt=True), kmi('pixelation_station.stroke', 'LEFTMOUSE', [('more', True)], shift=True), kmi('pixelation_station.stroke', 'LEFTMOUSE'), kmi('pixelation_station.stroke', 'RIGHTMOUSE', [('second', True)]), kmi('pixelation_station.swap', 'X'), kmi('pixelation_station.size', 'LEFT_BRACKET', [('by', -1)]), kmi('pixelation_station.size', 'RIGHT_BRACKET', [('by', 1)]),
    kmi('pixelation_station.undo', 'Z', [('again', False)], ctrl=True), kmi('pixelation_station.undo', 'Z', [('again', True)], ctrl=True, shift=True), kmi('pixelation_station.undo', 'Y', [('again', True)], ctrl=True), kmi('pixelation_station.clip', 'C', [('do', 'COPY')], ctrl=True), kmi('pixelation_station.clip', 'X', [('do', 'CUT')], ctrl=True), kmi('pixelation_station.clip', 'D', [('do', 'NONE')], ctrl=True), kmi('pixelation_station.clip', 'DEL', [('do', 'CLEAR')])]
    + [kmi('pixelation_station.set_tool', k, [('tool', t)]) for t, k in KEYS.items()])
def outline(pts, col, w=1.5):
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR'); sh.uniform_float('viewportSize', gpu.state.viewport_get()[2:]); sh.uniform_float('lineWidth', w); sh.uniform_float('color', col); L = []
    for a, b in zip(pts, pts[1:] + pts[:1]): L += [(*a[:2], 0.), (*b[:2], 0.)]
    batch_for_shader(sh, 'LINES', {'pos': L}).draw(sh)
WAKE = []
def wake():
    """get an object ready while the mouse is over it, so its outline shows and the first stroke starts at once"""
    try:
        ob = bpy.data.objects.get(WAKE[0]) if WAKE else None; WAKE.clear()
        if ob and bpy.context.mode == 'OBJECT' and not any(s.st for s in session.POOL.values()):
            n, img = canvas_of(ob); s = session.POOL.get(img.name); was = s.ob if s else None; s = attach(img, ob)
            if was and s is session.S: s.use(was, False)
            redraw()
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
SYM_WAKE = []
def sym_wake():
    """work out the other side while the mouse rests on an object, so the first stroke starts at once"""
    try:
        ob = bpy.data.objects.get(SYM_WAKE[0]) if SYM_WAKE else None; SYM_WAKE.clear()
        if ob and bpy.context.mode == 'OBJECT' and not any(s.st for s in session.POOL.values()): symmetry.tables(bpy.context, P(bpy.context), ob, P(bpy.context).stay, sym_session, sym_ok); redraw()
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
def lines(pts, col, w):
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR'); sh.uniform_float('viewportSize', gpu.state.viewport_get()[2:]); sh.uniform_float('lineWidth', w); sh.uniform_float('color', col); batch_for_shader(sh, 'LINES', {'pos': pts}).draw(sh)
def sym_preview(c, s, ob, h, stamp, n, two):
    """show what the brush or stamp will do on the other side"""
    p = P(c); r = c.region
    if not symmetry.axes(p) or p.tool in {'PICK', 'SELECT', 'FILL'} or ob is None or h is None or any(k.st for k in session.POOL.values()): return
    T_ = symmetry.tables(c, p, ob, p.stay, sym_known, sym_ok, True)
    if T_ is None:
        if s.W * s.H <= 1 << 20: SYM_WAKE[:] = [ob.name]; bpy.app.timers.is_registered(sym_wake) or bpy.app.timers.register(sym_wake, first_interval=.05)
        return
    if stamp is not None: k, w = stamp.shape[:2]; oy, ox = np.nonzero(stamp[..., 3]); x, y = h.x - w // 2 + ox, h.y - k // 2 + oy; col = stamp[oy, ox]
    else: o = core.brush(n if isinstance(n, int) else 1, p.shape); x, y = h.x + o[:, 0], h.y + o[:, 1]; col = None
    g = s.geos[ob.name][1]; k = (x >= 0) & (y >= 0) & (x < s.W) & (y < s.H); x, y = x[k], y[k]; col = None if col is None else col[k]
    if p.inside and not two and g['owner'] is not None and 0 <= h.x < s.W and 0 <= h.y < s.H and h.isl >= 0 and g['owner'][h.y, h.x] == h.isl: k = g['owner'][y, x] == h.isl; x, y = x[k], y[k]; col = None if col is None else col[k]
    f = y * s.W + x; gpu.state.blend_set('ALPHA')
    for q, t in T_:
        z = sym_known(q); d, i = t.of(f)
        if not len(d) or two and z is not s: continue
        d, j = np.unique(d, return_index=True); i = i[j]
        if two:
            at = lambda v: np.array([r.view2d.view_to_region(a / s.W, b / s.H, clip=False) for a, b in v], float).reshape(-1, 2) + (r.x, r.y); m = np.zeros((s.H + 2, s.W + 2), bool); X, Y = d % s.W, d // s.W; m[Y + 1, X + 1] = True; L = []
            for dx, dy, a, b in ((-1, 0, (0, 0), (0, 1)), (1, 0, (1, 0), (1, 1)), (0, -1, (0, 0), (1, 0)), (0, 1, (0, 1), (1, 1))): e = ~m[Y + 1 + dy, X + 1 + dx]; u = np.stack([X[e], Y[e]], 1); L.append(np.stack([u + a, u + b], 1))
            E = at(np.concatenate(L).reshape(-1, 2)); front = np.ones(len(E) // 2, bool)
        else:
            G = z.geos[q.name][1]; M = q.matrix_world; rv = c.region_data; PM = np.array(rv.perspective_matrix @ M); V = rv.view_matrix.inverted(); inv = M.inverted_safe(); eye = np.array(inv @ V.translation); back = np.array(inv.to_3x3() @ V.col[2].to_3d())
            def screen(v): v = v.reshape(-1, 3); w = v @ PM[:3, :3].T + PM[:3, 3]; e = v @ PM[3, :3] + PM[3, 3]; ok = e > 1e-6; e = np.where(ok, e, 1); return np.stack([(w[:, 0] / e * .5 + .5) * r.width + r.x, (w[:, 1] / e * .5 + .5) * r.height + r.y], 1), ok
            looks = lambda v, i: ((G['N'][i] * ((eye - v) if rv.is_perspective else back)).sum(1) > 0) == (M.determinant() > 0)
            if col is not None and len(d) <= 16384:
                v, i3 = symmetry.quads(z, q.name, d); e = looks(v[:, 0], i3); S2, ok = screen(v[e]); S2 = S2.reshape(-1, 4, 2); ok = ok.reshape(-1, 4).all(1) & (S2[..., 0] > r.x).all(1) & (S2[..., 0] < r.x + r.width).all(1) & (S2[..., 1] > r.y).all(1) & (S2[..., 1] < r.y + r.height).all(1)
                if ok.any(): cc = col[i][e][ok].astype(np.float32) / 255; cc[:, 3] *= p.opacity * .8; sh = gpu.shader.from_builtin('FLAT_COLOR'); batch_for_shader(sh, 'TRIS', {'pos': S2[ok][:, (0, 1, 2, 0, 2, 3)].reshape(-1, 2).astype(np.float32), 'color': np.repeat(cc, 6, 0)}).draw(sh)
            v, i3 = symmetry.edges(z, q.name, d); front = looks(v[:, 0], i3); E, ok = screen(v); ok = ok.reshape(-1, 2).all(1); E = E.reshape(-1, 2, 2)[ok].reshape(-1, 2); front = front[ok]
        E = E.reshape(-1, 2, 2); ok = ((E[..., 0] > r.x) & (E[..., 0] < r.x + r.width) & (E[..., 1] > r.y) & (E[..., 1] < r.y + r.height)).all(1)
        for m, al in ((front & ok, 1.), (~front & ok, .35)):
            if m.any(): v = E[m].reshape(-1, 2).astype(np.float32); lines(v, (0, 0, 0, .8 * al), 3.5); lines(v, (1, .75, .2, al), 1.5)
    gpu.state.blend_set('NONE')
def draw_mirror(c, ob):
    """the mirror itself, as a thin sheet through the object"""
    p = P(c); o, R = symmetry.frame(c, p, ob); K = np.array([(ob.matrix_world @ session.Vector(k)) - o for k in ob.bound_box]) @ np.array(R); lo, hi = K.min(0), K.max(0); m = (hi - lo).max() * .08; lo, hi = lo - m, hi + m; gpu.state.blend_set('ALPHA'); gpu.state.depth_test_set('LESS_EQUAL')
    for i in symmetry.axes(p):
        a, b = [k for k in range(3) if k != i]; Q = []
        for u, v in ((lo[a], lo[b]), (hi[a], lo[b]), (hi[a], hi[b]), (lo[a], hi[b])): k = np.zeros(3); k[a], k[b] = u, v; Q.append(tuple(np.array(o) + np.array(R) @ k))
        col = ((1, .25, .3), (.5, .85, .15), (.25, .55, 1))[i]; f = gpu.shader.from_builtin('UNIFORM_COLOR'); f.bind(); f.uniform_float('color', (*col, .03)); gpu.state.depth_mask_set(False); batch_for_shader(f, 'TRIS', {'pos': [Q[k] for k in (0, 1, 2, 0, 2, 3)]}).draw(f); lines([Q[k] for k in (0, 1, 1, 2, 2, 3, 3, 0)], (*col, .9), 1.5)
    gpu.state.depth_test_set('NONE'); gpu.state.blend_set('NONE')
def cursor(c, tool, xy):
    """outline of the pixels under the mouse, or the stamp itself"""
    try:
        s = session.S; r = c.region; a = c.area
        if s is None or s.img is None or r is None or r.type != 'WINDOW': return
        p = P(c); m = (xy[0] - r.x, xy[1] - r.y); n = p.size if p.tool in {'PENCIL', 'ERASER', 'SHADE', 'NORMAL', 'LINE'} else 1; pts = None
        a_ = stamps.turned(p) if p.tool == 'STAMP' else None; look = None
        if a_ is not None and stamps.GHOST.get('bad'): n = (a_.shape[1], a_.shape[0]); a_ = None
        if a_ is not None and any(k.st for k in session.POOL.values()): return                    # already being placed
        if a.type == 'VIEW_3D':
            ob, M, o, d = see(c, r, c.region_data, m)
            if ob is None or p.stay and ob != c.active_object: return
            node, img = canvas_of(ob); s = session.POOL.get(img.name) if img else None; g = s and s.geos.get(ob.name)
            if g is None:
                if img and problem(img) is None and max(img.size) <= 1024: WAKE[:] = [ob.name]; bpy.app.timers.is_registered(wake) or bpy.app.timers.register(wake, first_interval=.05)
                return
            v = g[1]
            if v['bvh'] is None: return
            old = {k: getattr(s, k) for k in s.GEO}
            try:
                for k in s.GEO: setattr(s, k, v[k])
                I = M.inverted_safe(); h = s.ray(I @ o, I.to_3x3() @ d, culling()); q = s.quad(h, n) if h and a_ is None else None
                if h and a_ is not None:
                    rv = c.region_data; ortho = not rv.is_perspective; V = rv.view_matrix.inverted(); eye = I.to_3x3() @ V.col[2].to_3d() if ortho else I @ V.translation
                    a_ = stamps.will_paint(a_, s, h, p); look = stamps.ghost_faces(s, h, (a_.shape[1], a_.shape[0]), p, eye, ortho)
            finally:
                for k in s.GEO: setattr(s, k, old[k])
            if look: stamps.ghost(c, a_, *look, rv.perspective_matrix @ M, p.opacity)
            sym_preview(c, s, ob, h, stamps.turned(p) if p.tool == 'STAMP' else None, n, False)
            if q: pts = [v3.location_3d_to_region_2d(r, c.region_data, M @ session.Vector(k)) for k in q]
        elif a.spaces.active.image == s.img:
            h = hit_2d(s, r, m); sym_preview(c, s, s.ob if s.bvh is not None and s.ob and s.ob.name in s.geos else None, h, stamps.turned(p) if p.tool == 'STAMP' else None, n, True)
            if a_ is not None: stamps.ghost_flat(c, stamps.will_paint(a_, s, h, p), s, h, p); return
            x, y, nx, ny = session.footprint(h, n); pts = [r.view2d.view_to_region(u / s.W, v / s.H, clip=False) for u, v in ((x, y), (x + nx, y), (x + nx, y + ny), (x, y + ny))]
        if pts and all(k is not None for k in pts):
            pts = [(k[0] + r.x, k[1] + r.y) for k in pts]; gpu.state.blend_set('ALPHA'); outline(pts, (0, 0, 0, .8), 3.5); outline(pts, (1, 1, 1, 1), 1.5); gpu.state.blend_set('NONE')
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
class PXS_T_3d(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'; bl_context_mode = 'OBJECT'; bl_idname = TOOL_3D; bl_label = 'Pixelation Station'; bl_description = 'Paint pixel art on the model.\nLeft: main color, right: second color, Alt: pick'; bl_icon = 'ops.gpencil.draw'; bl_widget = None; bl_keymap = KEYMAP; bl_cursor = 'PAINT_CROSS'
    @staticmethod
    def draw_cursor(c, tool, xy): cursor(c, tool, xy)
    @staticmethod
    def draw_settings(c, l, tool): header(c, l)
class PXS_T_2d(bpy.types.WorkSpaceTool):
    bl_space_type = 'IMAGE_EDITOR'; bl_context_mode = 'PAINT'; bl_idname = TOOL_2D; bl_label = 'Pixelation Station'; bl_description = PXS_T_3d.bl_description; bl_icon = PXS_T_3d.bl_icon; bl_widget = None; bl_keymap = KEYMAP; bl_cursor = 'PAINT_CROSS'
    @staticmethod
    def draw_cursor(c, tool, xy): cursor(c, tool, xy)
    @staticmethod
    def draw_settings(c, l, tool): header(c, l)
class PXS_T_2dv(PXS_T_2d): bl_context_mode = 'VIEW'
def tool_on(c, area=None):
    try: return c.workspace.tools.from_space_view3d_mode('OBJECT', create=False).idname == TOOL_3D
    except AttributeError: return False
GRID = [None, None]
def draw_3d():
    try:
        c = bpy.context; s = session.S
        if s is None or s.bvh is None or s.ob is None or s.ob != c.active_object or not tool_on(c): return
        if symmetry.axes(P(c)) and P(c).sym_show: draw_mirror(c, s.ob)
        if s.sel is not None:
            g = s.box_lines(); gpu.matrix.push(); gpu.matrix.multiply_matrix(s.ob.matrix_world); gpu.state.depth_test_set('LESS_EQUAL')
            for col, w in (((0, 0, 0, 1), 5), ((1, .8, .2, 1), 2.5)):
                sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR'); sh.uniform_float('viewportSize', gpu.state.viewport_get()[2:]); sh.uniform_float('lineWidth', w); sh.uniform_float('color', col)
                if len(g): batch_for_shader(sh, 'LINES', {'pos': g}).draw(sh)
            gpu.state.depth_test_set('NONE'); gpu.matrix.pop()
        if not P(c).grid: return
        g = s.grid_lines(); sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        if GRID[0] is not g: GRID[0] = g; GRID[1] = batch_for_shader(sh, 'LINES', {'pos': g})
        gpu.matrix.push(); gpu.matrix.multiply_matrix(s.ob.matrix_world); gpu.state.blend_set('ALPHA'); gpu.state.depth_test_set('LESS_EQUAL'); sh.bind(); sh.uniform_float('color', (0, 0, 0, .28)); GRID[1].draw(sh); gpu.state.depth_test_set('NONE'); gpu.state.blend_set('NONE'); gpu.matrix.pop()
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
def label(c, x, y):
    s = session.S; p = P(c)
    if s is None or s.img is None: return
    t = next(k[1] for k in TOOLS if k[0] == p.tool); w = []
    if p.tool in {'PENCIL', 'ERASER', 'LINE', 'SHADE', 'NORMAL', 'RECT', 'ELLIPSE'}: t += '  %d px' % p.size
    if symmetry.axes(p): t += '   symmetry ' + ' '.join('XYZ'[i] for i in symmetry.axes(p))
    if s.sel is not None: w.append('painting inside the selection only (Ctrl+D to clear)')
    if p.tool == 'STAMP' and stamps.pixels(p.stamp_id, p) is None: w.append('choose a stamp in the Stamps tab')
    L = s.img.pixelation_station.layers
    if len(L):
        it = s.item()
        if it.locked: w.append('layer is locked')
        if not it.visible: w.append('layer is hidden')
    if (p.tool == 'NORMAL' or normal_stamp(p) and not p.stamp_color) and flat_now(c): w.append('normals do not show in this view: press Show Normals')
    if c.area.type == 'VIEW_3D' and clay(c.space_data.shading): w.append('showing normals only')
    if p.lock_alpha: w.append('transparency locked')
    f = 0; k = c.preferences.system.ui_scale; blf.size(f, 13 * k); blf.enable(f, blf.SHADOW); blf.shadow(f, 5, 0, 0, 0, 1)
    blf.color(f, 1, 1, 1, .9); blf.position(f, x, y, 0); blf.draw(f, 'Pixelation Station: ' + t)
    if w: blf.color(f, 1, .8, .2, 1); blf.position(f, x, y + 18 * k, 0); blf.draw(f, '; '.join(w).capitalize())
    blf.disable(f, blf.SHADOW)
def draw_label():
    try:
        c = bpy.context
        if tool_on(c) and c.mode == 'OBJECT': left = next((r.width for r in c.area.regions if r.type == 'TOOLS'), 0); label(c, left + 16, 16)
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
def draw_2d():
    try:
        c = bpy.context; s = session.S; r = c.region
        if s is None or s.sel is None or c.space_data.image != s.img: return
        o, k = (np.array(r.view2d.view_to_region(v, v, clip=False), float) for v in (0, 1)); q = (o + s.sel_edges().reshape(-1, 2) / (s.W, s.H) * (k - o)).astype(np.float32); lines(q, (0, 0, 0, 1), 3); lines(q, (1, .8, .2, 1), 1.5)
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]

# ---------------------------------------------------------------- interface
def header(c, l):
    p = P(c); l.prop(p, 'tool', text=''); r = l.row(align=True); r.scale_x = .5; r.prop(p, 'main', text=''); r.prop(p, 'second', text=''); l.operator('pixelation_station.swap', text='', icon='UV_SYNC_SELECT'); l.prop(p, 'size'); l.prop(p, 'pattern', text='')
    if p.tool == 'NORMAL' or normal_stamp(p):
        l.prop(p, 'bump')
        if c.area.type == 'VIEW_3D': l.operator('pixelation_station.see_normals', icon='SHADING_RENDERED', depress=clay(c.space_data.shading))
class PXS_UL_layers(bpy.types.UIList):
    def draw_item(self, c, l, data, it, ic, ad, an): r = l.row(align=True); r.prop(it, 'visible', text='', emboss=False, icon='HIDE_OFF' if it.visible else 'HIDE_ON'); r.prop(it, 'name', text='', emboss=False); r.prop(it, 'locked', text='', emboss=False, icon='LOCKED' if it.locked else 'UNLOCKED')
    def filter_items(self, c, data, prop): n = len(getattr(data, prop)); return [], [n - 1 - i for i in range(n)]
class Panel: bl_region_type = 'UI'; bl_category = 'Pixelation Station'
def normal_stamp(p): return p.tool == 'STAMP' and p.use_bump
def flat_now(c): return c.area is not None and c.area.type == 'VIEW_3D' and c.space_data.shading.type in {'SOLID', 'WIREFRAME'}
def ui_symmetry(l, p, c):
    q = l.column(align=True); q.label(text='Symmetry', icon='MOD_MIRROR'); r = q.row(align=True); r.prop(p, 'mx', toggle=True); r.prop(p, 'my', toggle=True); r.prop(p, 'mz', toggle=True)
    if not symmetry.axes(p) or stamps.canvas_here(c) is not None: return
    r = q.row(align=True); r.prop(p, 'sym_center', text=''); r.prop(p, 'sym_show', text='', icon='HIDE_OFF' if p.sym_show else 'HIDE_ON'); ob = c.active_object
    if ob and ob.type == 'MESH':
        t = symmetry.tables(c, p, ob, p.stay, sym_known, sym_ok, True)
        if t is not None:
            k = max([x.share for _, x in t] or [0]); q.label(text='%d%% of this object has a match' % round(k * 100) if k >= .5 else 'Few spots match: try another center', icon='CHECKMARK' if k >= .5 else 'ERROR')
def ui_relief(l, p):
    r = l.row(align=True); r.prop(p, 'use_bump', text=''); r = r.row(align=True); r.active = p.use_bump; r.prop(p, 'bump', text='Normal')
    if p.use_bump: l.prop(p, 'relief', text=''); l.prop(p, 'stamp_color')
def ui_main(self, c):
    l = self.layout; p = P(c); s = session.S; ob, node, img = active_canvas(c)
    if c.area.type == 'IMAGE_EDITOR' and c.space_data.image: img = c.space_data.image
    if img and img.pixelation_station.stamp_on: stamps.ui_canvas(l, img); return
    r = l.row(); r.scale_y = 1.4; r.operator('pixelation_station.start', icon='BRUSH_DATA')
    if img:
        l.label(text='%s   %d x %d' % (img.name, *img.size), icon='TEXTURE'); n = len(sharers(ob, img)) if node and node.image == img else 0
        r = l.row(align=True); r.label(text='Shared by %d' % (n + 1) if n else 'Not shared', icon='LINKED' if n else 'CHECKMARK'); q = r.row(align=True); q.enabled = n > 0; q.operator('pixelation_station.separate', text='Separate', icon='UNLINKED')
    else: l.label(text='No color texture on this object', icon='INFO')
    r = l.row(align=True); r.operator('pixelation_station.setup', icon='MOD_UVPROJECT'); r.operator('pixelation_station.save_png', text='Save PNG' + (' *' if s and s.unsaved else ''), icon='FILE_TICK')
    r = l.row(align=True); r.operator('pixelation_station.flat_view', icon='SHADING_TEXTURE'); r.prop(p, 'grid', toggle=True, icon='GRID')
def ui_uv(self, c):
    l = self.layout; s = session.S; r = l.row(align=True); r.scale_y = 1.2; r.operator_menu_enum('pixelation_station.snap_uvs', 'how', text='Snap to Grid', icon='SNAP_GRID'); r.operator('pixelation_station.unwrap', icon='UV'); r = l.row(align=True); r.operator('pixelation_station.auto_seams', icon='EDGESEL'); r.operator('pixelation_station.line_up', icon='MOD_LATTICE')
    if s and s.grid_share is not None and s.ob and s.ob == c.active_object: l.label(text='%d%% of UV corners on the grid' % (s.grid_share * 100), icon='CHECKMARK' if s.grid_share > .995 else 'INFO')
    if c.area.type == 'IMAGE_EDITOR' and c.mode == 'EDIT_MESH': l.prop(c.space_data.uv_editor, 'pixel_round_mode', text='While moving UVs')
def ui_brush(self, c):
    l = self.layout; p = P(c); g = l.grid_flow(row_major=True, columns=6, even_columns=True, align=True); g.scale_y = 1.3
    for t in TOOLS: g.prop_enum(p, 'tool', t[0], text='')
    l.label(text='%s  (%s)' % (next(t[1] for t in TOOLS if t[0] == p.tool), KEYS[p.tool])); q = l.column(align=True); t = p.tool
    if t in {'PENCIL', 'ERASER', 'LINE', 'RECT', 'ELLIPSE', 'SHADE', 'NORMAL'}: r = q.row(align=True); r.prop(p, 'size'); r.prop(p, 'shape', text='')
    if t == 'NORMAL': q.prop(p, 'bump')
    if t not in {'PICK', 'SELECT', 'SHADE', 'NORMAL'}: q.prop(p, 'opacity')
    if t not in {'PICK', 'SELECT', 'SHADE', 'NORMAL', 'ERASER'} and stamps.canvas_here(c) is None:
        for k, n, _ in maps.KINDS: r = q.row(align=True); r.prop(p, 'use_' + k, text=''); r = r.row(align=True); r.active = getattr(p, 'use_' + k); r.prop(p, k)
        if t == 'STAMP':
            ui_relief(q, p)
        if any(getattr(p, 'use_' + k) for k, _, _ in maps.KINDS):
            if not normal_stamp(p): q.prop(p, 'use_color', text='Paint color too')
            if not normal_stamp(p) and c.area.type == 'VIEW_3D' and c.space_data.shading.type == 'SOLID': q.label(text='Shows in Material Preview', icon='INFO')
    if t not in {'PICK', 'SELECT', 'STAMP'}: q.prop(p, 'pattern', text='')
    if t in {'RECT', 'ELLIPSE'}: l.prop(p, 'filled')
    if t == 'FILL': l.prop(p, 'fill', text=''); l.prop(p, 'tol')
    if t == 'SHADE': l.label(text='Left: lighter   Right: darker'); l.label(text='Stops at the ends of a color family')
    if t == 'NORMAL': l.operator('pixelation_station.stamp_normals', icon='IMAGE_DATA')
    if t == 'NORMAL' or normal_stamp(p):
        l.label(text='Left: raise   Right: press in')
        if flat_now(c): l.label(text='Normals do not show in this view', icon='INFO')
        if c.area.type == 'VIEW_3D': l.operator('pixelation_station.see_normals', icon='SHADING_RENDERED', depress=clay(c.space_data.shading))
    if t == 'STAMP': l.popover('PXS_PT_pick', text=stamps.label(p.stamp_id), icon_value=stamps.icon(p.stamp_id, p)); r = l.row(align=True); r.prop(p, 'rot'); r.prop(p, 'flip', toggle=True)
    if t == 'SELECT':
        r = l.row(align=True)
        for d, n in (('COPY', 'Copy'), ('CUT', 'Cut'), ('CLEAR', 'Clear'), ('NONE', 'Deselect')): r.operator('pixelation_station.clip', text=n).do = d
        q = l.row(); q.scale_y = 1.2; q.enabled = bool(session.S and session.S.sel is not None); q.operator('pixelation_station.stamp_select', icon='IMAGE_DATA')
    ui_symmetry(l, p, c); l.prop(p, 'stay'); l.prop(p, 'inside'); l.prop(p, 'lock_alpha')
def ui_color(self, c):
    l = self.layout; p = P(c); r = l.row(align=True); r.scale_y = 1.4; r.prop(p, 'main', text=''); r.operator('pixelation_station.swap', text='', icon='UV_SYNC_SELECT'); r.prop(p, 'second', text=''); g = l.grid_flow(row_major=True, columns=max(p.ramp, 2) if p.ramp > 4 else p.ramp * 2, even_columns=True, even_rows=True, align=True)
    on = chosen(p)
    for i, k in enumerate(p.palette): g.operator('pixelation_station.swatch', text='', icon_value=icon(k.color), emboss=i == on, depress=i == on).i = i
    l.prop(p, 'ramp'); r = l.row(align=True); r.operator('pixelation_station.palette', text='Add', icon='ADD').do = 'ADD'; q = r.row(align=True); q.enabled = on >= 0; q.operator('pixelation_station.palette', text='Remove', icon='REMOVE').do = 'DEL'
    l.operator('pixelation_station.palette', text='From texture').do = 'IMAGE'
    r = l.row(align=True); r.operator('pixelation_station.palette', text='Truck').do = 'TRUCK'; r.operator('pixelation_station.palette', text='Greys').do = 'GREYS'; r.operator('pixelation_station.palette', text='Clear').do = 'CLEAR'
    r = l.row(align=True); r.operator('pixelation_station.load_palette', text='Load'); r.operator('pixelation_station.save_palette', text='Save')
def ui_layers(self, c):
    l = self.layout; s = session.S
    if s is None or s.img is None: l.label(text='Press Start Painting first'); return
    q = s.img.pixelation_station; r = l.row(); r.template_list('PXS_UL_layers', '', q, 'layers', q, 'active', rows=4); k = r.column(align=True)
    for d, i in (('ADD', 'ADD'), ('DEL', 'REMOVE'), ('UP', 'TRIA_UP'), ('DOWN', 'TRIA_DOWN'), ('COPY', 'DUPLICATE'), ('MERGE', 'TRIA_DOWN_BAR')): k.operator('pixelation_station.layer', text='', icon=i).do = d
    if 0 <= q.active < len(q.layers): it = q.layers[q.active]; r = l.row(align=True); r.prop(it, 'mode', text=''); r.prop(it, 'opacity', text='')
UI = []
for sp, tag in (('VIEW_3D', 'V'), ('IMAGE_EDITOR', 'I')):
    for n, lab, fn in (('main', ('Pixelation Station  ' + VERSION).strip(), ui_main), ('uv', 'UVs', ui_uv), ('brush', 'Brush', ui_brush), ('color', 'Colors', ui_color), ('layers', 'Layers', ui_layers)):
        UI.append(type('PXS_PT_%s_%s' % (n, tag), (Panel, bpy.types.Panel), {'bl_label': lab, 'bl_space_type': sp, 'bl_idname': 'PXS_PT_%s_%s' % (n, tag), 'draw': fn, **({'poll': classmethod(lambda cls, c: stamps.canvas_here(c) is None)} if n == 'uv' else {})}))

# ---------------------------------------------------------------- keeping work safe
@persistent
def on_save(*a): store_all()
@persistent
def on_load_pre(*a):
    try: store_all()
    except Exception: ERR.append(traceback.format_exc())
    forget(); GRID[:] = [None, None]
@persistent
def on_load(*a):
    forget(); take_over(); default_palette(); session.COUNT[0] = max([session.COUNT[0]] + [sc.pixelation_station.step for sc in bpy.data.scenes])
@persistent
def on_undo(*a): follow(False)
@persistent
def on_redo(*a): follow(True)
def follow(again):
    """Blender's undo can roll back the layer lists and pixels of every texture; the sessions put them back"""
    try:
        session.settle()
        for s in session.POOL.values():
            s.st = None
            if s.img: s.restore()
        sync(bpy.context, again)
        for s in session.POOL.values():
            for n, a_ in s.maps.items():                                                       # Blender's undo may have put older pixels back
                i = bpy.data.images.get(n)
                if i and tuple(i.size) == (a_.shape[1], a_.shape[0]) and not np.array_equal(session.read(i), a_): s.mapflush[n] = a_
            if s.img: s.restore(); s.remember(); k = s.unsaved; s.touch_all(); s.flush(True); s.unsaved = k
        if session.S and session.S.img is None: session.S = None
        redraw()
    except Exception: ERR.append(traceback.format_exc()); del ERR[:-5]
def default_palette():
    for sc in bpy.data.scenes:
        if not len(sc.pixelation_station.palette): set_palette(sc.pixelation_station, core.parse_palette(TRUCK))
KEPT = [0.]
def keeper():
    """every so often put finished strokes into the .blend data, so auto-save includes them"""
    s = session.S; last = max([q.last_flush for q in session.POOL.values() if q.changed] or [0.])
    if last and time.perf_counter() - last < 4 and time.perf_counter() - KEPT[0] < 120: return 4.                                # wait for a pause in the painting
    KEPT[0] = time.perf_counter()
    try: store_all()
    except Exception: ERR.append(traceback.format_exc())
    return 20. if s is None or s.W * s.H <= 1 << 20 else 60.
def take_over():
    """data, stamps and tool from versions before 0.13"""
    for f in (legacy.move, legacy.tools):
        try: f()
        except Exception: ERR.append(traceback.format_exc()); print('Pixelation Station:', ERR[-1])
def first():
    try: legacy.retire()
    except Exception: ERR.append(traceback.format_exc())
    take_over(); default_palette(); stamps.load(True); redraw()

CLASSES = [PXS_Color, PXS_Ref, PXS_Layer, PXS_Image, filters.PXS_Filter, PXS_Scene, PXS_OT_stroke, PXS_OT_tool, PXS_OT_undo, PXS_OT_size, PXS_OT_swap, PXS_OT_swatch, PXS_OT_palette, PXS_OT_load, PXS_OT_save_pal, PXS_OT_clip, PXS_OT_layer, PXS_OT_setup, PXS_OT_snap, PXS_OT_unwrap, PXS_OT_seams, PXS_OT_flow, PXS_OT_separate, PXS_OT_save, PXS_OT_flat, PXS_OT_see, PXS_OT_stamp_normals, PXS_OT_start, PXS_UL_layers] + UI + stamps.CLASSES + filters.CLASSES
HANDLERS = [(bpy.app.handlers.save_pre, on_save), (bpy.app.handlers.load_pre, on_load_pre), (bpy.app.handlers.load_post, on_load), (bpy.app.handlers.undo_post, on_undo), (bpy.app.handlers.redo_post, on_redo)]
DRAW = []
def register():
    global icons
    import bpy.utils.previews; icons = bpy.utils.previews.new()
    for k in CLASSES: bpy.utils.register_class(k)
    bpy.types.Image.pixelation_station = PointerProperty(type=PXS_Image); bpy.types.Scene.pixelation_station = PointerProperty(type=PXS_Scene)
    if not bpy.app.background:
        for t in (PXS_T_3d, PXS_T_2d, PXS_T_2dv): bpy.utils.register_tool(t, separator=True)
        DRAW.append((bpy.types.SpaceView3D, bpy.types.SpaceView3D.draw_handler_add(draw_3d, (), 'WINDOW', 'POST_VIEW'))); DRAW.append((bpy.types.SpaceView3D, bpy.types.SpaceView3D.draw_handler_add(draw_label, (), 'WINDOW', 'POST_PIXEL'))); DRAW.append((bpy.types.SpaceImageEditor, bpy.types.SpaceImageEditor.draw_handler_add(draw_2d, (), 'WINDOW', 'POST_PIXEL')))
        for sp, f in ((bpy.types.SpaceView3D, stamps.draw_hover), (bpy.types.SpaceImageEditor, stamps.draw_canvas), (bpy.types.SpaceImageEditor, stamps.draw_hover)): DRAW.append((sp, sp.draw_handler_add(f, (), 'WINDOW', 'POST_PIXEL')))
    for h, f in HANDLERS: h.append(f)
    bpy.app.timers.register(keeper, first_interval=20, persistent=True); bpy.app.timers.register(first, first_interval=.1)
def unregister():
    global icons
    try: filters.stop(); store_all(); forget()
    except Exception: pass
    symmetry.CACHE.clear()
    for t in (keeper, first, wake, sym_wake):
        if bpy.app.timers.is_registered(t): bpy.app.timers.unregister(t)
    for h, f in HANDLERS:
        if f in h: h.remove(f)
    for sp, d in DRAW: sp.draw_handler_remove(d, 'WINDOW')
    DRAW.clear(); stamps.stop()
    if not bpy.app.background:
        for t in (PXS_T_3d, PXS_T_2d, PXS_T_2dv): bpy.utils.unregister_tool(t)
    del bpy.types.Image.pixelation_station; del bpy.types.Scene.pixelation_station
    for k in reversed(CLASSES): bpy.utils.unregister_class(k)
    bpy.utils.previews.remove(icons)
