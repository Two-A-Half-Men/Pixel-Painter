# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds (or makes) the roughness, metallic and emission textures of a material, so the brush can paint them together with the color."""
import bpy, os, re, numpy as np
from . import session

KINDS = [('rough', 'Roughness', 'Roughness'), ('metal', 'Metallic', 'Metallic'), ('emit', 'Emission', 'Emission Color')]        # setting, label, shader input
ALL = KINDS + [('bump', 'Normal', 'Normal')]

def shader(mat): return next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None) if mat and mat.node_tree else None
def source(sock):
    """node and socket that feed an input, looking through reroutes"""
    for _ in range(50):
        if not sock.links: return None, None
        l = sock.links[0]
        if l.from_node.type != 'REROUTE': return l.from_node, l.from_socket
        sock = l.from_node.inputs[0]
    return None, None
def find(mat, kind, canvas):
    """(image, channels) of a map, None when the input is free, or a text saying why it cannot be painted"""
    b = shader(mat); lab, inp = next((l, i) for k, l, i in ALL if k == kind)
    if b is None: return '%s needs a Principled BSDF material' % lab
    s = b.inputs.get(inp) or b.inputs.get('Emission')
    if s is None: return '%s is not part of this material' % lab
    n, o = source(s); ch = (0, 1, 2)
    if kind == 'bump':
        s, k = bump_input(b); n, o = source(s)
        if k is not None:
            if k.space != 'TANGENT': return 'The normal map of this material is not a tangent space map'
            n, o = source(k.inputs['Color'])
        elif n is not None: return 'Normal comes from other nodes in this material, not directly from a normal map'
    if n is None: return None
    if n.type in {'SEPARATE_COLOR', 'SEPRGB'} and getattr(n, 'mode', 'RGB') == 'RGB' and kind != 'emit': ch = (min(list(n.outputs).index(o), 2),); n, o = source(n.inputs[0])
    if n is None or n.type != 'TEX_IMAGE' or n.image is None: return '%s comes from other nodes in this material, not directly from a texture' % lab
    i = n.image
    if i == canvas: return '%s uses the color texture itself' % lab
    if i.library or i.source not in {'FILE', 'GENERATED'} or i.is_float or i.channels != 4 or not i.size[0] or max(i.size) > 4096: return 'The %s texture %s cannot be painted (it needs to be a normal 8-bit image)' % (lab.lower(), i.name)
    return i, ch
def bump_input(b):
    """where a normal map plugs in (behind Bump nodes, if any) and the Normal Map node that is there"""
    s = b.inputs['Normal']; n = source(s)[0]
    while n is not None and n.type == 'BUMP': s = n.inputs['Normal']; n = source(s)[0]
    return s, n if n is not None and n.type == 'NORMAL_MAP' else None
def fresh(name):
    k = name; i = 2; b, x = os.path.splitext(name)
    while k in bpy.data.images: k = '%s_%d%s' % (b, i, x); i += 1
    return k
def make(mat, kinds, node):
    """add the missing textures. They start with the values the material has now, so nothing changes until you paint"""
    canvas = node.image; W, H = canvas.size; nt = mat.node_tree; b = shader(mat); n, x = os.path.splitext(canvas.name)
    if x.lower() not in {'.png', '.tga', '.jpg', '.tif', '.bmp'}: n, x = canvas.name, ''
    n = re.sub(r'(?i)_(BC|BaseColor|Base_Color|Albedo|Diffuse|D|Color|Col)(?=_|$)', '', n, count=1); at = node.inputs['Vector'].links[0].from_socket if node.inputs['Vector'].links else None
    def tex(name, fill, y, color):
        i = bpy.data.images.new(fresh(name + (x or '.png')), W, H, alpha=True)
        if not color: i.colorspace_settings.name = 'Non-Color'
        a = np.empty((H, W, 4), np.uint8); a[:] = [int(round(min(max(v, 0), 1) * 255)) for v in fill] + [255]; session.write(i, a); i.pack(); t = nt.nodes.new('ShaderNodeTexImage'); t.image = i; t.interpolation = 'Closest'; t.location = (node.location.x, node.location.y + y); t.label = name.rsplit('_', 1)[-1]
        if at: nt.links.new(at, t.inputs['Vector'])
        return t
    keep = nt.nodes.active; val = lambda k: float(b.inputs[k].default_value)
    if 'rough' in kinds and 'metal' in kinds:
        t = tex(n + '_ORM', (1, val('Roughness'), val('Metallic')), -300, False); s = nt.nodes.new('ShaderNodeSeparateColor'); s.location = (t.location.x + 280, t.location.y); nt.links.new(t.outputs[0], s.inputs[0]); nt.links.new(s.outputs[1], b.inputs['Roughness']); nt.links.new(s.outputs[2], b.inputs['Metallic'])
    else:
        for k, inp, suf in (('rough', 'Roughness', '_R'), ('metal', 'Metallic', '_M')):
            if k in kinds: t = tex(n + suf, (val(inp),) * 3, -300, False); nt.links.new(t.outputs[0], b.inputs[inp])
    if 'emit' in kinds:
        e = b.inputs.get('Emission Color') or b.inputs['Emission']; st = b.inputs.get('Emission Strength'); on = st is None or float(st.default_value) > 0; c = list(e.default_value)[:3] if on else (0, 0, 0)
        g = [12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055 for v in c]; t = tex(n + '_E', g, -600, True); nt.links.new(t.outputs[0], e)
        if st is not None and not st.links and not on: st.default_value = 1.
    if 'bump' in kinds:
        s, k = bump_input(b); t = tex(n + '_N', (128 / 255, 128 / 255, 1), -900, False)
        if k is None: k = nt.nodes.new('ShaderNodeNormalMap'); k.location = (t.location.x + 280, t.location.y); nt.links.new(k.outputs[0], s)
        nt.links.new(t.outputs[0], k.inputs['Color'])
    nt.nodes.active = keep
def targets(mat, node, want):
    """want: {kind: value}. Returns [(image name, channels, value or None for 'brush color x value', value)] and a list of problems"""
    if not want: return [], []
    if mat is None or mat.library: return [], ['This material cannot be changed']
    f = {k: find(mat, k, node.image) for k in want}; miss = [k for k in want if f[k] is None]
    if miss: 
        make(mat, miss, node); f.update({k: find(mat, k, node.image) for k in miss})
    if 'emit' in want and not isinstance(f['emit'], str):
        st = shader(mat).inputs.get('Emission Strength')
        if st is not None and not st.links and float(st.default_value) <= 0: st.default_value = 1.
    out = []
    for k in want:
        if isinstance(f[k], str): continue
        if k == 'bump': out.append((f[k][0].name, 'RELIEF', getattr(bump_input(shader(mat))[1], 'convention', 'OPENGL') == 'DIRECTX', want[k] if isinstance(want[k], tuple) else (want[k], 'SHAPE', 0, 0)))
        else: out.append((f[k][0].name, f[k][1], k == 'emit', float(want[k])))
    return out, [v for v in f.values() if isinstance(v, str)]
def layout(canvas, node_of):
    """every map that goes with this color texture: {image name: color of a texel where nothing is painted}. Maps shared with another color texture are left out"""
    out = {}; other = set(); done = set()
    for ob in bpy.data.objects:
        if ob.type != 'MESH' or not ob.users_scene: continue
        for m in (k.material for k in ob.material_slots):
            if m is None or m.name in done or m.library: continue
            done.add(m.name); n = node_of(m)
            if n is None: continue
            if n.image != canvas: other |= {k.image.name for k in m.node_tree.nodes if k.type == 'TEX_IMAGE' and k.image}; continue
            for k, _, _ in ALL:
                f = find(m, k, canvas)
                if not isinstance(f, tuple): continue
                c = out.setdefault(f[0].name, [255, 255, 255]); v = dict(rough=(128,) * 3, metal=(0,) * 3, emit=(0,) * 3, bump=(128, 128, 255))[k]
                for i in f[1]: c[i] = v[i]
    return {n: tuple(c) for n, c in out.items() if n not in other}
def used_by(ob, canvas, node_of):
    """images of all these maps that this object really has"""
    out = []
    for m in ob.material_slots:
        n = node_of(m.material)
        if n is None or n.image != canvas: continue
        for k, _, _ in ALL:
            f = find(m.material, k, canvas)
            if isinstance(f, tuple) and f[0] not in out: out.append(f[0])
    return out
