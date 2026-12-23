# Pixelation Station

<a href="https://www.paypal.com/donate/?business=8H63BATWDPTWC&amp;no_recurring=0&amp;item_name=Supports%20development%20of%20Pixelation%20Station%2C%20a%20free%20Blender%20add-on.%20Anything%20is%20very%20much%20appreciated%21&amp;currency_code=USD"><img src="docs/donate.svg" alt="Donate with PayPal" width="250" height="48"></a>

Pixelation Station is free, and tips of any size support its development. They're not tax-deductible and don't unlock extra features.

A Blender add-on for painting pixel art textures directly on low-poly models. Every brush pixel is one texture pixel, with no blur and no soft edges.

**Current version: 0.16.0** | Blender 4.2 or newer (tested in 4.2, 5.1 and 5.3.1) | [Guide](#guide-where-to-use-each-feature) | [Changelog](CHANGELOG.md)

## Install

1. Download [`dist/pixelation_station-0.16.0.zip`](dist/pixelation_station-0.16.0.zip), or use **Code > Download ZIP** on this page. Don't unzip it.
2. Drag the zip from your Downloads folder into the Blender window and confirm with **OK**.
3. In the 3D View press **N** and open the **Pixelation Station** tab.

The version you have is shown at the top of the Pixelation Station and Stamps tabs.

Updating works the same way: drop the new zip into Blender. Your painting, layers and stamps stay; the undo history starts fresh.

If your browser unzips downloads by itself, turn that off or use the zip from the trash. You can also install through **Edit > Preferences > Get Extensions**, arrow menu at the top right, **Install from Disk**.

## Quick start

1. Select a model in Object Mode.
2. If it already has a texture, press **Start Painting**. If not, press **Quick Setup** first: it makes pixel-aligned UVs, a texture and a material.
3. Press **Flat View** to see the colors without lighting.
4. Press **Save PNG** to write the texture for your game engine.

## Guide: where to use each feature

### Step 1: pick how to unwrap

This matters most for how clean your pixels look. The checkered squares below are single texture pixels.

![Box with Flat areas, monkey head with Auto Seams, ring with Follow the faces](docs/unwrap-modes.png)

| Your model | Use | Examples |
|---|---|---|
| Flat sides and hard corners | **Pixel Unwrap** > **Flat areas** | Crates, trucks, buildings, doors, consoles, plain cylinders |
| Neat rows of four-sided faces | **Pixel Unwrap** > **Follow the faces** | Rings, tires, bent pipes, hoses, balls |
| Round with no clear rows | **Auto Seams**, then **Pixel Unwrap** > **My seams** | Heads, creatures, rocks, helmets |
| Flat panels with dents or folds | **Flat areas**, then **Line Up Pixels** | Wrecked cars, bent sheet metal, crumpled roofs |

The wrong choice is easy to spot: the pixels look shuffled. The same ring, unwrapped two ways:

![Ring with Flat areas next to the same ring with Follow the faces](docs/wrong-mode.png)

If the model has no texture yet, **Quick Setup** makes one and unwraps by flat areas or by following the faces. For heads and creatures, run Auto Seams and Pixel Unwrap after it.

To put several models on one texture, select them all before you press **Pixel Unwrap** or **Quick Setup**.

### Step 2: pick the unwrap settings

| Setting | Choose | When |
|---|---|---|
| **Pixels per meter** | The same number on every model | Always, so pixels are the same size across your game. 12 is chunky; 32 or more is finer |
| **Pixel size** | **Fit whole pixels** | Boxes and panels: edges end cleanly on a pixel |
| | **Exact size** | Models that must match others exactly. Edges may cut through a pixel |
| **Middle** | **Between two pixels** | Faces and vehicles you paint with symmetry |
| | **Through a pixel** | You want a stripe or nose line one pixel wide down the center |
| **Aim for** (Auto Seams) | **Balanced** | Most models |
| | **Even pixels** | Pixel size matters more than a few extra cuts |
| | **Long lines** | You want as few breaks as possible and can accept stretched pixels |

Dents are the job of **Line Up Pixels**. It makes the rows run straight through them:

![Dented panel before and after Line Up Pixels](docs/line-up.png)

### Step 3: paint

| I want to... | Use | Example |
|---|---|---|
| Block in the base colors | **Fill**, whole piece | One click per truck panel |
| Draw panel lines and trim | **Line** and **Rectangle** | Door outlines, window frames |
| Add shadows and highlights | **Shade** | Darken under a ledge, brighten a top edge |
| Add rust, dirt or wear | **Pencil** with a dot pattern, on its own layer | 25% dots around the wheel arches |
| Make bolts, rivets or grooves look deep | **Normal** | Press in panel gaps, raise bolt heads |
| Repeat a detail | **Stamp** | Vents, warning signs, bolted plates |
| Raise a detail without coloring it | **Normal** > **Use a Stamp** | An embossed logo |
| Make something shiny or metal | **Roughness** and **Metallic** sliders | Chrome trim, wet paint, bare steel |
| Make something glow | **Emission** slider | Headlights, screens, warning lights |
| Paint both sides at once | **Symmetry** X, Y or Z | Faces, vehicles, armor |
| Keep a stroke off nearby objects | **Stay on this piece** | Painting a door without touching the frame |
| Keep a stroke inside one panel | **Stop at panel edges** | Coloring up to a seam |
| Recolor what is already painted | **Lock transparency** | Changing the color of a decal |
| Change a whole layer at once | **Filters** tab | Grime or worn edges on a new layer, matching a picture to your palette |

### Step 4: use layers for things you may change

- **Base:** the main colors.
- **Dirt or damage:** above Base, so you can fade or hide it.
- **Decals:** signs and markings, easy to swap for another version.
- **Lights:** glow on its own layer, so you can hide it to get an unlit version.

Each layer keeps its own roughness, metallic, emission and normals. Hide a layer and all of it goes away.

### Example: a sci-fi truck

1. **Quick Setup** at 12 pixels per meter, with **Follow the faces** off.
2. **Line Up Pixels** on the dented parts only: select those faces in Edit Mode first.
3. **Fill** the panels, then draw the trim with **Line** and **Rectangle**.
4. **Normal** brush for panel gaps, and the bolt stamp for rivets.
5. A new layer for the biohazard **Stamp**.
6. A new layer for the headlights, with **Emission** up.
7. A new layer for grime, using the pencil with 25% dots.
8. **Show Normals** to check the relief, then **Save PNG**.

### Example: a creature head

1. **Quick Setup**, then **Auto Seams** on **Balanced**.
2. **Pixel Unwrap** with **My seams** and **Middle** on **Between two pixels**.
3. Turn on **Symmetry X** and paint the eyes, brows and mouth.
4. Turn symmetry off for scars and spots, so the face doesn't look copied.

### Example: a tire or a pipe

1. **Quick Setup** with **Follow the faces** on. It turns itself on for models made of neat rows.
2. Draw straight around it with **Line**. The rows are already lined up.
3. **Normal** brush for the tread.

### If something looks wrong

| You see | Try |
|---|---|
| Pixels look shuffled or broken up | Another choice under **Pieces** (step 1) |
| Pixels drift diagonally around a ring | **Follow the faces** |
| Some pixels are badly stretched | **Auto Seams** with **Even pixels** instead of Follow the faces |
| Painting one copy also changes the other | Select the copy and press **Separate** at the top of the panel |
| The grid is off center | **Pixel Unwrap** > **Middle** > **Between two pixels** |
| Auto Seams makes lots of tiny pieces | Some faces are flipped. In Edit Mode, select all and press **Shift+N** |
| Roughness, glow or relief don't show | Turn off **Flat View** and use Material Preview or Rendered |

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
| Select | M | Box selection; painting stays inside it. Shift+drag adds more boxes for any shape you like |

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

### Filters
- Their own **Filters** tab in the sidebar of the 3D View and Image Editor. They change the color of the active layer
- Live preview on the model while you set them up. **Apply** is one undo step, **Cancel** puts everything back
- **Color:** Adjust Colors (brightness, contrast, saturation, hue), Tint, Invert
- **Pixel:** Match Palette, Fewer Shades, Bigger Pixels, Remove Specks, Outline, Smooth, Sharpen
- **Wear and texture:** Grain, Grime, Worn Edges, Scan Lines. Put Grime and Worn Edges on a new layer, so you can fade or hide them later
- **Strength** for every filter, and **Keep to palette** so no new colors appear
- Only inside the selection if there is one; **This object only** leaves other objects on the same texture alone
- Panels that touch in the texture but not on the model are never mixed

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
- **Separate** gives a duplicated object its own copy of the texture with all its layers and maps, so painting one no longer changes the other. The panel shows when a texture is shared
- Saved inside the `.blend`, and they come along when you append or duplicate a model
- Changes made to the texture in other tools are kept as a separate layer (textures up to 1024 x 1024)

### UVs
- **Snap to Grid** lines UVs up with the texture's pixels: every corner, or whole pieces that keep their shape
- Snaps all selected models, or only the selected faces in Edit Mode
- **Pixel size** when unwrapping: *Exact size* gives every pixel exactly the pixels per meter you type; *Fit whole pixels* stretches each piece a little for clean edges
- **Follow the faces**: for rings, tubes, balls and other models made of neat rows of four-sided faces. Pixels run straight along the rows; they get a little narrower where the model does, like on the inside of a ring
- **Auto Seams** marks good seams for you on round and odd shapes (up to 20,000 faces): few cuts, away from the front, mirrored on symmetric models. Then use Pixel Unwrap with *My seams*
- **Middle**, for every way of unwrapping: the center line of the model lands exactly between two pixels, or through one, and both sides get mirrored grids. Works on whole models, on half a model with a Mirror modifier, and on dented or uneven models as long as the middle runs straight
- **Line Up Pixels** makes rows and columns run straight across dents and folds: bent areas become one connected piece with whole pixels in every patch, while flat pieces keep every pixel. Works on all bent areas, or only the selected faces in Edit Mode, and your painting, layers and maps move along
- **Pixel Unwrap** lays a model out on the pixel grid by flat areas or along your marked seams, at the pixels per meter you choose
- With several models selected, Pixel Unwrap and Quick Setup put all of them on one UV map and one texture. Normal, ORM and emissive maps stay one per material, in the same layout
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
| Shift+drag with Select | Add to the selection. Shift+click adds one pixel |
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

From this folder:

```
blender --command extension build --output-dir dist
```

## License

[GPL-3.0-or-later](LICENSE)
