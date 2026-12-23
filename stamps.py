# SPDX-License-Identifier: GPL-3.0-or-later
"""The stamp library: built-in stamps, your own as PNG files, a canvas window to draw them and the preview on hover."""
import bpy, blf, gpu, os, re, struct, sys, traceback, zlib, numpy as np
from bpy.props import *
from bpy_extras.io_utils import ImportHelper
from gpu_extras.batch import batch_for_shader
from . import core, legacy, session

BUILTIN = [('BIOHAZARD', 'Biohazard'), ('BOLT', 'Bolt'), ('PLATE', 'Bolted plate'), ('VENT', 'Vent'), ('HAZARD', 'Hazard stripes'), ('ARROW', 'Arrow')]
LIB = {}                      # your stamps: name -> RGBA array, row 0 = bottom
STATE = dict(loaded=False, windows=[], hover=None, tex=None)
MAX = 512
def pp(): return sys.modules[__package__]

# ---------------------------------------------------------------- files
def folder(create=True):
    try: f = bpy.utils.extension_path_user(__package__, path='stamps', create=False)
    except (ValueError, AttributeError): f = os.path.join(bpy.utils.user_resource('CONFIG'), 'pixelation_station_stamps')            # running outside the extension system
    try: legacy.stamps(f)
    except OSError: traceback.print_exc()
    if create: os.makedirs(f, exist_ok=True)
    return f
def path_of(name, create=True): return os.path.join(folder(create), name + '.png')
def read_png(path):
    """8-bit PNG to RGBA without Blender, so stamps keep their exact colors and can be read at any time"""
    with open(path, 'rb') as f: b = f.read()
    if b[:8] != b'\x89PNG\r\n\x1a\n': raise ValueError('not a PNG')
    i = 8; data = b''; pal = tr = None; W = 0
    while i + 8 <= len(b):
        n, t = struct.unpack('>I4s', b[i:i + 8]); d = b[i + 8:i + 8 + n]; i += 12 + n
        if t == b'IHDR': W, H, bits, kind, _, _, lace = struct.unpack('>IIBBBBB', d)
        elif t == b'PLTE': pal = np.frombuffer(d, np.uint8).reshape(-1, 3)
        elif t == b'tRNS': tr = d
        elif t == b'IDAT': data += d
        elif t == b'IEND': break
    if not W or bits != 8 or lace or max(W, H) > MAX: raise ValueError('unsupported PNG')
    c = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]; raw = zlib.decompress(data); st = W * c; out = np.zeros((H, st), np.uint8); up = bytearray(st)
    for y in range(H):
        f = raw[y * (st + 1)]; r = bytearray(raw[y * (st + 1) + 1:(y + 1) * (st + 1)])
        if f == 1:
            for x in range(c, st): r[x] = (r[x] + r[x - c]) & 255
        elif f == 2:
            for x in range(st): r[x] = (r[x] + up[x]) & 255
        elif f == 3:
            for x in range(st): r[x] = (r[x] + ((r[x - c] if x >= c else 0) + up[x]) // 2) & 255
        elif f == 4:
            for x in range(st):
                a, u, q = (r[x - c] if x >= c else 0), up[x], (up[x - c] if x >= c else 0); p = a + u - q; pa, pb, pc = abs(p - a), abs(p - u), abs(p - q); r[x] = (r[x] + (a if pa <= pb and pa <= pc else u if pb <= pc else q)) & 255
        out[y] = r; up = r
    q = out.reshape(H, W, c); a = np.full((H, W, 4), 255, np.uint8)
    if kind == 3:
        a[..., :3] = pal[q[..., 0]]
        if tr: k = np.full(256, 255, np.uint8); k[:len(tr)] = np.frombuffer(tr, np.uint8); a[..., 3] = k[q[..., 0]]
    elif kind in (0, 4): a[..., :3] = q[..., :1]
    else: a[..., :3] = q[..., :3]
    if kind in (4, 6): a[..., 3] = q[..., -1]
    a[a[..., 3] == 0] = 0; return a[::-1].copy()
def load(force=False):
    if STATE['loaded'] and not force: return LIB
    LIB.clear(); STATE['loaded'] = True; f = folder(False)
    if os.path.isdir(f):
        for n in sorted(os.listdir(f), key=str.lower):
            if n.lower().endswith('.png'):
                try: LIB[n[:-4]] = read_png(os.path.join(f, n))
                except Exception: print('Pixelation Station: skipped stamp', n, '-', traceback.format_exc().strip().splitlines()[-1])
    return LIB
def clean(name):
    """a name that works as a file name on every system"""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name).strip().rstrip('. ')[:60].strip() or 'Stamp'
    return '_' + n if re.fullmatch(r'(?i)con|prn|aux|nul|com\d|lpt\d', n.split('.')[0]) else n
def taken(name, but=''): return any(k.lower() == name.lower() and k.lower() != but.lower() for k in load())
def free(name, but=''):
    n = name; i = 2
    while taken(n, but): n = '%s %d' % (name, i); i += 1
    return n
def save(name, a, old=''):
    """write a stamp; old: its former name when it was opened for editing. Returns the final name"""
    load(); name = free(clean(name), old); a = a.copy(); a[a[..., 3] == 0] = 0; pp().write_png(path_of(name), a)
    if old and old != name:
        o = path_of(old)
        if old.lower() == name.lower(): os.rename(o, path_of(name))
        elif os.path.exists(o): os.remove(o)
        LIB.pop(old, None)
        for sc in bpy.data.scenes:
            if sc.pixelation_station.stamp_id == 'my:' + old: sc.pixelation_station.stamp_id = 'my:' + name
    LIB[name] = a; k = sorted(LIB, key=str.lower); v = [LIB[i] for i in k]; LIB.clear(); LIB.update(zip(k, v)); return name

# ---------------------------------------------------------------- looking up a stamp
def pixels(key, p):
    if key == 'COPY': return session.CLIP[0]
    if key.startswith('my:'): return load().get(key[3:])
    if key not in dict(BUILTIN): return None
    m = core.stamp(key); m = m if key == 'BIOHAZARD' else m[::-1]; a = np.zeros((*m.shape, 4), np.uint8); a[m == 1] = pp().rgb8(p.main) + [255]; a[m == 2] = pp().rgb8(p.second) + [255]; return a
def label(key): return 'Copied pixels' if key == 'COPY' else key[3:] if key.startswith('my:') else dict(BUILTIN).get(key, 'No stamp')
def turned(p):
    """the chosen stamp the way it will be placed"""
    a = pixels(p.stamp_id, p)
    if a is None: return None
    return np.rot90(a[:, ::-1] if p.flip else a, p.rot)
def picture(a, n):
    """square n x n view on a checkerboard, floats 0..1"""
    H, W = a.shape[:2]; k = max(1, n // max(H, W)); f = max(1., max(H, W) / n); w, h = (W * k, H * k) if f == 1 else (int(W / f), int(H / f)); w, h = max(w, 1), max(h, 1)
    y, x = np.mgrid[0:n, 0:n]; g = np.where((x // max(n // 16, 1) + y // max(n // 16, 1)) % 2, .33, .24)[..., None]; out = np.concatenate([np.repeat(g, 3, 2), np.ones((n, n, 1))], 2).astype(np.float32)
    s = a[(np.arange(h) * H // h)][:, (np.arange(w) * W // w)].astype(np.float32) / 255; y0, x0 = (n - h) // 2, (n - w) // 2; q = out[y0:y0 + h, x0:x0 + w]; q[..., :3] = q[..., :3] * (1 - s[..., 3:]) + s[..., :3] * s[..., 3:]; return out
def icon(key, p):
    a = pixels(key, p)
    if a is None: return 0
    k = 'stamp|%s|%08x|%dx%d' % (key, zlib.crc32(a.tobytes()), *a.shape[:2]); I = pp().icons
    if k not in I: i = I.new(k); i.icon_size = (32, 32); i.icon_pixels_float = picture(a, 32).ravel(); i.image_size = (128, 128); i.image_pixels_float = picture(a, 128).ravel()
    return I[k].icon_id

# ---------------------------------------------------------------- the canvas window
def canvases(): return [i for i in bpy.data.images if i.pixelation_station.stamp_on]
def canvas_here(c):
    im = c.space_data.image if c.area and c.area.type == 'IMAGE_EDITOR' else None; return im if im and im.pixelation_station.stamp_on else None
def windows_with(img): return [(w, a) for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == 'IMAGE_EDITOR' and a.spaces.active.image == img]
def new_canvas(name, a, old=''):
    im = bpy.data.images.new('Stamp ' + name, a.shape[1], a.shape[0], alpha=True); session.POOL.pop(im.name, None); session.write(im, a); im.use_fake_user = True; im.pack(); q = im.pixelation_station; q.stamp_on = True; q.stamp_name = name; q.stamp_old = old; return im
def open_window(img):
    """show a stamp canvas in its own window, ready to paint"""
    if bpy.app.background or windows_with(img): return
    wm = bpy.context.window_manager; had = {w.as_pointer() for w in wm.windows}; bpy.ops.wm.window_new(); w = next((w for w in wm.windows if w.as_pointer() not in had), None)
    if w is None: return
    a = max(w.screen.areas, key=lambda a: a.width * a.height); a.type = 'IMAGE_EDITOR'; a.spaces.active.image = img; STATE['windows'].append(w.as_pointer()); n = img.name; tries = [0]
    def ready():                                                                                 # regions exist only after the window has been drawn
        try:
            tries[0] += 1; im = bpy.data.images.get(n); hit = windows_with(im) if im else []
            if not hit: return .1 if tries[0] < 5 and im else None
            w, a = hit[0]; sp = a.spaces.active; r = next(r for r in a.regions if r.type == 'WINDOW'); sp.show_region_ui = sp.show_region_toolbar = True; sp.display_channels = 'COLOR_ALPHA'
            ui = next((r for r in a.regions if r.type == 'UI'), None)
            with bpy.context.temp_override(window=w, area=a, region=r):
                if tries[0] == 1: bpy.ops.pixelation_station.start()
                bpy.ops.image.view_all(fit_view=True); side = (ui.width if ui else 0) + 60; bpy.ops.image.view_zoom_ratio(ratio=max(1, min(60, int(min((r.width - 2 * side) / im.size[0], (r.height - 60) / im.size[1])))))
            try: ui.active_panel_category = 'Pixelation Station'
            except AttributeError: pass                                                          # the sidebar is not open yet; the next try gets it
            a.tag_redraw()
        except Exception: pp().ERR.append(traceback.format_exc()); del pp().ERR[:-5]
        return .15 if tries[0] < 3 else None
    bpy.app.timers.register(ready, first_interval=.1)
def close_canvas(name):
    """close the window of a finished stamp and remove its picture from the file"""
    def go():
        try:
            im = bpy.data.images.get(name)
            if im is None: return
            for w, a in windows_with(im):
                if w.as_pointer() in STATE['windows'] and len(w.screen.areas) == 1 and len(bpy.context.window_manager.windows) > 1:
                    STATE['windows'].remove(w.as_pointer())
                    with bpy.context.temp_override(window=w): bpy.ops.wm.window_close()
                else: a.spaces.active.image = None
            s = session.POOL.pop(name, None)
            if session.S is s: session.S = None
            for L in (session.LOG, session.REDO):
                for g in L: g['names'] = [n for n in g['names'] if n != name]
                L[:] = [g for g in L if g['names']]
            for it in im.pixelation_station.layers: session.Session.drop_store(it)
            bpy.data.images.remove(im); pp().mark(bpy.context); pp().redraw()
            if not bpy.app.background: bpy.ops.ed.undo_push(message='Close stamp canvas')
        except Exception: pp().ERR.append(traceback.format_exc()); del pp().ERR[:-5]
    if bpy.app.background: go()
    else: bpy.app.timers.register(go, first_interval=.02)

class Op: bl_options = {'INTERNAL'}
class PXS_OT_stamp_use(Op, bpy.types.Operator):
    bl_idname = 'pixelation_station.stamp_use'; bl_label = 'Use Stamp'; key: StringProperty()
    @classmethod
    def description(cls, c, pr):
        a = pixels(pr.key, c.scene.pixelation_station); hover(c, pr.key)
        return 'Click to paint with this stamp' + ('.\n%d x %d pixels' % (a.shape[1], a.shape[0]) if a is not None else '')
    def execute(self, c):
        p = c.scene.pixelation_station
        if pixels(self.key, p) is None: self.report({'WARNING'}, 'Nothing copied yet' if self.key == 'COPY' else 'This stamp no longer exists'); return {'CANCELLED'}
        p.stamp_id = self.key; p.tool = 'STAMP'; m = pp()
        if c.area and c.area.type == 'VIEW_3D' and c.mode == 'OBJECT' and not m.tool_on(c) and m.active_canvas(c)[2]: bpy.ops.pixelation_station.start()
        m.redraw(); return {'FINISHED'}
class PXS_OT_stamp_new(Op, bpy.types.Operator):
    """Draw a new stamp on an empty canvas in its own window, with all paint tools"""
    bl_idname = 'pixelation_station.stamp_new'; bl_label = 'New Stamp'
    name: StringProperty(name='Name', default='My stamp', maxlen=60); w: IntProperty(name='Width', default=16, min=1, max=256); h: IntProperty(name='Height', default=16, min=1, max=256)
    def invoke(self, c, e): self.name = free('My stamp'); return c.window_manager.invoke_props_dialog(self, width=260)
    def draw(self, c): l = self.layout; l.use_property_split = True; l.prop(self, 'name'); r = l.column(align=True); r.prop(self, 'w'); r.prop(self, 'h')
    def execute(self, c): open_window(new_canvas(clean(self.name), np.zeros((self.h, self.w, 4), np.uint8))); return {'FINISHED'}
class PXS_OT_stamp_edit(Op, bpy.types.Operator):
    """Open this stamp on a canvas. Built-in stamps open as a copy"""
    bl_idname = 'pixelation_station.stamp_edit'; bl_label = 'Edit Stamp'; key: StringProperty()
    def execute(self, c):
        a = pixels(self.key, c.scene.pixelation_station); mine = self.key.startswith('my:')
        if a is None: self.report({'WARNING'}, 'This stamp no longer exists'); return {'CANCELLED'}
        n = self.key[3:] if mine else free(label(self.key)); im = next((i for i in canvases() if mine and i.pixelation_station.stamp_old == n), None) or new_canvas(n, a, n if mine else ''); open_window(im); return {'FINISHED'}
class PXS_OT_stamp_open(Op, bpy.types.Operator):
    """Show this canvas again"""
    bl_idname = 'pixelation_station.stamp_open'; bl_label = 'Open Canvas'; img: StringProperty()
    def execute(self, c):
        im = bpy.data.images.get(self.img)
        if im: open_window(im)
        return {'FINISHED'}
class PXS_OT_stamp_save(Op, bpy.types.Operator):
    """Save this canvas to your stamps"""
    bl_idname = 'pixelation_station.stamp_save'; bl_label = 'Save Stamp'; img: StringProperty(); close: BoolProperty()
    @classmethod
    def description(cls, c, pr): return 'Save to your stamps' + (' and close the canvas' if pr.close else ' and keep drawing')
    def execute(self, c):
        im = bpy.data.images.get(self.img) or canvas_here(c)
        if im is None: return {'CANCELLED'}
        s = session.POOL.get(im.name); q = im.pixelation_station
        if s: s.flush(True)
        a = s.out if s else session.read(im)
        if not a[..., 3].any(): self.report({'WARNING'}, 'The canvas is still empty'); return {'CANCELLED'}
        try: n = save(q.stamp_name, a, q.stamp_old if q.stamp_old in load() else '')
        except OSError as x: self.report({'ERROR'}, 'Could not save the stamp: %s' % x); return {'CANCELLED'}
        q.stamp_name = q.stamp_old = n; c.scene.pixelation_station.stamp_id = 'my:' + n
        if s: s.unsaved = False
        if self.close: close_canvas(im.name)
        self.report({'INFO'}, 'Saved stamp "%s"' % n); pp().redraw(); return {'FINISHED'}
class PXS_OT_stamp_discard(Op, bpy.types.Operator):
    """Close this canvas without saving what you drew since the last save"""
    bl_idname = 'pixelation_station.stamp_discard'; bl_label = 'Discard Canvas'; img: StringProperty()
    def invoke(self, c, e): return c.window_manager.invoke_confirm(self, e)
    def execute(self, c): close_canvas(self.img); return {'FINISHED'}
class PXS_OT_stamp_select(Op, bpy.types.Operator):
    """Save the pixels inside the selection box as a new stamp"""
    bl_idname = 'pixelation_station.stamp_select'; bl_label = 'Save as Stamp'
    name: StringProperty(name='Name', default='My stamp', maxlen=60); take: EnumProperty(name='Take', items=[('SEEN', 'What you see', 'All layers together'), ('LAYER', 'This layer only', 'Only what is painted on the active layer, so the stamp can be see-through')])
    def grab(self):
        s = session.S
        if s is None or s.sel is None or s.img is None: return None
        x0, y0, x1, y1 = s.sel_box; a = (s.cur if self.take == 'LAYER' and len(s.img.pixelation_station.layers) > 1 else s.out)[y0:y1, x0:x1].copy()
        m = a[..., 3] > 0
        if not m.any(): return a[:0]
        ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0)); return a[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]                 # cut off empty edges
    def invoke(self, c, e):
        a = self.grab()
        if a is None: self.report({'WARNING'}, 'Drag a box with the Select tool first'); return {'CANCELLED'}
        self.name = free('My stamp'); return c.window_manager.invoke_props_dialog(self, width=280)
    def draw(self, c):
        l = self.layout; l.use_property_split = True; l.prop(self, 'name')
        if session.S and session.S.img and len(session.S.img.pixelation_station.layers) > 1: l.prop(self, 'take')
        a = self.grab()
        if a is not None: l.label(text='%d x %d pixels' % (a.shape[1], a.shape[0]) if len(a) else 'Nothing is painted there on this layer', icon='NONE' if len(a) else 'ERROR')
    def execute(self, c):
        a = self.grab()
        if a is None or not len(a): self.report({'WARNING'}, 'Drag a box with the Select tool first' if a is None else 'Nothing is painted there'); return {'CANCELLED'}
        if max(a.shape[:2]) > MAX: self.report({'WARNING'}, 'A stamp can be at most %d pixels wide or high' % MAX); return {'CANCELLED'}
        try: n = save(self.name, a)
        except OSError as x: self.report({'ERROR'}, 'Could not save the stamp: %s' % x); return {'CANCELLED'}
        c.scene.pixelation_station.stamp_id = 'my:' + n; self.report({'INFO'}, 'Saved stamp "%s". Find it in the Stamps tab' % n); pp().redraw(); return {'FINISHED'}
class PXS_OT_stamp_rename(Op, bpy.types.Operator):
    """Give this stamp another name"""
    bl_idname = 'pixelation_station.stamp_rename'; bl_label = 'Rename Stamp'; key: StringProperty(options={'HIDDEN'}); name: StringProperty(name='Name', maxlen=60)
    def invoke(self, c, e): self.name = self.key[3:]; return c.window_manager.invoke_props_dialog(self, width=260)
    def draw(self, c): self.layout.prop(self, 'name')
    def execute(self, c):
        o = self.key[3:]
        if o not in load(): return {'CANCELLED'}
        try: n = save(self.name, LIB[o], o)
        except OSError as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        for i in canvases():
            if i.pixelation_station.stamp_old == o: i.pixelation_station.stamp_old = i.pixelation_station.stamp_name = n
        pp().redraw(); return {'FINISHED'}
class PXS_OT_stamp_delete(Op, bpy.types.Operator):
    """Delete this stamp from your library. This cannot be undone"""
    bl_idname = 'pixelation_station.stamp_delete'; bl_label = 'Delete Stamp'; key: StringProperty()
    def invoke(self, c, e): return c.window_manager.invoke_confirm(self, e, title='Delete "%s"?' % self.key[3:], message='It is removed from your stamps in every file.', confirm_text='Delete', icon='WARNING')
    def execute(self, c):
        n = self.key[3:]; p = c.scene.pixelation_station
        try:
            if n in load() and os.path.exists(path_of(n)): os.remove(path_of(n))
        except OSError as x: self.report({'ERROR'}, str(x)); return {'CANCELLED'}
        LIB.pop(n, None)
        if p.stamp_id == self.key: p.stamp_id = 'BIOHAZARD'
        pp().redraw(); return {'FINISHED'}
class PXS_OT_stamp_import(bpy.types.Operator, ImportHelper):
    """Add PNG pictures to your stamps"""
    bl_idname = 'pixelation_station.stamp_import'; bl_label = 'Import Stamps'; filter_glob: StringProperty(default='*.png', options={'HIDDEN'}); files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'}); directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN'})
    def execute(self, c):
        L = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]; n = 0
        for f in L:
            t = os.path.basename(f)
            try:
                try: a = read_png(f)
                except (ValueError, KeyError, IndexError, zlib.error):                          # unusual PNG: let Blender read it
                    im = bpy.data.images.load(f)
                    try:
                        if im.is_float or max(im.size) > MAX or not im.size[0]: raise ValueError('needs to be 8-bit and at most %d pixels' % MAX)
                        a = session.read(im)
                    finally: bpy.data.images.remove(im)
                if not a[..., 3].any(): raise ValueError('it is empty')
                k = save(os.path.splitext(t)[0], a); n += 1; c.scene.pixelation_station.stamp_id = 'my:' + k
            except (OSError, RuntimeError, ValueError) as x: self.report({'WARNING'}, '%s: %s' % (t, x))
        if n: self.report({'INFO'}, '%d stamp%s added' % (n, '' if n == 1 else 's'))
        pp().redraw(); return {'FINISHED'} if n else {'CANCELLED'}
class PXS_OT_stamp_folder(Op, bpy.types.Operator):
    """Open the folder with your stamps. They are normal PNG files, so you can back them up or share them"""
    bl_idname = 'pixelation_station.stamp_folder'; bl_label = 'Open Stamp Folder'
    def execute(self, c): bpy.ops.wm.path_open(filepath=folder()); return {'FINISHED'}
class PXS_OT_stamp_reload(Op, bpy.types.Operator):
    """Read the stamp folder again, after adding files to it yourself"""
    bl_idname = 'pixelation_station.stamp_reload'; bl_label = 'Refresh'
    def execute(self, c): load(True); pp().redraw(); return {'FINISHED'}

# ---------------------------------------------------------------- preview while the mouse is on a name
def hover(c, key):
    """Blender asks for the description when the mouse rests on a name: the one moment a panel tells us where the mouse is"""
    if bpy.app.background or c.window is None or c.area is None: return
    STATE['hover'] = dict(key=key, area=c.area.as_pointer(), win=c.window.as_pointer(), y=None, x=None, left=c.region.x if c.region and c.region.type == 'TEMPORARY' else None, run=(STATE['hover'] or {}).get('run', False))
    if not bpy.app.timers.is_registered(watch): bpy.app.timers.register(watch, first_interval=0.)
def watch():
    h = STATE['hover']
    try:
        if h and not h['run']:
            for w in bpy.context.window_manager.windows:
                if w.as_pointer() != h['win']: continue
                for a in w.screen.areas:
                    if a.as_pointer() == h['area']:
                        with bpy.context.temp_override(window=w, area=a, region=next(r for r in a.regions if r.type == 'WINDOW')): bpy.ops.pixelation_station.stamp_hover('INVOKE_DEFAULT')
    except Exception: pp().ERR.append(traceback.format_exc()); del pp().ERR[:-5]
class PXS_OT_stamp_hover(Op, bpy.types.Operator):
    """Follows the mouse while a stamp preview is shown"""
    bl_idname = 'pixelation_station.stamp_hover'; bl_label = 'Stamp Preview'
    def invoke(self, c, e):
        h = STATE['hover']
        if h is None: return {'CANCELLED'}
        self.area = c.area; h.update(run=True, x=e.mouse_x, y=e.mouse_y); c.window_manager.modal_handler_add(self); c.area.tag_redraw(); return {'RUNNING_MODAL'}
    def modal(self, c, e):
        h = STATE['hover']; k = c.preferences.system.ui_scale
        if h is None: return self.stop()
        if h['y'] is None: h['x'], h['y'], h['run'] = e.mouse_x, e.mouse_y, True; self.area.tag_redraw()                     # moved on to the next name
        elif e.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'} and (abs(e.mouse_y - h['y']) > 14 * k or abs(e.mouse_x - h['x']) > 160 * k) or e.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'ESC', 'WINDOW_DEACTIVATE'}: return self.stop()
        return {'PASS_THROUGH'}
    def stop(self):
        STATE['hover'] = None
        try: self.area.tag_redraw()
        except ReferenceError: pass
        return {'FINISHED', 'PASS_THROUGH'}
    def cancel(self, c): STATE['hover'] = None
def draw_hover():
    try:
        h = STATE['hover']; c = bpy.context
        if not h or h['y'] is None or c.area is None or c.area.as_pointer() != h['area']: return
        a = pixels(h['key'], c.scene.pixelation_station)
        if a is None: return
        k = c.preferences.system.ui_scale; r = c.region; ui = next((q for q in c.area.regions if q.type == 'UI'), None); H, W = a.shape[:2]; n = int(200 * k); z = max(1, n // max(H, W)); w, hh = (W * z, H * z) if max(H, W) <= n else (W * n // max(H, W), H * n // max(H, W)); pad = int(10 * k); txt = int(22 * k)
        right = min((ui.x if ui and ui.width > 1 else r.x + r.width) - r.x, (h['x'] if h['left'] is None else h['left']) - r.x) - int(16 * k); bw = max(w, int(110 * k)) + 2 * pad; bh = hh + 2 * pad + txt; x = max(right - bw, 4); y = int(min(max(h['y'] - r.y - bh / 2, 4), r.height - bh - 4)); q = zlib.crc32(a.tobytes())
        if not STATE['tex'] or STATE['tex'][0] != q: STATE['tex'] = (q, gpu.types.GPUTexture((W, H), format='RGBA8', data=gpu.types.Buffer('FLOAT', W * H * 4, (a.astype(np.float32) / 255).ravel())))
        gpu.state.blend_set('ALPHA'); f = gpu.shader.from_builtin('UNIFORM_COLOR'); f.bind()
        def box(x0, y0, x1, y1, col): f.uniform_float('color', col); batch_for_shader(f, 'TRI_FAN', {'pos': [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}).draw(f)
        box(x - 1, y - 1, x + bw + 1, y + bh + 1, (0, 0, 0, 1)); box(x, y, x + bw, y + bh, (.13, .13, .13, 1)); ix, iy = x + (bw - w) // 2, y + pad + txt; s = max(int(8 * k), 4); box(ix, iy, ix + w, iy + hh, (.2, .2, .2, 1)); f.uniform_float('color', (.3, .3, .3, 1)); T = []
        for j in range(0, hh, s):
            for i in range((j // s % 2) * s, w, 2 * s): x0, y0, x1, y1 = ix + i, iy + j, min(ix + i + s, ix + w), min(iy + j + s, iy + hh); T += [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]
        if T: batch_for_shader(f, 'TRIS', {'pos': T}).draw(f)
        g = gpu.shader.from_builtin('IMAGE'); g.bind(); t = STATE['tex'][1]
        try: t.filter_mode(False)
        except AttributeError: pass
        g.uniform_sampler('image', t); batch_for_shader(g, 'TRI_FAN', {'pos': [(ix, iy), (ix + w, iy), (ix + w, iy + hh), (ix, iy + hh)], 'texCoord': [(0, 0), (1, 0), (1, 1), (0, 1)]}).draw(g); gpu.state.blend_set('NONE')
        blf.size(0, 12 * k); blf.color(0, 1, 1, 1, 1); t = label(h['key'])
        while len(t) > 4 and blf.dimensions(0, t)[0] > bw - 2 * pad - 50 * k: t = t[:-2]
        blf.position(0, x + pad, y + pad, 0); blf.draw(0, t); z = '%d x %d' % (W, H); blf.color(0, .7, .7, .7, 1); blf.position(0, x + bw - pad - blf.dimensions(0, z)[0], y + pad, 0); blf.draw(0, z)
    except Exception: pp().ERR.append(traceback.format_exc()); del pp().ERR[:-5]
# ---------------------------------------------------------------- the stamp under the mouse
GHOST = {}
def ghost_shader():
    if 'sh' not in GHOST:
        i = gpu.types.GPUShaderCreateInfo(); v = gpu.types.GPUStageInterfaceInfo('pixelation_station_ghost'); v.smooth('VEC2', 'px'); i.push_constant('MAT4', 'mvp'); i.push_constant('FLOAT', 'alpha'); i.sampler(0, 'FLOAT_2D', 'img'); i.vertex_in(0, 'VEC3', 'pos'); i.vertex_in(1, 'VEC2', 'at'); i.vertex_out(v); i.fragment_out(0, 'VEC4', 'color')
        i.vertex_source('void main() { px = at; gl_Position = mvp * vec4(pos, 1.0); }')
        i.fragment_source('void main() { ivec2 p = ivec2(floor(px)); ivec2 n = textureSize(img, 0); if (p.x < 0 || p.y < 0 || p.x >= n.x || p.y >= n.y) { discard; } vec4 c = texelFetch(img, p, 0); if (c.a <= 0.0) { discard; } color = vec4(c.rgb, c.a * alpha); }')
        GHOST['sh'] = gpu.shader.create_from_info(i)
    return GHOST['sh']
def will_paint(a, s, h, p):
    """the part of a stamp that a click here really puts down: inside the selection and, with Lock transparency, on colored pixels"""
    lock = p.lock_alpha and (p.stamp_color or not p.use_bump)
    if (s.sel is None or not s.sel[h.y % s.H, h.x % s.W]) and not lock: return a
    x, y, w, k = session.footprint(h, (a.shape[1], a.shape[0])); a = a.copy(); Y, X = np.mgrid[y:y + k, x:x + w]; ok = (X >= 0) & (Y >= 0) & (X < s.W) & (Y < s.H); X, Y = X.clip(0, s.W - 1), Y.clip(0, s.H - 1)
    if s.sel is not None and s.sel[h.y % s.H, h.x % s.W]: ok &= s.sel[Y, X]
    if lock and len(s.img.pixelation_station.layers): ok &= s.cur[Y, X, 3] > 0
    a[~ok] = 0; return a
def ghost_faces(s, h, size, p, eye, ortho):
    """the faces the stamp lands on, with stamp pixels as texture coordinates. eye: camera position (or direction) in object space"""
    x, y, w, k = session.footprint(h, size); lo, hi = s.UV.min(1), s.UV.max(1); on = s.ok & (lo[:, 0] < x + w) & (hi[:, 0] > x) & (lo[:, 1] < y + k) & (hi[:, 1] > y); isl = s.home(h) if p.inside else -1
    if isl >= 0: on &= s.isl == isl
    i = np.flatnonzero(on)
    if not len(i): return None
    P = s.V[s.T[i]]; to = np.broadcast_to(np.array(eye), (len(i), 3)) if ortho else np.array(eye) - P.mean(1); side = (s.N[i] * to).sum(1); hit = side[i == h.tri]
    f = side > 0 if not len(hit) or hit[0] > 0 else side < 0; i, P, to = i[f], P[f], to[f]                 # only the side that is looked at
    if not len(i): return None
    o = np.argsort(-(to if not ortho else -P.mean(1) * np.array(eye)).sum(1) if ortho else -np.linalg.norm(to, axis=1)); return P[o].reshape(-1, 3).astype(np.float32), (s.UV[i][o].reshape(-1, 2) - (x, y)).astype(np.float32)
def ghost(c, a, pos, at, mvp, alpha):
    """draw stamp a on the given triangles; mvp leads to the clip space of the region"""
    q = zlib.crc32(a.tobytes()) ^ a.shape[1]
    if GHOST.get('key') != q: GHOST['key'] = q; GHOST['tex'] = gpu.types.GPUTexture((a.shape[1], a.shape[0]), format='RGBA8', data=gpu.types.Buffer('FLOAT', a.size, (a.astype(np.float32) / 255).ravel()))
    from mathutils import Matrix
    r = c.region; vp = gpu.state.viewport_get(); W, H = max(vp[2], 1), max(vp[3], 1); sx, sy = r.width / W, r.height / H; X0, Y0 = r.x - vp[0], r.y - vp[1]
    fit = Matrix(((sx, 0, 0, 2 * X0 / W + sx - 1), (0, sy, 0, 2 * Y0 / H + sy - 1), (0, 0, 1, 0), (0, 0, 0, 1)))                # the cursor is drawn over the whole window
    left = max([q.x + q.width for q in c.area.regions if q.type == 'TOOLS' and q.width > 1] + [r.x]); right = min([q.x for q in c.area.regions if q.type == 'UI' and q.width > 1] + [r.x + r.width])
    old = gpu.state.scissor_get(); gpu.state.scissor_test_set(True); gpu.state.scissor_set(left, r.y, max(right - left, 1), r.height); gpu.state.blend_set('ALPHA'); dep = gpu.state.depth_test_get(); gpu.state.depth_test_set('NONE')
    try: sh = ghost_shader(); b = batch_for_shader(sh, 'TRIS', {'pos': pos, 'at': at}); sh.bind(); sh.uniform_float('mvp', fit @ mvp); sh.uniform_float('alpha', alpha); sh.uniform_sampler('img', GHOST['tex']); b.draw(sh)
    except Exception: GHOST['bad'] = True; raise                                                # a graphics driver that cannot do this gets the outline instead
    finally: gpu.state.scissor_set(*old); gpu.state.scissor_test_set(False); gpu.state.blend_set('NONE'); gpu.state.depth_test_set(dep)
def ghost_flat(c, a, s, h, p):
    """the same in the Image Editor"""
    from mathutils import Matrix
    r = c.region; x, y, w, k = session.footprint(h, (a.shape[1], a.shape[0])); (x0, y0), (x1, y1) = [r.view2d.view_to_region(u / s.W, v / s.H, clip=False) for u, v in ((x, y), (x + w, y + k))]
    pos = np.array([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y0, 0), (x1, y1, 0), (x0, y1, 0)], np.float32); at = np.array([(0, 0), (w, 0), (w, k), (0, 0), (w, k), (0, k)], np.float32)
    ok = np.zeros(a.shape[:2], bool); ok[max(-y, 0):max(s.H - y, 0), max(-x, 0):max(s.W - x, 0)] = True; a = a.copy(); a[~ok] = 0
    ghost(c, a, pos, at, Matrix(((2 / r.width, 0, 0, -1), (0, 2 / r.height, 0, -1), (0, 0, 0, 0), (0, 0, 0, 1))), p.opacity)
def draw_canvas():
    """pixel grid and border of a stamp canvas"""
    try:
        c = bpy.context; im = canvas_here(c)
        if im is None: return
        W, H = im.size; r = c.region; t = r.view2d.view_to_region; (x0, y0), (x1, y1) = t(0, 0, clip=False), t(1, 1, clip=False); f = gpu.shader.from_builtin('UNIFORM_COLOR'); gpu.state.blend_set('ALPHA'); f.bind()
        if (x1 - x0) / W >= 6: L = [q for i in range(1, W) for q in ((x0 + (x1 - x0) * i / W, y0), (x0 + (x1 - x0) * i / W, y1))] + [q for i in range(1, H) for q in ((x0, y0 + (y1 - y0) * i / H), (x1, y0 + (y1 - y0) * i / H))]; f.uniform_float('color', (0, 0, 0, .3)); batch_for_shader(f, 'LINES', {'pos': L}).draw(f) if L else None
        f.uniform_float('color', (1, 1, 1, .8)); batch_for_shader(f, 'LINE_LOOP', {'pos': [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}).draw(f); gpu.state.blend_set('NONE')
    except Exception: pp().ERR.append(traceback.format_exc()); del pp().ERR[:-5]

# ---------------------------------------------------------------- interface
def keys(): return ([] if session.CLIP[0] is None else ['COPY']) + ['my:' + n for n in load()]
class PXS_PT_pick(bpy.types.Panel):
    """Choose a stamp. Rest the mouse on a name to see it large"""
    bl_idname = 'PXS_PT_pick'; bl_label = 'Stamps'; bl_space_type = 'TOPBAR'; bl_region_type = 'HEADER'; bl_ui_units_x = 11
    def draw(self, c):
        q = self.layout.column(align=True); p = c.scene.pixelation_station; K = [(k, label(k)) for k in keys()]
        for k, n in K + BUILTIN: q.operator('pixelation_station.stamp_use', text=n, icon_value=icon(k, p), depress=p.stamp_id == k).key = k
def ui_canvas(l, im):
    """save buttons of a stamp canvas"""
    q = im.pixelation_station; s = session.POOL.get(im.name); b = l.box(); b.label(text='Stamp canvas   %d x %d' % tuple(im.size) + (' *' if s and s.unsaved else ''), icon='IMAGE_DATA'); b.prop(q, 'stamp_name', text='Name'); r = b.row(align=True); r.scale_y = 1.3
    o = r.operator('pixelation_station.stamp_save', text='Save', icon='FILE_TICK'); o.img = im.name; o.close = False; o = r.operator('pixelation_station.stamp_save', text='Save and Close'); o.img = im.name; o.close = True; b.operator('pixelation_station.stamp_discard', text='Discard', icon='X').img = im.name
def ui_stamps(self, c):
    l = self.layout; p = c.scene.pixelation_station; im = canvas_here(c)
    if im: ui_canvas(l, im)
    r = l.row(align=True); r.scale_y = 1.3; r.operator('pixelation_station.stamp_new', icon='ADD'); q = r.row(align=True); q.enabled = bool(session.S and session.S.sel is not None); q.operator('pixelation_station.stamp_select', text='From Selection', icon='SELECT_SET')
    for i in canvases():
        if i != im: b = l.box().row(align=True); b.label(text='Open canvas: ' + i.pixelation_station.stamp_name, icon='GREASEPENCIL'); b.operator('pixelation_station.stamp_open', text='Show').img = i.name; b.operator('pixelation_station.stamp_discard', text='', icon='X').img = i.name
    a = pixels(p.stamp_id, p); b = l.box()
    if a is None: b.label(text='No stamp chosen')
    else: b.template_icon(icon_value=icon(p.stamp_id, p), scale=6); r = b.row(); r.label(text=label(p.stamp_id)); r.label(text='%d x %d' % (a.shape[1], a.shape[0])); r = b.row(align=True); r.prop(p, 'rot'); r.prop(p, 'flip', toggle=True); pp().ui_relief(b.column(align=True), p)
def row(l, k, p, n):
    r = l.row(align=True); r.operator('pixelation_station.stamp_use', text=n, icon_value=icon(k, p), depress=p.stamp_id == k).key = k; r.operator('pixelation_station.stamp_edit', text='', icon='GREASEPENCIL').key = k; return r
def ui_mine(self, c):
    l = self.layout; p = c.scene.pixelation_station; q = l.column(align=True); load()
    if session.CLIP[0] is not None: row(q, 'COPY', p, 'Copied pixels')
    for n in LIB: k = 'my:' + n; r = row(q, k, p, n); r.operator('pixelation_station.stamp_rename', text='', icon='SORTALPHA').key = k; r.operator('pixelation_station.stamp_delete', text='', icon='TRASH').key = k
    if not LIB: q.label(text='None yet. Make one with New Stamp,'); q.label(text='or select pixels and save them.')
    r = l.row(align=True); r.operator('pixelation_station.stamp_import', text='Import PNG', icon='IMPORT'); r.operator('pixelation_station.stamp_folder', text='', icon='FILE_FOLDER'); r.operator('pixelation_station.stamp_reload', text='', icon='FILE_REFRESH')
def ui_builtin(self, c):
    q = self.layout.column(align=True); p = c.scene.pixelation_station
    for k, n in BUILTIN: row(q, k, p, n)
UI = []
for sp, tag in (('VIEW_3D', 'V'), ('IMAGE_EDITOR', 'I')):
    for n, lab, fn in (('stamps', 'Stamps', ui_stamps), ('mine', 'My Stamps', ui_mine), ('builtin', 'Built-in Stamps', ui_builtin)):
        UI.append(type('PXS_PT_%s_%s' % (n, tag), (bpy.types.Panel,), {'bl_label': lab, 'bl_space_type': sp, 'bl_region_type': 'UI', 'bl_category': 'Stamps', 'bl_idname': 'PXS_PT_%s_%s' % (n, tag), 'draw': fn}))
CLASSES = [PXS_OT_stamp_use, PXS_OT_stamp_new, PXS_OT_stamp_edit, PXS_OT_stamp_open, PXS_OT_stamp_save, PXS_OT_stamp_discard, PXS_OT_stamp_select, PXS_OT_stamp_rename, PXS_OT_stamp_delete, PXS_OT_stamp_import, PXS_OT_stamp_folder, PXS_OT_stamp_reload, PXS_OT_stamp_hover, PXS_PT_pick] + UI
def stop():
    GHOST.clear(); STATE.update(loaded=False, hover=None, tex=None); STATE['windows'].clear(); LIB.clear()
    if bpy.app.timers.is_registered(watch): bpy.app.timers.unregister(watch)
