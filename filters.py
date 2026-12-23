# SPDX-License-Identifier: GPL-3.0-or-later
"""The Filters tab: change a whole layer at once, with a live preview on the model while the settings are open."""
import bpy, sys, time, types, numpy as np
from bpy.props import *
from . import core, effects, session

def pp(): return sys.modules[__package__]
LIVE = {}                                                       # the filter whose settings are open: s, st, kind, seg, where, unsaved, wait

# key, name, icon, what it does, settings, panel
FILTERS = [
    ('ADJUST', 'Adjust Colors', 'COLOR', 'Brightness, contrast, saturation and hue', ('brightness', 'contrast', 'saturation', 'hue'), 'color'),
    ('TINT', 'Tint', 'BRUSH_DATA', 'Shades of one color, light and dark parts stay', ('color',), 'color'),
    ('INVERT', 'Invert', 'IMAGE_ALPHA', 'Turn every color into its opposite', (), 'color'),
    ('PALETTE', 'Match Palette', 'RESTRICT_COLOR_ON', 'Use only colors from your palette', ('dither',), 'pixel'),
    ('POSTERIZE', 'Fewer Shades', 'SEQ_HISTOGRAM', 'Reduce smooth shading to a few steps', ('levels', 'dither'), 'pixel'),
    ('PIXELATE', 'Bigger Pixels', 'MESH_GRID', 'Join pixels into larger blocks', ('block', 'pick'), 'pixel'),
    ('SPECKS', 'Remove Specks', 'BRUSHES_ALL', 'Clean up single stray pixels', ('passes',), 'pixel'),
    ('OUTLINE', 'Outline', 'MESH_CIRCLE', 'Draw a line around what is painted on a see-through layer', ('color', 'side', 'width', 'corners'), 'pixel'),
    ('SMOOTH', 'Smooth', 'MOD_SMOOTH', 'Soften the colors. Never mixes different panels', ('radius',), 'pixel'),
    ('SHARPEN', 'Sharpen', 'SHARPCURVE', 'Make differences between neighbouring pixels stronger', ('sharp',), 'pixel'),
    ('GRAIN', 'Grain', 'TEXTURE', 'Make pixels randomly a little lighter and darker', ('amount', 'size', 'steps', 'seed'), 'wear'),
    ('GRIME', 'Grime', 'FORCE_TURBULENCE', 'Blotches of dirt, rust or moss', ('color', 'share', 'blotch', 'ragged', 'empty', 'seed'), 'wear'),
    ('EDGES', 'Worn Edges', 'MOD_EDGESPLIT', 'Chipped color along the edges of every panel', ('color', 'wear', 'width', 'empty', 'seed'), 'wear'),
    ('LINES', 'Scan Lines', 'ALIGN_JUSTIFY', 'Darken every few rows, for screens and grilles', ('dark', 'gap', 'thick', 'way'), 'wear'),
]
BY = {k[0]: k for k in FILTERS}
START = dict(GRIME=(.23, .15, .1), EDGES=(.72, .74, .75), OUTLINE=(.06, .08, .1))              # first color of a filter; Tint starts with the main color

def changed(self, c):
    """a setting moved: work it out again shortly, so dragging a slider stays smooth on large textures"""
    if not LIVE: return
    LIVE['late'] = True
    if not bpy.app.timers.is_registered(tick): bpy.app.timers.register(tick, first_interval=LIVE['wait'])
def tick():
    try:
        if LIVE and LIVE.get('late') and alive(): show()
    except Exception: pp().ERR.append(pp().traceback.format_exc()); del pp().ERR[:-5]
def F(name, **k): return FloatProperty(name=name, subtype='FACTOR', update=changed, **k)
def I(name, **k): return IntProperty(name=name, update=changed, **k)
def B(name, **k): return BoolProperty(name=name, update=changed, **k)
def E(name, items, **k): return EnumProperty(name=name, items=items, update=changed, **k)
class PXS_Filter(bpy.types.PropertyGroup):
    brightness: F('Brightness', default=0, min=-1, max=1); contrast: F('Contrast', default=0, min=-1, max=1); saturation: F('Saturation', default=0, min=-1, max=1, description='-1 is grey'); hue: I('Hue', default=0, min=-180, max=180, description='Turn all colors around the color wheel, in degrees')
    color: FloatVectorProperty(name='Color', subtype='COLOR_GAMMA', size=3, min=0, max=1, default=(.5, .5, .5), update=changed)
    dither: F('Dither', default=0, min=0, max=1, description='Mix neighbouring colors in a checkered pattern where shades meet'); levels: I('Shades', default=5, min=2, max=16, description='Steps for red, green and blue each')
    block: I('Block size', default=2, min=2, max=32); pick: E('Color', [('COMMON', 'Most common', 'Keeps your colors'), ('AVERAGE', 'Average', 'Mixes new colors')])
    passes: I('Passes', default=1, min=1, max=5); side: E('Side', [('OUT', 'Outside', 'On the empty pixels around'), ('IN', 'Inside', 'On the painted pixels along the border')]); width: I('Width', default=1, min=1, max=8); corners: B('Square corners', description='Also fill the pixels diagonally at the corners')
    radius: I('Amount', default=1, min=1, max=10); sharp: F('Amount', default=.5, min=0, max=2)
    amount: F('Amount', default=.12, min=0, max=1); size: I('Grain size', default=1, min=1, max=16); steps: B('Three shades only', default=True, description='Only darker, same and lighter, for fewer new colors'); seed: I('Variation', default=1, min=0, max=9999, description='Another number gives another random pattern')
    share: F('Coverage', default=.25, min=0, max=1, description='How much of the texture gets dirty'); blotch: I('Blotch size', default=8, min=1, max=64); ragged: F('Ragged', default=.5, min=0, max=1, description='Break up the borders of the blotches'); empty: B('Empty pixels too', default=True, description='Also paint where this layer is still empty. Use this on a new layer')
    wear: F('Wear', default=.6, min=0, max=1, description='How much of the edges is chipped'); dark: F('Darkness', default=.3, min=0, max=1); gap: I('Every', default=2, min=2, max=32, description='Pixels from one line to the next'); thick: I('Thickness', default=1, min=1, max=16); way: E('Direction', [('ROWS', 'Rows', ''), ('COLUMNS', 'Columns', ''), ('DIAGONAL', 'Diagonal', '')])
    mix: F('Strength', default=1, min=0, max=1, description='How much of the filter is mixed in'); keep: B('Keep to palette', description='Changed pixels get the closest color of your palette')
    here: B('This object only', description='Leave other objects that use the same texture alone')

def settings(p):
    """the settings as plain values, with the palette"""
    f = p.filters; o = types.SimpleNamespace(**{k: getattr(f, k) for k in PXS_Filter.__annotations__}); o.color = tuple(f.color); o.pal = pp().pal_array(p); return o
def pieces(s):
    """which piece every texel belongs to, from every object on this texture. The one the session keeps for relief stays as it was"""
    old = s.seg, s.src, s.nb
    try: s.segment(); return s.seg
    finally: s.seg, s.src, s.nb = old
def open_(c, s, kind):
    """start changing the active layer. Returns what is wrong, or None"""
    drop(); it = s.item(); p = c.scene.pixelation_station
    if it.locked: return 'This layer is locked'
    if not it.visible: return 'This layer is hidden'
    if not len(p.palette) and (kind == 'PALETTE' or p.filters.keep): return 'The palette is empty: add colors to it first'
    unsaved = s.unsaved; seg = pieces(s)
    if not s.begin([0, 0, 0, 0], keep_inside=False): return 'This layer is locked or hidden'
    LIVE.update(s=s, st=s.st, kind=kind, seg=seg, unsaved=unsaved, late=False, wait=.03)
def alive(): return bool(LIVE) and LIVE['s'].st is LIVE['st'] and LIVE['s'].img is not None
def show():
    """put the result on the layer, always worked out from how it was before"""
    s, t = LIVE['s'], LIVE['st']; LIVE['late'] = False; now = time.perf_counter(); p = bpy.context.scene.pixelation_station; f = settings(p); where = s.sel
    if f.here and s.owner is not None: where = s.owner >= 0 if where is None else where & (s.owner >= 0)
    new = effects.apply(LIVE['kind'], t['before'], LIVE['seg'], f, where); s.reset_stroke(); m = (new != t['before']).any(-1)
    if m.any():
        ys, xs = np.nonzero(m.any(1))[0], np.nonzero(m.any(0))[0]; t['r'] = r = (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1); s.data[t['uid']][m] = new[m]; t['mask'][:] = m; s.touch(r)
    s.flush(True); LIVE['wait'] = min(max(.03, time.perf_counter() - now), .5); pp().redraw(); return bool(m.any())
def drop():
    """close without changing anything"""
    if alive():
        s = LIVE['s']; s.reset_stroke(); s.st = None; s.flush(True); s.unsaved = LIVE['unsaved']; pp().redraw()
    LIVE.clear()
def stop():
    if bpy.app.timers.is_registered(tick): bpy.app.timers.unregister(tick)
    drop()

class PXS_OT_filter(bpy.types.Operator):
    """Apply a filter to the active layer"""
    bl_idname = 'pixelation_station.filter'; bl_label = 'Filter'; bl_options = {'INTERNAL'}; kind: EnumProperty(items=[(k[0], k[1], k[3]) for k in FILTERS])
    @classmethod
    def description(cls, c, pr): return BY[pr.kind][3]
    def start(self, c):
        s, m = pp().ensure(c); m = m or open_(c, s, self.kind)
        if m: self.report({'WARNING'}, m)
        return not m
    def invoke(self, c, e):
        p = c.scene.pixelation_station; f = p.filters
        if 'color' in BY[self.kind][4]: f.color = COLORS.get(self.kind) or START.get(self.kind) or p.main
        if self.kind == 'ADJUST':                                # start from no change, or a second time would add to the first
            for n in BY['ADJUST'][4]: f.property_unset(n)
        if not self.start(c): return {'CANCELLED'}
        show(); return c.window_manager.invoke_props_dialog(self, width=280, title=BY[self.kind][1], confirm_text='Apply')
    def draw(self, c):
        l = self.layout; p = c.scene.pixelation_station; f = p.filters; q = l.column(); s = LIVE.get('s'); names = BY[self.kind][4]
        for n in names:
            if n == 'color': r = q.row(align=True); r.prop(f, 'color', text='')
            elif n == 'way' or n == 'side' or n == 'pick': q.row().prop(f, n, expand=True)
            else: q.prop(f, n)
        q.separator(); q.prop(f, 'mix')
        if self.kind != 'PALETTE': r = q.row(); r.enabled = len(p.palette) > 0; r.prop(f, 'keep')
        r = q.row(); r.enabled = bool(s and s.owner is not None); r.prop(f, 'here')
        if s and s.sel is not None: q.label(text='Only inside the selection', icon='SELECT_SET')
    def cancel(self, c): drop()
    def execute(self, c):
        if not alive() and not self.start(c): return {'CANCELLED'}
        s = LIVE['s']
        try: ok = show()
        except Exception: drop(); raise
        if not ok: drop(); self.report({'INFO'}, 'Nothing to change here' + (': the outline needs empty pixels around your painting' if self.kind == 'OUTLINE' else '')); return {'CANCELLED'}
        LIVE.clear()
        if 'color' in BY[self.kind][4]: COLORS[self.kind] = tuple(c.scene.pixelation_station.filters.color)
        if session.end_all([s]): pp().push(c)
        pp().redraw(); return {'FINISHED'}
COLORS = {}                                                     # last color used with each filter

# ---------------------------------------------------------------- interface
def buttons(l, tag):
    q = l.column(align=True); q.enabled = session.S is not None and session.S.img is not None
    for k in FILTERS:
        if k[5] == tag: q.operator('pixelation_station.filter', text=k[1] + ('...' if k[4] else ''), icon=k[2]).kind = k[0]
def ui_filters(self, c):
    l = self.layout; s = session.S
    if s is None or s.img is None:
        l.label(text='Press Start Painting first', icon='INFO'); r = l.row(); r.scale_y = 1.3; r.operator('pixelation_station.start', icon='BRUSH_DATA'); return
    q = s.img.pixelation_station; it = s.item() if len(q.layers) else None; b = l.box().column(align=True); b.label(text=s.img.name, icon='TEXTURE')
    if it is None: return
    b.label(text='Layer: ' + it.name, icon='RENDERLAYERS')
    if it.locked or not it.visible: b.label(text='This layer is ' + ('locked' if it.locked else 'hidden'), icon='ERROR')
    if s.sel is not None: r = b.row(align=True); r.label(text='Selection only', icon='SELECT_SET'); r.operator('pixelation_station.clip', text='Deselect').do = 'NONE'
def ui_color(self, c): buttons(self.layout, 'color')
def ui_pixel(self, c): buttons(self.layout, 'pixel')
def ui_wear(self, c): buttons(self.layout, 'wear')
UI = []
for sp, tag in (('VIEW_3D', 'V'), ('IMAGE_EDITOR', 'I')):
    for n, lab, fn in (('filters', 'Filters', ui_filters), ('fcolor', 'Color Filters', ui_color), ('fpixel', 'Pixel Filters', ui_pixel), ('fwear', 'Wear and Texture', ui_wear)):
        UI.append(type('PXS_PT_%s_%s' % (n, tag), (bpy.types.Panel,), {'bl_label': lab, 'bl_space_type': sp, 'bl_region_type': 'UI', 'bl_category': 'Filters', 'bl_idname': 'PXS_PT_%s_%s' % (n, tag), 'draw': fn}))
CLASSES = [PXS_OT_filter] + UI                                  # PXS_Filter is registered before the scene settings that hold it
