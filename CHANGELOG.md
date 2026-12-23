# Changelog

All notable changes to Pixelation Station are listed here, newest first. Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

When you release an update: raise `version` in `blender_manifest.toml`, add a section here, and put the new zip in `dist/`.

## [Unreleased]

## [0.17.0] - 2026-12-23
### Added
- **Pixel Unwrap** with several models selected puts all of them on one UV map and one texture. Painting, layers and maps of every model move along, and models without a texture start with the color of their material
- **Quick Setup** with several models selected gives them one shared texture and material
### Fixed
- Undo and then redo of an unwrap no longer adds an "Edited outside" layer

## [0.16.0] - 2026-12-22
### Added
- Select: **Shift+drag** adds another box to the selection, so it can have any shape. Shift+click adds one pixel. Works on the model and in the Image Editor
### Changed
- The selection outline, Copy, Cut and Save as Stamp follow the exact shape of the selection
- Esc while dragging a selection brings back the one you had

## [0.15.0] - 2026-12-22
### Added
- **Filters** tab in the sidebar of the 3D View and Image Editor, next to Pixelation Station and Stamps, with 14 filters for the active layer:
  - Color: Adjust Colors, Tint, Invert
  - Pixel: Match Palette, Fewer Shades, Bigger Pixels, Remove Specks, Outline, Smooth, Sharpen
  - Wear and texture: Grain, Grime, Worn Edges, Scan Lines
- Filters show live on the model while you change their settings. **Apply** is one undo step, **Cancel** puts everything back
- Filters stay inside a selection, and can be limited to this object or to your palette

## [0.14.2] - 2026-12-22
### Fixed
- Pixel Unwrap: **Middle** was missing with *Flat areas*. It now shows for every way of unwrapping. It starts on Off for textures unwrapped by flat areas, so your painting stays put until you choose it
- Middle now works on half a model with a Mirror modifier
- Middle now works on dented or uneven models, and says so when the middle is too bent to follow the grid
- Repeating the same unwrap with *Exact size* no longer shifts the grid

## [0.14.1] - 2026-12-22
### Fixed
- The panel said "No color texture on this object" on objects that have one
### Changed
- The Separate button is always visible, and greyed out when the texture is not shared

## [0.14.0] - 2026-12-22
### Added
- **Separate**: gives a duplicated object its own copy of the texture, with all layers, roughness, metallic, emission and normals. The panel now shows when a texture is shared with other objects

## [0.13.1] - 2026-12-22
### Changed
- Removed the add-on's former name from the text

## [0.13.0] - 2026-12-22
### Changed
- The internal ID is now `pixelation_station`. For scripts: operators are `bpy.ops.pixelation_station.*`, properties are `image.pixelation_station` and `scene.pixelation_station`
### Added
- Takes over from older versions: switches the old install off, copies your stamps, and moves layers, maps and settings when an older file is opened or a model is appended from one

## [0.12.0] - 2026-12-22
### Changed
- New name: Pixelation Station. Keeps layers, stamps and settings
### Added
- README: a guide with examples of where to use each feature

## [0.11.0] - 2026-12-22
### Added
- Pixel Unwrap: *Follow the faces*. Pixels run straight along the rows of four-sided faces, around rings, tubes, balls and pipes. Chosen by itself for models made of neat rows, also in Quick Setup and after Auto Seams
### Fixed
- Middle no longer bends a piece that was cut open on one side only

## [0.10.0] - 2026-12-22
### Added
- Auto Seams: one click marks good seams on round and odd shapes. Few cuts, kept away from the front, and the same on both sides of a symmetric model. Choose Even pixels, Balanced or Long lines; optionally cut sharp corners or keep the seams you marked. In Edit Mode it only uses the selected faces
### Fixed
- Pixel Unwrap with My seams also changed the UVs of other selected objects
- Vertex and edge selections were lost after unwrapping with My seams

## [0.9.5] - 2026-12-22
### Added
- Pixel Unwrap with My seams: a Middle setting. *Between two pixels* puts the center line of a symmetric model exactly on a grid line, *Through a pixel* puts one column of pixels on it
- With Middle on, left and right pieces get mirrored grids, so symmetric painting matches pixel for pixel
### Fixed
- My seams lined pieces up by their outer edge, so the grid could sit off center on the middle of the model

## [0.9.4] - 2026-12-22
### Added
- Pixel Unwrap and Quick Setup: Exact size, where every pixel has exactly the pixels per meter you type
- Pixel Unwrap remembers the number you typed and shows the current pixel size
### Fixed
- Small changes to pixels per meter were ignored for pieces that already had about that size
- Raising the flat angle joins pieces again that an earlier unwrap had split
- A texture renamed right after it was first painted on could lose its layers

## [0.9.3] - 2026-12-22
### Fixed
- Textures that came from a file without transparency lost hidden or erased areas when the .blend was saved, which added an extra "Edited outside" layer on reopening
- Appending a model to another .blend keeps its layers
- Renaming textures, materials or objects no longer cuts layers or undo steps off
- Duplicated textures keep all their layers, and painting on the copy never changes the original
- Faded copies of Base showed normals slightly differently after reopening
- Symmetry with an object scaled to zero

## [0.9.2] - 2026-12-22
### Added
- The version number at the top of the Stamps tab too

## [0.9.1] - 2026-12-22
### Added
- The version number next to the name at the top of the panel

## [0.9.0] - 2026-12-22
### Added
- Line Up Pixels: connects crumpled or bent faces on the texture so that pixels line up across every fold, with a limit for how sharp a fold may be

## [0.8.0] - 2026-12-22
### Added
- 3D symmetry, replacing the simple Mirror option: works with every painting tool and stamps, finds the opposite spot on the surface even on bent models, reaches separate objects, offers four centers, and shows the mirror and a preview of the other side
### Changed
- Mirroring in the Image Editor follows the model instead of flipping the texture

## [0.7.3] - 2026-12-22
### Fixed
- Empty pixels are see-through on the model instead of black, for example a new layer with Base hidden

## [0.7.2] - 2026-12-22
### Fixed
- Every layer now holds its own roughness, metallic, emission and normals, including Base: the textures the material came with belong to it. Before, they kept showing when Base was hidden
- Fading, deleting, merging, duplicating, moving and erasing on Base now include those textures
- Painted normals next to a piece that moved to another texture are refreshed at once

## [0.7.1] - 2026-12-22
### Added
- Remove button for single palette colors, and a highlight on the chosen swatch. Add puts the last removed color back in its old place
### Changed
- The zip from GitHub's **Code > Download ZIP** can now be dropped into Blender to install the add-on, like the one in `dist`. For this the source files moved to the top folder of the repository

## [0.7.0] - 2026-12-22
### Added
- Stamps on the normal map: left button raises, right button presses in, with a Strength slider and the choice to take the height from the stamp's shape, its brightness or both. Optionally stamps its colors in the same click
### Removed
- Thin corners option
### Fixed
- The brush no longer refuses to paint when color was turned off and no other map is on

## [0.6.1] - 2026-12-22
### Fixed
- In Blender 5.3, layered roughness, metallic, emission and normals could be stored incompletely in the `.blend`, so after reopening the file they were no longer split into layers (0.5.1 and 0.6.0)

## [0.6.0] - 2026-12-22
### Added
- Normal brush (J): works like Shade on the normal map. Left button raises, right button presses in, with a Strength slider
- Show Normals: a plain grey view that shows only the relief, and returns to the view you had
- Normals are part of the layer they are painted on: hide, opacity, order, merge, duplicate, delete and the eraser apply to them
- Pixel Unwrap and Save PNG include painted normals

## [0.5.1] - 2026-12-22
### Changed
- Roughness, metallic and emission are now part of the layer they are painted on. Hiding a layer hides its shine and glow, and layer opacity, order, merge, duplicate, delete and the eraser apply to them too
- Pixel Unwrap keeps them split into layers

## [0.5.0] - 2026-12-22
### Added
- Roughness, Metallic and Emission sliders under Opacity: paint material properties together with the color, or without it
- Missing roughness, metallic and emission textures are made and connected automatically
- Save PNG can also save the painted maps
- "Stop at panel edges" option (this is what "Stay on this piece" used to do)
### Changed
- "Stay on this piece" is now off by default
### Fixed
- "Stay on this piece" did not lock painting to the active object: strokes could cross to other objects, and clicking another object switched to it

## [0.4.1] - 2026-12-22
### Changed
- The Stamp tool shows the stamp itself under the mouse instead of a white box, in the 3D View and the Image Editor. It follows the surface and shows exactly what a click will paint, including turn, flip, opacity and an active selection

## [0.4.0] - 2026-12-22
### Added
- Stamps tab with your own stamp library, available in every file
- New Stamp: draw a stamp on a canvas in its own window with all paint tools
- Save as Stamp in the Select tool: name and keep the selected pixels
- Large preview when the mouse rests on a stamp's name
- Edit, rename, delete and import stamps (PNG)
- Outline of the whole stamp before you place it
### Changed
- The stamp dropdown in the Brush panel is now a list with pictures
- Unwrapping again gives clean names such as `_unwrapped_2.png` instead of `.png.001`

## [0.3.1] - 2026-12-22
Reliability update after a full code review and random stress testing.
### Added
- Layer changes (add, delete, duplicate, move, merge) can be undone
- Copied pixels can be stamped onto another model's texture
- Freehand strokes can start in empty space and run onto a model
- The back of single-sided faces can be painted when backface culling is off
### Fixed
- Objects hidden by Local View could block the brush
- Renaming a texture could lose layers that were not stored yet, and its undo history
- After undoing a UV change, a few pixels could show padding color
- Undo with other Blender tools could miss strokes if the add-on was enabled after opening the file
- Changing a modifier's settings or a shape key left the brush using the old shape
- Models with repeating UVs could not be painted outside the first tile
- Releasing the other mouse button ended the stroke
- Running Pixel Unwrap again from the Adjust Last Operation panel could bring back old layers
- Hovering over a model no longer changes its texture filtering
- Linked files, missing textures, broken UVs and empty meshes now give a message instead of an error
### Changed
- Saving layers into the file waits for a pause in painting, so large textures stutter less

## [0.3.0] - 2026-12-22
### Added
- One click-and-drag stroke can run across several models (pencil, eraser, shade, line)
- Brush outline shows on every paintable model, not only the selected one
- Ctrl+Z undoes strokes while other Blender tools are active
### Changed
- All models share one undo history; a stroke across several models is one undo step
- A model without a color texture now blocks the brush instead of painting what is behind it
### Fixed
- Strokes could not be undone after switching to another model
- Blender's own undo could wipe or flatten the layers of models you were not painting

## [0.2.1] - 2026-12-22
### Changed
- Shade finds color families in the palette by itself; the old "Shades per ramp" setting is now "Colors per row" and only affects the layout
### Fixed
- Shade could jump from the darkest color of one family to a light color of the next
- Shading colors that are not in the palette no longer crushes them to black

## [0.2.0] - 2026-12-22
### Added
- Snap UVs to Grid: every corner or whole pieces, with Edit Mode support
- Pixel Unwrap: by flat areas or marked seams, can carry painting, layers and other maps to the new UVs
- Readout of how many UV corners are on the grid
- Pixel snapping option while moving UVs in the Image Editor
### Fixed
- Padding could overwrite pixels of another model on the same texture

## [0.1.2] - 2026-12-22
### Fixed
- Strokes sometimes did not show in the viewport until something else changed

## [0.1.1]
### Added
- Selection box drawn on the model, plus an on-screen label and warnings
- Clicking another textured model switches to painting it
### Changed
- "Pixel perfect" is now "Thin corners", off by default, and never removes existing pixels
- Clicking outside a selection clears it and paints
### Fixed
- Fast or curved strokes could skip pixels
- A forgotten selection made painting seem to stop

## [0.1.0]
### Added
- First version: pencil, eraser, line, rectangle, ellipse, fill, shade, stamp, pick and select tools in the 3D View and Image Editor
- Layers with opacity and blend modes, palettes, mirror painting, patterns, pixel grid
- Quick Setup, Flat View and Save PNG
