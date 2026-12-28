# The archived 3D site

Until December 2026 the home page was a 3D scene: two hologram players on the home team's court, a click to pick a winner, and a cinematic of that player taking the shot. It was replaced by a 2D daily game (branch `2d-game`). Nothing was lost: the whole site is in git, and the raw art is on the developer's machine.

## Where it is

| | Commit | What it holds |
|---|---|---|
| Tag `3d-site-v1` | `5763f95` (main, 2026-12-26) | The last released 3D site, exactly as deployed |
| Branch `archive/3d-site` | `05f2d5f` | The same, plus one commit of **unfinished** work on replica team jerseys (Phase 15): trim data in `shared/teams.json`, the edge texture and script, the `/dev/compare` pages, the retexture prompts and the matching doc changes. Lint, typecheck and tests passed when it was archived; it was never deployed |

## What was removed from the working code

- **Scene:** `web/components/scene/` (players, court, arena, camera, shot, lens effect) and the state and math behind it (`web/lib/` `scene-*`, `shot-path`, `crests`, `webgl`), with their tests
- **3D home page:** the pick, cinematic and results screens in `web/components/home/`
- **Chapter 5 of `/how-it-works`:** the hologram player, now two flat jerseys
- **Dev pages:** `/dev/jerseys`, `/dev/jerseys/all`, `/dev/crests` (`/dev/bracket` and `/dev/loader` stay)
- **Assets:** `web/public/models/`, `web/public/textures/player/`, the 30 center-court logos in `web/public/logos/`, `assets-src/masks/`
- **Asset scripts:** `web/scripts/assets/` and `pnpm assets:player`, `assets:mask`, `assets:motions`
- **Packages:** three, @react-three/fiber, drei and postprocessing, postprocessing, zustand, @gltf-transform/*, meshoptimizer, @types/three. GSAP stays: the how-it-works scroll story uses it

The design is described in the archived versions of `docs/DESIGN.md` (sections 1 to 5), `docs/PRD.md` (section 3) and `docs/ARCHITECTURE.md` (section 5). `docs/ASSET_PIPELINE.md` is still here, for reference only.

## Run it again

In a separate folder, so the current checkout isn't touched (from the repo root):

```bash
git worktree add ../NBA-3d archive/3d-site   # or 3d-site-v1 for the released version
cp .env ../NBA-3d/.env                       # DATABASE_URL
cd ../NBA-3d/web
pnpm install
pnpm dev                                     # http://localhost:3000
```

The compressed models and textures the site loads are in git, so it runs without the raw files below. It reads the same database tables as the current site; if the schema has changed since, use a database migrated from the archive (`pnpm db:migrate && pnpm db:seed`). Remove the folder with `git worktree remove ../NBA-3d`.

To bring the scene back into the current site, restore the files from the tag, for example:

```bash
git checkout 3d-site-v1 -- web/components/scene web/components/home web/lib/scene-store.ts web/public/models
```

then the other files listed above and the packages (`git diff 3d-site-v1 -- web/package.json`).

## Files that aren't in git

These are git-ignored because of their size. They exist **only on the developer's machine**, so neither the tag nor the branch has them: **keep a backup.** They're needed to rebuild the player, his animations or the jerseys, not to run the site.

| Folder | Size | What |
|---|---|---|
| `assets-src/motions/` | 101 MB | Meshy animation batches (5 GLB files), the source of the motion library |
| `assets-src/base/` | 49 MB | The base character images, the Meshy model and rigged model, its textures |
| `assets-src/jerseys/` | 37 MB | Reference photos for all 30 teams' uniforms, and the first retexture tries |
| `web/public/dev-tmp/` | 16 MB | Two uncompressed player models for the `/dev/compare` pages |
| `assets-src/scratch/` | 3.7 MB | Working files |

The repo is public, and the jersey photos are reference material from NBA LockerVision, so back them up privately rather than committing them.
