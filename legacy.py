# SPDX-License-Identifier: GPL-3.0-or-later
"""Files painted with versions before 0.13, their stamps and the old install itself are taken over here. OLD is the ID those files store their layers under: do not change it."""
import bpy, os, shutil, sys
from . import session

OLD, NEW = 'pixel_painter', 'pixelation_station'
KEYS = ('_maps', '_unwrap')

def group(i):
    """the raw data the old add-on left on a datablock, if any"""
    if hasattr(i, 'bl_system_properties_get'):                                                    # Blender 5 keeps add-on data apart from custom properties
        g = i.bl_system_properties_get(); g = g.get(OLD) if g is not None else None
        if g is not None: return g
    try: g = i.get(OLD)
    except TypeError: return None
    return g if hasattr(g, 'keys') else None

def copy(a, b):
    """every stored value of one property group into another of the same type"""
    for p in a.bl_rna.properties:
        k = p.identifier
        if k == 'rna_type' or not a.is_property_set(k): continue
        if p.type == 'COLLECTION':
            t = getattr(b, k); t.clear()
            for x in getattr(a, k): copy(x, t.add())
        elif not p.is_readonly: setattr(b, k, getattr(a, k))

def pending():
    return [i for c in (bpy.data.images, bpy.data.scenes) for i in c if not i.library and group(i) is not None], [(i, i, OLD + k) for i in bpy.data.images if not i.library for k in KEYS if OLD + k in i.keys()], [m for m in bpy.data.materials if not m.library and OLD + '_alpha' in m.keys()]

def move():
    """take over what the old add-on stored in this file. Returns how many things moved"""
    if hasattr(bpy.types.Image, OLD): return 0                                                     # the old add-on is still running
    data, texts, mats = pending()
    if not (data or texts or mats): return 0
    main = sys.modules[__package__]; was = session.QUIET[0]; session.QUIET[0] = True
    try:
        if data:
            setattr(bpy.types.Image, OLD, bpy.props.PointerProperty(type=main.PXS_Image)); setattr(bpy.types.Scene, OLD, bpy.props.PointerProperty(type=main.PXS_Scene))
            try:
                for i in data:
                    n = getattr(i, NEW); fresh = isinstance(i, bpy.types.Scene) or not (len(n.layers) or n.stamp_on)
                    if fresh: copy(getattr(i, OLD), n)
                    i.property_unset(OLD)
            finally: delattr(bpy.types.Image, OLD); delattr(bpy.types.Scene, OLD)
            for i in data:                                                                        # whatever an unset leaves behind
                for box in (i.bl_system_properties_get() if hasattr(i, 'bl_system_properties_get') else None, i):
                    try:
                        if box is not None and OLD in box: del box[OLD]
                    except TypeError: pass
        for i, _, k in texts:
            q = NEW + k[len(OLD):]
            if q not in i.keys(): i[q] = i[k]
            del i[k]
        for m in mats: m[NEW + '_alpha'] = m[OLD + '_alpha']; del m[OLD + '_alpha']
    finally: session.QUIET[0] = was
    return len(data) + len(texts) + len(mats)

def stamps(new):
    """your stamps from the old add-on's folder, once"""
    if os.path.isdir(new): return
    for old in (os.path.join(os.path.dirname(os.path.dirname(new)), OLD, 'stamps'), os.path.join(bpy.utils.user_resource('CONFIG'), OLD + '_stamps')):
        if os.path.isdir(old) and os.path.normpath(old) != os.path.normpath(new): shutil.copytree(old, new); return

def retire():
    """switch the old add-on off, so there are not two of everything"""
    import addon_utils
    for a in [a.module for a in bpy.context.preferences.addons]:
        if a.split('.')[-1] == OLD: addon_utils.disable(a, default_set=True)

def tools():
    """files saved with the old tool active"""
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type not in {'VIEW_3D', 'IMAGE_EDITOR'}: continue
            t = w.workspace.tools.from_space_view3d_mode('OBJECT', create=False) if a.type == 'VIEW_3D' else w.workspace.tools.from_space_image_mode('PAINT', create=False)
            if t is None or not t.idname.startswith(OLD + '.') or a.type == 'VIEW_3D' and bpy.context.mode != 'OBJECT': continue
            r = next((r for r in a.regions if r.type == 'WINDOW'), None)
            with bpy.context.temp_override(window=w, area=a, region=r): bpy.ops.wm.tool_set_by_id(name=t.idname.replace(OLD, NEW, 1))
