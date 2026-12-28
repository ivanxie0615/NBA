# Team jersey retextures (ChatGPT → Meshy), approach C

Each team's current Nike **Icon** (primary) and **Association** (alt) uniform, replicated on our
player (the user's decision, Nov 2026; `docs/ASSET_PIPELINE.md` sections 0 and 5). One Meshy
Retexture per jersey, all on the same model with the same UVs, so the rig and animations never change.

Paths below are relative to `assets-src/`. The LockerVision reference photos are already saved
(git-ignored); the files you make go next to them.

## Pilot first

Do **LAL and BOS (both editions, 4 retextures)** first and hand them to Claude. The build pipeline
and the site's texture loading get written and checked against those before you spend credits on
the other 56.

## 1. Reference image (ChatGPT)

New chat per jersey (an old chat drifts). Upload **two images in this order**:
1. `base/base_front.png` (our player)
2. the team's `jerseys/{ABBR}/lockervision_{primary|alt}.jpg`

Paste:

```
Image 1 is our basketball player. Image 2 is a team uniform shown on a mannequin.

Edit image 1. Keep the exact same man, face, skin, body, A-pose, framing, lighting, black socks,
black sneakers and plain light-gray background. Dress him in the uniform from image 2, copied
as exactly as you can, in the same cut as now (sleeveless tank top, knee-length shorts):
- the same fabric colors;
- the collar and armhole trim exactly: every band and piping line, in the same colors, order
  and widths, with clean, even edges all the way around;
- the same side panels, side stripes, pinstripes and patterns on the jersey and shorts;
- the same chest lettering / wordmark and chest graphics, same style, colors and position;
- the same waistband and shorts trim, and any graphics on the shorts.

Leave these OFF entirely: the Nike swoosh, any sponsor patch, the NBA logo, and the player number
(leave the area where the number would be plain jersey color; the number is added later).
Front view, flat even studio lighting, no props, nothing else added.
```

Save as `jerseys/{ABBR}/ref_{primary|alt}.png`.

Check (re-prompt with the failing point):
- [ ] Same man and pose as `base_front.png`
- [ ] Trim at the collar and armholes matches the photo: colors, number of lines, widths
- [ ] Side panels / stripes / patterns match the photo
- [ ] Wordmark matches the photo (style and colors); it's fine if it's slightly soft
- [ ] No swoosh, sponsor patch, NBA logo or number

Follow-ups that help:
- "Match the collar and armhole trim in image 2 exactly: [describe it, e.g. purple band with a thin white line inside]."
- "Remove the Nike swoosh / the sponsor patch / the number; keep everything else."
- If it refuses a team logo or wordmark: "Leave that mark off and keep the rest of the uniform exactly."
- Always start from `base_front.png` again rather than editing a previous result.

## 2. Meshy Retexture (about 10 credits per try)

1. Workspace → **Retexture** → upload **`base/meshy_base.glb`**.
2. Style reference: **Image** → `ref_{primary|alt}.png`. If there's a text box too:
   `{City Name} basketball uniform exactly as in the reference image, no Nike logo, no sponsor, no number.`
3. **Keep original UV: ON** (essential), PBR on, texture **2K** (or 4K), remove lighting on if offered.
4. Generate and check in the 3D viewer:
   - [ ] Collar and armhole trim continuous all the way around, including the back of the neck
         and under the arms, following the garment's edges
   - [ ] Side stripes / panels run the full length, both sides
   - [ ] Wordmark readable and in the right place
   - (The face and skin may change; the build keeps the original ones.)
5. Retry if needed (each try is a new result). Download **GLB** → `jerseys/{ABBR}/retexture_{primary|alt}.glb`.

## 3. Checklist

Tick as you go; tell Claude after the pilot, then after each batch.

| Done | Team | | Edition | Reference (saved) | ChatGPT image (you) | Meshy GLB (you) |
|---|---|---|---|---|---|---|
| [ ] | ATL | Atlanta Hawks | Icon | `jerseys/ATL/lockervision_primary.jpg` | `jerseys/ATL/ref_primary.png` | `jerseys/ATL/retexture_primary.glb` |
| [ ] | ATL | Atlanta Hawks | Association | `jerseys/ATL/lockervision_alt.jpg` | `jerseys/ATL/ref_alt.png` | `jerseys/ATL/retexture_alt.glb` |
| [ ] | BOS | Boston Celtics | Icon | `jerseys/BOS/lockervision_primary.jpg` | `jerseys/BOS/ref_primary.png` | `jerseys/BOS/retexture_primary.glb` |
| [ ] | BOS | Boston Celtics | Association | `jerseys/BOS/lockervision_alt.jpg` | `jerseys/BOS/ref_alt.png` | `jerseys/BOS/retexture_alt.glb` |
| [ ] | BKN | Brooklyn Nets | Icon | `jerseys/BKN/lockervision_primary.jpg` | `jerseys/BKN/ref_primary.png` | `jerseys/BKN/retexture_primary.glb` |
| [ ] | BKN | Brooklyn Nets | Association | `jerseys/BKN/lockervision_alt.jpg` | `jerseys/BKN/ref_alt.png` | `jerseys/BKN/retexture_alt.glb` |
| [ ] | CHA | Charlotte Hornets | Icon | `jerseys/CHA/lockervision_primary.jpg` | `jerseys/CHA/ref_primary.png` | `jerseys/CHA/retexture_primary.glb` |
| [ ] | CHA | Charlotte Hornets | Association | `jerseys/CHA/lockervision_alt.jpg` | `jerseys/CHA/ref_alt.png` | `jerseys/CHA/retexture_alt.glb` |
| [ ] | CHI | Chicago Bulls | Icon | `jerseys/CHI/lockervision_primary.jpg` | `jerseys/CHI/ref_primary.png` | `jerseys/CHI/retexture_primary.glb` |
| [ ] | CHI | Chicago Bulls | Association | `jerseys/CHI/lockervision_alt.jpg` | `jerseys/CHI/ref_alt.png` | `jerseys/CHI/retexture_alt.glb` |
| [ ] | CLE | Cleveland Cavaliers | Icon | `jerseys/CLE/lockervision_primary.jpg` | `jerseys/CLE/ref_primary.png` | `jerseys/CLE/retexture_primary.glb` |
| [ ] | CLE | Cleveland Cavaliers | Association | `jerseys/CLE/lockervision_alt.jpg` | `jerseys/CLE/ref_alt.png` | `jerseys/CLE/retexture_alt.glb` |
| [ ] | DAL | Dallas Mavericks | Icon | `jerseys/DAL/lockervision_primary.jpg` | `jerseys/DAL/ref_primary.png` | `jerseys/DAL/retexture_primary.glb` |
| [ ] | DAL | Dallas Mavericks | Association | `jerseys/DAL/lockervision_alt.jpg` | `jerseys/DAL/ref_alt.png` | `jerseys/DAL/retexture_alt.glb` |
| [ ] | DEN | Denver Nuggets | Icon | `jerseys/DEN/lockervision_primary.jpg` | `jerseys/DEN/ref_primary.png` | `jerseys/DEN/retexture_primary.glb` |
| [ ] | DEN | Denver Nuggets | Association | `jerseys/DEN/lockervision_alt.jpg` | `jerseys/DEN/ref_alt.png` | `jerseys/DEN/retexture_alt.glb` |
| [ ] | DET | Detroit Pistons | Icon | `jerseys/DET/lockervision_primary.jpg` | `jerseys/DET/ref_primary.png` | `jerseys/DET/retexture_primary.glb` |
| [ ] | DET | Detroit Pistons | Association | `jerseys/DET/lockervision_alt.jpg` | `jerseys/DET/ref_alt.png` | `jerseys/DET/retexture_alt.glb` |
| [ ] | GSW | Golden State Warriors | Icon | `jerseys/GSW/lockervision_primary.jpg` | `jerseys/GSW/ref_primary.png` | `jerseys/GSW/retexture_primary.glb` |
| [ ] | GSW | Golden State Warriors | Association | `jerseys/GSW/lockervision_alt.jpg` | `jerseys/GSW/ref_alt.png` | `jerseys/GSW/retexture_alt.glb` |
| [ ] | HOU | Houston Rockets | Icon | `jerseys/HOU/lockervision_primary.jpg` | `jerseys/HOU/ref_primary.png` | `jerseys/HOU/retexture_primary.glb` |
| [ ] | HOU | Houston Rockets | Association | `jerseys/HOU/lockervision_alt.jpg` | `jerseys/HOU/ref_alt.png` | `jerseys/HOU/retexture_alt.glb` |
| [ ] | IND | Indiana Pacers | Icon | `jerseys/IND/lockervision_primary.jpg` | `jerseys/IND/ref_primary.png` | `jerseys/IND/retexture_primary.glb` |
| [ ] | IND | Indiana Pacers | Association | `jerseys/IND/lockervision_alt.jpg` | `jerseys/IND/ref_alt.png` | `jerseys/IND/retexture_alt.glb` |
| [ ] | LAC | Los Angeles Clippers | Icon | `jerseys/LAC/lockervision_primary.jpg` | `jerseys/LAC/ref_primary.png` | `jerseys/LAC/retexture_primary.glb` |
| [ ] | LAC | Los Angeles Clippers | Association | `jerseys/LAC/lockervision_alt.jpg` | `jerseys/LAC/ref_alt.png` | `jerseys/LAC/retexture_alt.glb` |
| [ ] | LAL | Los Angeles Lakers | Icon | `jerseys/LAL/lockervision_primary.jpg` | `jerseys/LAL/ref_primary.png` | `jerseys/LAL/retexture_primary.glb` |
| [ ] | LAL | Los Angeles Lakers | Association | `jerseys/LAL/lockervision_alt.jpg` | `jerseys/LAL/ref_alt.png` | `jerseys/LAL/retexture_alt.glb` |
| [ ] | MEM | Memphis Grizzlies | Icon | `jerseys/MEM/lockervision_primary.jpg` | `jerseys/MEM/ref_primary.png` | `jerseys/MEM/retexture_primary.glb` |
| [ ] | MEM | Memphis Grizzlies | Association | `jerseys/MEM/lockervision_alt.jpg` | `jerseys/MEM/ref_alt.png` | `jerseys/MEM/retexture_alt.glb` |
| [ ] | MIA | Miami Heat | Icon | `jerseys/MIA/lockervision_primary.jpg` | `jerseys/MIA/ref_primary.png` | `jerseys/MIA/retexture_primary.glb` |
| [ ] | MIA | Miami Heat | Association | `jerseys/MIA/lockervision_alt.jpg` | `jerseys/MIA/ref_alt.png` | `jerseys/MIA/retexture_alt.glb` |
| [ ] | MIL | Milwaukee Bucks | Icon | `jerseys/MIL/lockervision_primary.jpg` | `jerseys/MIL/ref_primary.png` | `jerseys/MIL/retexture_primary.glb` |
| [ ] | MIL | Milwaukee Bucks | Association | `jerseys/MIL/lockervision_alt.jpg` | `jerseys/MIL/ref_alt.png` | `jerseys/MIL/retexture_alt.glb` |
| [ ] | MIN | Minnesota Timberwolves | Icon | `jerseys/MIN/lockervision_primary.jpg` | `jerseys/MIN/ref_primary.png` | `jerseys/MIN/retexture_primary.glb` |
| [ ] | MIN | Minnesota Timberwolves | Association | `jerseys/MIN/lockervision_alt.jpg` | `jerseys/MIN/ref_alt.png` | `jerseys/MIN/retexture_alt.glb` |
| [ ] | NOP | New Orleans Pelicans | Icon | `jerseys/NOP/lockervision_primary.jpg` | `jerseys/NOP/ref_primary.png` | `jerseys/NOP/retexture_primary.glb` |
| [ ] | NOP | New Orleans Pelicans | Association | `jerseys/NOP/lockervision_alt.jpg` | `jerseys/NOP/ref_alt.png` | `jerseys/NOP/retexture_alt.glb` |
| [ ] | NYK | New York Knicks | Icon | `jerseys/NYK/lockervision_primary.jpg` | `jerseys/NYK/ref_primary.png` | `jerseys/NYK/retexture_primary.glb` |
| [ ] | NYK | New York Knicks | Association | `jerseys/NYK/lockervision_alt.jpg` | `jerseys/NYK/ref_alt.png` | `jerseys/NYK/retexture_alt.glb` |
| [ ] | OKC | Oklahoma City Thunder | Icon | `jerseys/OKC/lockervision_primary.jpg` | `jerseys/OKC/ref_primary.png` | `jerseys/OKC/retexture_primary.glb` |
| [ ] | OKC | Oklahoma City Thunder | Association | `jerseys/OKC/lockervision_alt.jpg` | `jerseys/OKC/ref_alt.png` | `jerseys/OKC/retexture_alt.glb` |
| [ ] | ORL | Orlando Magic | Icon | `jerseys/ORL/lockervision_primary.jpg` | `jerseys/ORL/ref_primary.png` | `jerseys/ORL/retexture_primary.glb` |
| [ ] | ORL | Orlando Magic | Association | `jerseys/ORL/lockervision_alt.jpg` | `jerseys/ORL/ref_alt.png` | `jerseys/ORL/retexture_alt.glb` |
| [ ] | PHI | Philadelphia 76ers | Icon | `jerseys/PHI/lockervision_primary.jpg` | `jerseys/PHI/ref_primary.png` | `jerseys/PHI/retexture_primary.glb` |
| [ ] | PHI | Philadelphia 76ers | Association | `jerseys/PHI/lockervision_alt.jpg` | `jerseys/PHI/ref_alt.png` | `jerseys/PHI/retexture_alt.glb` |
| [ ] | PHX | Phoenix Suns | Icon | `jerseys/PHX/lockervision_primary.jpg` | `jerseys/PHX/ref_primary.png` | `jerseys/PHX/retexture_primary.glb` |
| [ ] | PHX | Phoenix Suns | Association | `jerseys/PHX/lockervision_alt.jpg` | `jerseys/PHX/ref_alt.png` | `jerseys/PHX/retexture_alt.glb` |
| [ ] | POR | Portland Trail Blazers | Icon | `jerseys/POR/lockervision_primary.jpg` | `jerseys/POR/ref_primary.png` | `jerseys/POR/retexture_primary.glb` |
| [ ] | POR | Portland Trail Blazers | Association | `jerseys/POR/lockervision_alt.jpg` | `jerseys/POR/ref_alt.png` | `jerseys/POR/retexture_alt.glb` |
| [ ] | SAC | Sacramento Kings | Icon | `jerseys/SAC/lockervision_primary.jpg` | `jerseys/SAC/ref_primary.png` | `jerseys/SAC/retexture_primary.glb` |
| [ ] | SAC | Sacramento Kings | Association | `jerseys/SAC/lockervision_alt.jpg` | `jerseys/SAC/ref_alt.png` | `jerseys/SAC/retexture_alt.glb` |
| [ ] | SAS | San Antonio Spurs | Icon | `jerseys/SAS/lockervision_primary.jpg` | `jerseys/SAS/ref_primary.png` | `jerseys/SAS/retexture_primary.glb` |
| [ ] | SAS | San Antonio Spurs | Association | `jerseys/SAS/lockervision_alt.jpg` | `jerseys/SAS/ref_alt.png` | `jerseys/SAS/retexture_alt.glb` |
| [ ] | TOR | Toronto Raptors | Icon | `jerseys/TOR/lockervision_primary.jpg` | `jerseys/TOR/ref_primary.png` | `jerseys/TOR/retexture_primary.glb` |
| [ ] | TOR | Toronto Raptors | Association | `jerseys/TOR/lockervision_alt.jpg` | `jerseys/TOR/ref_alt.png` | `jerseys/TOR/retexture_alt.glb` |
| [ ] | UTA | Utah Jazz | Icon | `jerseys/UTA/lockervision_primary.jpg` | `jerseys/UTA/ref_primary.png` | `jerseys/UTA/retexture_primary.glb` |
| [ ] | UTA | Utah Jazz | Association | `jerseys/UTA/lockervision_alt.jpg` | `jerseys/UTA/ref_alt.png` | `jerseys/UTA/retexture_alt.glb` |
| [ ] | WAS | Washington Wizards | Icon | `jerseys/WAS/lockervision_primary.jpg` | `jerseys/WAS/ref_primary.png` | `jerseys/WAS/retexture_primary.glb` |
| [ ] | WAS | Washington Wizards | Association | `jerseys/WAS/lockervision_alt.jpg` | `jerseys/WAS/ref_alt.png` | `jerseys/WAS/retexture_alt.glb` |
