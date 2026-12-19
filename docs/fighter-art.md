# Fighter art and moveset coverage

## What players see

All 203 fighters have a four-drawing animated stance in character selection. Each side loads its own transparent WebP strip. An offline miss leaves the existing portrait in place. Reduced motion holds the first drawing.

In a fight, **Enhanced sprites** treats the fighter's native animation consistently through movement, attacks, hits and transformations. It resolves palette colors before reconstructing contours. The stage, fighter accent, nearby abilities and contact events affect light and shading. Costume changes, helper bodies, animation timing and attack reach remain under engine control. Custom shaders and screen backdrops keep their original rendering. Performance mode and **Classic sprites** skip the enhancement.

The nominal standing height is 88 units at a width of 320, up from 71. Visible body bounds exclude transparent padding. Individual factors put Chopper at 72.16, Broly at 98.56 and Kaido at 101.2. The existing scaling pass adjusts the sprite and literal world anchors together.

## Luffy (Egghead) in combat

Enhanced sprites use a combat atlas built from the supplied fighter and AI-assisted redraws. The pack maps 1,801 sprite IDs to illustrated poses or composites. The longest attacks join an illustrated body to the original extended limb path, preserving its reach and direction. Another 75 IDs retain their previous effects, silhouettes and cut-in artwork. The earlier [Real-ESRGAN animevideov3](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) remaster supplies those entries and parts of the composites.

All 702 AIR actions that use this pack retain their source timing, original sprite IDs, anchors and collision boxes. Coverage includes movement, guards, attacks, taking damage, abilities, transformations and helpers. The other 225 nonempty actions use native rendering and include separate effects, cut-ins and unresolved source IDs. The game keeps the original inactive hold at the end of action 305 to match its extended hurt box.

The compiler checks the original SFF digest against `tools/engine/motion/luffy/atlas.json` before publishing the pack. Each frame row records the group and number, original canvas size, visible rectangle, page number and destination rectangle. Both rectangles use left, top, width and height. The renderer looks up the actual sprite after remapping, including linked poses, so timing and facing stay tied to the source. A palette override keeps indexed rendering.

The optional 31 WebP pages total about 22.3 MiB. Character selection starts loading the pack. Confirming a match in the fighter picker waits up to eight seconds for the selected pages to decode. If a page is missing when combat starts, the entire round uses the standard contour renderer. An already loaded pack can play through introductions. The selector uses four newly illustrated Egghead poses with the same outfit as the attack strip.

A worker decodes one page at a time and stores nontransparent pixel runs by row in CPU memory. The renderer uploads only a pose's exact rectangle on a cache miss. A 24 MiB WebGL texture cache shared by both sides reuses poses across repeats and aliases, evicts the least recently used poses first and releases them at match end. This limit covers motion textures only. CPU memory for the decoded rows depends on the selected fighters. Luffy’s rows use about 118 MiB in Chromium, shared when both players choose him. Changing the selection cancels unused pages. Browsers without worker canvas support crop the pose on a regular canvas.

## What is illustrated

The [fighter inventory](illustration-coverage.csv) covers 70,238 distinct nonempty actions and 308,226 sprite references, counted once per fighter and sprite ID. The source includes effects, helpers, reused poses and animations that never draw a fighter. These counts describe the material to review. They cannot predict an exact number of drawings needed.

The separate action-sheet library contains 812 stance drawings and 32 attack drawings across six fighters. Its coverage report counts whole sets submitted through that library. Luffy uses the sprite-ID motion atlas described above, which the compiler publishes separately. The build keeps partial action-sheet sets out of combat.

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
