# Template uniform retexture (ChatGPT → Meshy)

> **Fallback only (Nov 2026).** The jerseys now replicate each team's real uniform, one retexture per jersey: see `team_retexture.md`. Use this template only for a team whose own retexture fails, so it still gets clean trim in its colors.

One retexture of the **existing** player, so the collar, armhole and side-stripe trim are painted
into the model's own texture, along the real garment. Not one per team: the template's trim is
painted in loud "key" colors that the shader swaps for each team's colors from
`shared/teams.json` (`collar`, `side`, plus `base`, `shorts`, `text`, `outline`).

Why key colors: royal blue, bright green and magenta can't be mistaken for skin, hair, shoes or a
fold shadow on white fabric, so every region can be cut out exactly by hue. Retexture keeps the
model's UVs (verified in Phase 6), so the mesh, rig, animations, jump shot and posture are untouched.

## 1. Reference image (ChatGPT, free)

Open a new chat with an image model, **upload `assets-src/base/base_front.png`**, and paste:

```
Edit this image. Keep the exact same man, face, body, A-pose, framing, lighting, black socks,
black sneakers and plain light-gray background. Change only the uniform, and keep it a plain
sleeveless basketball tank top and knee-length basketball shorts, same cut and fit as now:

- Jersey body and shorts: plain white athletic mesh fabric with natural folds.
- Neckline and both armholes: a solid ROYAL BLUE (#1F3FFF) band about 2 cm wide running
  along the very edge, all the way around, with an even width and clean straight edges.
- Just inside that blue band: a thin BRIGHT GREEN (#00C853) piping line about 4 mm wide,
  parallel to the band, all the way around the neckline and both armholes.
- Side seams: a solid MAGENTA (#FF00C8) vertical stripe about 3.5 cm wide down each side of
  the jersey, from the armpit to the hem, and down the outside of each leg of the shorts,
  from the waistband to the hem.
- Shorts waistband: plain white.

Flat, saturated colors exactly as listed, no gradients. No logos, no emblems, no text,
no numbers, no sponsor patches, no extra stripes or panels. Do not change the skin or face.
```

Save the result as `assets-src/base/template_front.png`.

Check before moving on (re-prompt with the failing point if one fails):
- [ ] Same man and pose as `base_front.png` (face, body, arms clear of the torso)
- [ ] Blue band of even width all the way around the neckline and both armholes, sharp edges
- [ ] Green piping visible inside the blue band, all the way around
- [ ] Magenta stripe on both sides of the jersey and both legs of the shorts
- [ ] Everything else on the uniform plain white; no logos or text

Useful follow-ups:
- "Make the blue band and green piping the same width all the way around, with crisp edges."
- "Remove anything that isn't plain white, royal blue, bright green or magenta from the uniform."
- If it redraws the person: start a new chat and upload `base_front.png` again (always edit the
  original, never a previous result).

Optional, for checking the back: in the same chat, "Show the exact same man and uniform from
the back, same A-pose, orthographic, full body." Retexture only takes one image, so this is for
comparing the result, not an input.

## 2. Meshy Retexture (Pro plan, about 10 credits per try)

1. Meshy web app → **Workspace → Retexture** (texture an existing model).
2. Upload **`assets-src/base/meshy_base.glb`** (the unrigged A-pose model; we only need its new
   texture, which goes back onto the rigged one because the UVs are the same).
3. Style reference: **Image** → upload `template_front.png`. If it also takes a text prompt,
   add: `White sleeveless basketball jersey and shorts, royal blue collar and armhole bands with
   thin bright green piping inside, magenta side stripes. Plain, no logos, no text.`
4. Options:
   - **Keep original UV: ON** (essential: without it the texture can't go back on the rig)
   - PBR: on
   - Texture resolution: **2K** (4K if offered at the same price; the build downsizes)
   - Leave any "remove lighting" / "delight" option on if offered
5. Generate. In Meshy's 3D viewer, spin the model and check:
   - [ ] Blue band, green piping and magenta stripes are continuous all the way around,
         including the back of the neck and under the arms
   - [ ] Band edges follow the jersey's collar and armholes, not cutting across the skin
   - [ ] The face and skin still look like the original (if not, that's OK: the build keeps
         the original skin and face and takes only the uniform from this texture)
6. If a check fails, run Retexture again (each try is a new result) or adjust the text prompt.
   Three tries is usually plenty.
7. Download as **GLB** → save as **`assets-src/base/meshy_template.glb`**.

## 3. Hand back to Claude

Tell Claude the file is in place. The build then:
- checks the UVs match `meshy_rigged.glb` exactly,
- composites the template's uniform pixels onto the original texture (skin and face stay
  original),
- bakes a region mask from the key colors (white body / blue band / green piping / magenta
  stripe), replacing the edge-distance bake,
- recolors each region per team in the shader, and rebuilds `player.glb`.
