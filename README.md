# Pixel Painter

A Blender add-on for painting pixel art textures directly on low-poly models. Every brush pixel is one texture pixel, with no blur and no soft edges.

**Current version: 0.11.0** | Blender 4.2 or newer (tested in 4.2, 5.1 and 5.3.1) | [Changelog](CHANGELOG.md)

## Install

1. Download [`dist/pixel_painter-0.11.0.zip`](dist/pixel_painter-0.11.0.zip), or use **Code > Download ZIP** on this page. Don't unzip it.
2. Drag the zip from your Downloads folder into the Blender window and confirm with **OK**.
3. In the 3D View press **N** and open the **Pixel Painter** tab.

The version you have is shown at the top of the Pixel Painter and Stamps tabs.

Updating works the same way: drop the new zip into Blender. Your painting, layers and stamps stay; the undo history starts fresh.

If your browser unzips downloads by itself, turn that off or use the zip from the trash. You can also install through **Edit > Preferences > Get Extensions**, arrow menu at the top right, **Install from Disk**.

## Quick start

1. Select a model in Object Mode.
2. If it already has a texture, press **Start Painting**. If not, press **Quick Setup** first: it makes pixel-aligned UVs, a texture and a material.
3. Press **Flat View** to see the colors without lighting.
4. Press **Save PNG** to write the texture for your game engine.

## Features

### Painting
- Paint in the 3D View or in the Image Editor
- One drag can run across several models with the pencil, eraser, shade, normal and line tools, and may start in empty space
- Outline that shows exactly which pixels the brush will hit, on any model you can paint
- Square and round brushes, 1 to 64 px, with opacity
- Patterns: solid, checker, 12%, 25% and 75% dots, lines
- **Stay on this piece** locks painting to the active object; other objects are left alone even when a stroke runs over them
- **Stop at panel edges** keeps the brush from spilling onto unrelated parts of the texture
- **Lock transparency** repaints only pixels that already have color
- Optional pixel grid drawn on the model
- Padding around every UV piece is filled as you paint, so no seams show, and it never covers another model's pixels

### Tools
| Tool | Key | What it does |
|---|---|---|
| Pencil | B | Draws pixels |
| Eraser | E | Erases to transparent, showing the layer below |
| Line | L | Straight line |
| Rectangle | U | Outline or filled |
| Ellipse | O | Outline or filled |
| Fill | G | Connected area, same color everywhere, or the whole piece |
| Shade | H | Left button lighter, right button darker, within a color family |
| Normal | J | Like Shade, for the normal map: left button raises, right button presses in |
| Stamp | K | Places one of your stamps, a built-in one (biohazard, bolt, bolted plate, vent, hazard stripes, arrow) or copied pixels |
| Pick | I | Picks a color (Alt+click works in every tool) |
| Select | M | Box selection; painting stays inside it |

### Stamps
- Their own **Stamps** tab in the sidebar of the 3D View and Image Editor
- **New Stamp** opens a canvas in its own window, where every paint tool, layers, colors and undo work
- **Save as Stamp** turns the pixels in a selection into a stamp: what you see, or only the active layer for see-through stamps
- Rest the mouse on a stamp's name to see it large, in the tab and in the Brush panel's list
- Edit, rename and delete your stamps; built-in ones open as a copy
- The stamp itself shows under your mouse before you click, laid onto the surface with its turn, flip and opacity
- Import PNG pictures (8-bit, up to 512 px)
- Your stamps are plain PNG files in a personal folder, available in every .blend and kept when you update the add-on
- Unfinished canvases are kept in the .blend when you save it

### Roughness, metallic and emission
- Sliders under Opacity, each with its own on/off box, for pencil, line, rectangle, ellipse, fill and stamp
- Painted together with the color in one stroke and one undo step, or on their own with **Paint color too** off
- Uses the textures your material already has, including packed ORM maps (green = roughness, blue = metallic); ambient occlusion is left alone
- Makes missing textures by itself, starting from the material's current values, so nothing changes until you paint
- Emission glows in the brush color; 0 removes glow
- Save PNG can save the painted maps next to the color texture

### Symmetry
- Paint both sides at once across X, Y, Z or any mix, with every painting tool: pencil, eraser, line, rectangle, ellipse, fill, shade, normal and stamp, including roughness, metallic, emission and normals
- Works on the 3D surface, not on the texture: UVs can be laid out differently on each side
- Copes with bent and damaged models that only roughly match
- Reaches a separate object on the other side, with its own texture (turn on **Stay on this piece** to prevent that)
- Stamps are flipped as in a real mirror
- Center: object origin, middle of the object, 3D cursor (with its rotation) or world center
- Shows the mirror in the 3D View, an outline of the brush or stamp on the other side, and how much of the object has a match
- One undo step for all sides
- In the Image Editor it mirrors on the model as well; on a stamp canvas it flips the picture

### Normal brush
- Works like Shade: left button raises, right button presses in, one step per stroke, up to a limit so it never flips inside out
- **Strength** sets how far one stroke goes; size, shape, patterns and mirror work as with the other brushes
- Whole-pixel edges that match the texture, added on top of the normal map you already have; colors are not touched
- **Show Normals** shows the model in plain grey, so only the relief is visible. Click again to return to the view you had
- **Use a Stamp** (or the **Normal** box of the Stamp tool) raises or presses in the shape of any stamp, with or without its colors. The height can come from its shape, its brightness or both
- Makes a normal map if the material has none, and follows the Normal Map node's OpenGL or DirectX setting
- Relief never makes a false edge at UV seams
- Belongs to the layer it is painted on, like everything else

### Colors
- Main and second color on the left and right mouse buttons
- 36-color starter palette and a grey palette
- **Add** and **Remove** single colors; the highlighted swatch is the one Remove takes out. Painted pixels keep their color
- Load palettes from `.hex`, `.gpl`, `.pal`, `.txt` and `.png`; save as `.hex`
- Build a palette from the colors in your texture
- Shade finds color families in the palette by itself and stops at their darkest and lightest color

### Layers
- Add, delete, duplicate, reorder, merge down, hide, lock, rename
- Opacity and blend modes: normal, multiply, screen, add, overlay
- Roughness, metallic, emission and normals belong to the layer they were painted on: hiding, fading, moving, merging, duplicating, deleting and erasing a layer applies to them too (blend modes only affect color)
- The material's original roughness, metallic, emission and normal textures belong to the bottom layer, so hiding or deleting **Base** takes them along. A map shared by models with different color textures joins only once you paint on it
- New layers start fully transparent, and empty pixels show as see-through on the model. For this the texture's alpha is connected to the material only while something is empty; materials with their own alpha setup are left alone
- Saved inside the `.blend`, and they come along when you append or duplicate a model
- Changes made to the texture in other tools are kept as a separate layer (textures up to 1024 x 1024)

### UVs
- **Snap to Grid** lines UVs up with the texture's pixels: every corner, or whole pieces that keep their shape
- Snaps all selected models, or only the selected faces in Edit Mode
- **Pixel size** when unwrapping: *Exact size* gives every pixel exactly the pixels per meter you type; *Fit whole pixels* stretches each piece a little for clean edges
- **Follow the faces**: for rings, tubes, balls and other models made of neat rows of four-sided faces. Pixels run straight along the rows; they get a little narrower where the model does, like on the inside of a ring
- **Auto Seams** marks good seams for you on round and odd shapes (up to 20,000 faces): few cuts, away from the front, mirrored on symmetric models. Then use Pixel Unwrap with *My seams*
- **Middle** when unwrapping with *My seams*: the center line of a symmetric model lands exactly between two pixels, or through one, and both sides get mirrored grids
- **Line Up Pixels** makes rows and columns run straight across dents and folds: bent areas become one connected piece with whole pixels in every patch, while flat pieces keep every pixel. Works on all bent areas, or only the selected faces in Edit Mode, and your painting, layers and maps move along
- **Pixel Unwrap** lays a model out on the pixel grid by flat areas or along your marked seams, at the pixels per meter you choose
- Pixel Unwrap can move your painting, layers and the normal, ORM and emissive maps to the new UVs. They go into new textures; the old ones stay in the file
- Shows how many UV corners are on the grid

### Undo and saving
- One undo history for all models, newest stroke first
- Ctrl+Z also undoes strokes while other Blender tools are active
- Adding, deleting, moving and merging layers can be undone too
- Unfinished strokes cancel with Esc
- Painting is packed into the `.blend` on save and included in Blender's auto-save
- **Save PNG** writes the exact pixels, with no color conversion

## Other shortcuts

| Key | Does |
|---|---|
| Left / right button | Main / second color |
| [ and ] | Brush size |
| X | Swap colors |
| Ctrl+C, Ctrl+X, Delete, Ctrl+D | Copy, cut, clear, deselect the selection |
| Ctrl+Z, Ctrl+Shift+Z | Undo, redo |

On palette swatches: click sets the main color, Shift+click the second, Ctrl+click removes it.

## Good to know

- The PNG on disk only changes when you press Save PNG.
- Roughness, metallic, emission and normals show in Material Preview and Rendered, not in Flat View.
- The normal brush needs a tangent space normal map connected directly to a Normal Map node.
- Unreal Engine expects DirectX normal maps: for a saved OpenGL map, turn on **Flip Green Channel** in the texture's settings.
- Pieces that share UV space change together. Pixel Unwrap gives each its own space.
- Snapping UVs can shift paint by up to half a pixel.
- A model without a color texture blocks the brush.
- Textures linked from another file can't be painted; open the original file instead.

## Not supported yet

Curves, layer masks and groups, dragging a selection to move it, UDIM textures, textures over 4096 px, direct engine export.

## Building the zip

From the `pixel_painter` folder:

```
blender --command extension build --output-dir ../dist
```

## License

[GPL-3.0-or-later](LICENSE)
