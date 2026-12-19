# Fighter art and moveset coverage

## What players see

All 203 fighters have a four-drawing animated stance in character selection. Each side loads its own transparent WebP strip. An offline miss leaves the existing portrait in place. Reduced motion holds the first drawing.

In a fight, **Enhanced sprites** treats the fighter's native animation consistently through movement, attacks, hits and transformations. It resolves palette colors before reconstructing contours. The stage, fighter accent, nearby abilities and contact events affect light and shading. Costume changes, helper bodies, animation timing and attack reach remain under engine control. Custom shaders and screen backdrops keep their original rendering. Performance mode and **Classic sprites** skip the enhancement.

The nominal standing height is 88 units at a width of 320, up from 71. Visible body bounds exclude transparent padding. Individual factors put Chopper at 72.16, Broly at 98.56 and Kaido at 101.2. The existing scaling pass adjusts the sprite and literal world anchors together.

## Luffy (Egghead) in combat

The motion pack remasters the supplied animation using [Real-ESRGAN animevideov3](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0). Inference ran offline on color and alpha separately at 4×. The final WebP pages use different resolutions according to pose size. Linked sprites reuse the same pixels. The browser runs no neural network.

The pack covers 1,876 sprite IDs in 702 complete AIR actions. That includes the normal stance, movement, attacks, damage poses, transformations and summoned bodies. The remaining 225 actions include visual effects, cut-ins and unresolved source IDs. They retain native rendering. The separate illustration inventory below counts newly drawn frames only.

The compiler checks the original SFF digest against `tools/engine/motion/luffy/atlas.json` before publishing the pack. Each frame row records the group and number, original canvas size, visible rectangle, page number and destination rectangle. Both rectangles use left, top, width and height. The renderer looks up the actual sprite after remapping, including linked poses, so timing and facing stay tied to the source. A palette override keeps indexed rendering.

The optional 30 pages total about 20 MiB. They start loading for a selected fighter and use the existing service worker cache. At most three pages are resident as WebGL textures at once. If a page is missing when combat starts, the entire round uses the standard contour renderer. An already loaded pack can play through introductions. The selector uses four newly illustrated Egghead poses with the same outfit as the attack strip.

## What is illustrated

The [fighter inventory](illustration-coverage.csv) covers 70,238 distinct nonempty actions and 308,226 sprite references, counted once per fighter and sprite ID. The source includes effects, helpers, reused poses and animations that never draw a fighter. These counts describe the material to review. They cannot predict an exact number of drawings needed.

The source artwork in this branch consists of 812 stance drawings plus 32 attack drawings across six fighters. These are AI-assisted redraws from the supplied game assets. **No complete illustrated moveset is enabled in combat.** The build keeps partial sets out of the combat registry to prevent a jump in detail at the start of an attack.

### Luffy · action 200

![Five stages of Luffy's punch](../tools/engine/cels/luffy-200.webp)

### Zoro · action 200

![Nine drawings for Zoro's sword attack](../tools/engine/cels/zoro-200.webp)

### Other attack sheets under review

[Zoro D](../tools/engine/cels/zoro_d-200.webp) · [Naruto](../tools/engine/cels/naruto-200.webp) · [Itachi](../tools/engine/cels/itachi-200.webp) · [Saitama](../tools/engine/cels/saitama-200.webp)

## Bringing in a fighter

1. Install the fighter through the normal roster importer. During native preparation, the compiler measures visible body height, reads the source palette and assigns an automatic rendering profile. Optional energy color overrides live in `tools/engine/fighter_accents.json`.
2. Review the source AIR action numbers and distinct sprite group/number pairs against the matching SFF. For each action, keep the original anticipation, contact, follow-through and recovery poses. Check both facings, costume variants, held weapons and transformation remaps.
3. Place transparent, single-image WebP strips in `tools/engine/cels/<fighter>-<action>.webp`. In `sheets.json`, list pixel rectangles as `[x, y, width, height]` in first-used AIR pose order. The stance preview uses four drawings. Other actions require one rectangle per distinct resolved sprite. Repeated poses reuse the drawing and retain native timing. Keep the visible lower edge within six pixels of the rectangle bottom. The maximum sheet dimension is 4096.
4. Run the normal preparation step followed by the coverage checks below. The compiler verifies bounds, alpha, provenance by roster key and pose counts. It records missing action numbers in `bop-fighter-art.json`. The conservative check also flags non-portrait SFF IDs outside the AIR list, since transformations can select them at runtime. Those need manual review before enabling a pack. The checks cannot judge anatomy, costume fidelity, hit alignment or timing by eye.
5. Inspect the actual motion in both orientations and test memory and frame pacing on phones before promoting any illustrated pack. Incomplete packs keep a consistent enhanced look for the entire fight.

```sh
python3 tools/optimize-native.py prepare _fiiight
python3 tools/fighter_art.py _fiiight --report docs/illustration-coverage.csv
python3 tools/tests/combat.py
```

The additional release check for a fully illustrated roster is `python3 tools/fighter_art.py _fiiight --require-complete`. It currently reports zero complete sets and exits with an error. Normal builds validate all installed art and allow unfinished drawings to remain in review.
