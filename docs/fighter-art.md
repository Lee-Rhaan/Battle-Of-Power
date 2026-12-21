# Fighter art and moveset coverage

## What players see

All 203 fighters have a four-drawing animated stance in character selection. Each side loads its own transparent WebP strip. An offline miss leaves the existing portrait in place. Reduced motion holds the first drawing.

In a fight, **Enhanced sprites** treats the fighter's native animation consistently through movement, attacks, hits and transformations. It resolves palette colors before reconstructing contours. The stage, fighter accent, nearby abilities and contact events affect light and shading. Costume changes, helper bodies, animation timing and attack reach remain under engine control. Custom shaders and screen backdrops keep their original rendering. **Enhanced sprites** is the default at every detail level. Changing arena detail to Performance leaves the fighter art alone. The game respects a saved **Classic sprites** preference.

## Standing height and lighting

Version 7.3.0 uses **76 units** for each fighter’s median standing height in a 320-unit-wide playfield. Both axes use the same multiplier. Each fighter keeps their own build, breathing cycle, crouch, attack poses and changes of form. The camera can still pull back to frame an attack or two distant fighters.

![Six fighters standing at the same zoom before and after the change](fighter-height.webp)

The image shows the earlier 7.1.0 to 7.2.0 adjustment to 88 units. It uses the combat shaders on the first idle pose in neutral lighting. The guide marks the target. The numbers describe the whole standing cycle, so a single pose can sit slightly above or below it. The [203-fighter measurements](fighter-height.csv) cover 1,251 standing frame entries from the game’s sprite archives and animation files. The 7.1.0 heights are estimates from the older scale rules, before texture padding and camera projection. The game converts these units to screen pixels at the current camera zoom.

The build reads the first idle action, resolves linked sprites, ignores transparent borders and includes each frame’s vertical scale. It excludes Blackbeard’s crouching taunt from the sample. Twelve fighters have measured landmarks for props or effects above the head. For example, Nnoitra’s 128-pixel silhouette includes the crescent blades. His standing body spans 78 pixels. The build checks these measurements against the sprite group and median silhouette on each import. If they change, inspect the new idle frames before updating the landmarks.

The compiler rescales the fighter and literal attachment points together, then checks the written scale within 0.01 game units. The combat audit retains M. Bison as its roster reference. His canvas padding has no effect on the target. A standing weapon alone no longer triggers the camera’s extended wide shot. The final camera fit still considers visible sprites.

Enhanced lighting adds warm highlights and cool shadows along internal contours. Illustrated poses sample both sides of the light direction, with a sampling distance that follows zoom. Native poses reuse the existing contour samples. The compiler trims small invisible export margins from the packed texture coordinates before the match. It leaves the source rectangle, sprite ID and animation timing intact. No extra artwork downloads or rendering passes are required.

## Combat artwork in 7.8.0

The [final 30 packs](remaining-motion.csv) add **10,648 new illustrations** generated from the fighters’ own poses. All 203 roster entries now have in-match artwork. The engine still reads the original animation sequence, frame duration, offsets and collision data. Held poses and linked sprite IDs can share a drawing.

[Compare four poses from one action per fighter](remaining-actions.webp) in playback order. The sheet samples distinct poses and fits each one to its cell. It omits the arena, lighting and independently rendered effects. The comparison below shows the original stance, its new drawing and a sample attack or form. The two numbers identify the final sample by sprite group and number.

![Stances and action samples from all 30 combat packs](remaining-motion.webp)

### Coverage and exceptions

* Across 16,877 nonempty actions, 10,827 have all referenced IDs in the new atlases and 107 have some. The other 5,540 actions with available sprites retain native rendering. These include standalone effects, projectiles, interface art and cut-ins. Live palette remaps can also select the original indexed sprites.
* The atlases bind 12,501 sprite IDs to 10,726 distinct poses. Of those IDs, 554 are additional reactions outside the fighters’ own action lists, such as sprites requested by an opponent’s throw. For Genos, the crop excludes isolated pixels thousands of pixels below the body on 24 IDs while preserving the full source canvas and its origin.
* Deadpool has 64 new drawings. Two sheets could not be generated. The remaining 78 poses use the original artwork scaled during packing. They belong to group 30120, numbers 52–114, 116–123, 126, 137 and 150–154.
* The original files reference [2,829 IDs missing from the sprite archives](remaining-motion-gaps.csv). In 403 actions, every referenced sprite is absent. The count includes unused actions and effects. It cannot tell us how many player commands are reachable. See the [engine checks](match-audit.md#combat-checks-in-780) for the startup comparison.
* The 158 WebP pages total 133.5 MiB on disk. Individual packs range from 0.5 to 12.2 MiB. The game prepares only the selected packs. The shared GPU pose cache remains capped at 24 MiB. Decoded pages and other game assets use additional memory.

## Dragon Ball combat artwork in 7.7.0

The [30 Dragon Ball packs](dragon-ball-motion.csv) contain **10,898 new drawings**. Each illustration uses a pose from the corresponding fighter’s sprite archive. The engine looks up the drawing by sprite group and number, so a held frame or a shared pose uses the same image every time. Timing, the source canvas, attachment points and collision data still come from the fighter. This includes airborne attacks, hit reactions, throws and form changes.

The [roster comparison](dragon-ball-motion.webp) shows a source stance, the illustrated stance and a sample from the packed combat textures for each fighter. The numbers identify the last sample. The [second sheet](dragon-ball-forms.webp) shows different forms and samples from individual attacks, including Vegito’s repaired aerial combo. Both sheets show the textures before stage lighting and real-time palette changes.

![Dragon Ball roster with original and illustrated poses](dragon-ball-motion.webp)

![Dragon Ball form and attack samples](dragon-ball-forms.webp)

### How to read the inventory

* The original animation files contain 11,536 nonempty actions and reference 47,435 distinct sprite IDs, counted separately per fighter. Of the 12,375 IDs bound to illustrations, 861 are extra reactions outside the fighter’s own actions that can be requested during throws.
* In the source inventory, 7,599 actions use at least one new drawing and 7,572 use illustrated IDs throughout. The 35,081 native IDs include standalone projectiles, lighting, particles, portraits, disintegration fragments and other effects. The renderer keeps alternate palette mappings on the original indexed sprites when a color change carries gameplay information. This can include forms such as Goku DBS’s Ultra Instinct and Gogeta’s recolors. Android 17 uses his published default outfit for the new art.
* The [source gaps](dragon-ball-motion-gaps.csv) list 840 references with no corresponding sprite in the archive. In 287 source actions every referenced sprite is absent. Goku DBS accounts for 784 IDs and 279 of these actions. These figures include unused actions and effect controllers. They do not count missing player moves. The inventory uses the original files so the duplicate headers in Vegito’s source remain comparable to earlier audits.
* The 159 WebP pages total 139.5 MiB. Individual sets range from 0.8 to 11.6 MiB. Only the selected packs are prepared for a match. The GPU pose cache has a 24 MiB limit shared across fighters. Decoded artwork and other game resources use additional memory.

The [combat audit](match-audit.md#dragon-ball-combat-checks-in-770) describes which paths were exercised and which still need playtesting.

## Bleach combat artwork in 7.6.0

The [43 combat packs](bleach-motion.csv) contain **7,628 new drawings** mapped to 8,899 sprite IDs. The illustrations were generated from each fighter’s original poses. Alternate versions use their own source archives. Repeated frames keep their original timing, and linked IDs can share one drawing. The artwork loads through the in-match **Enhanced sprites** setting.

The [roster comparison](bleach-motion.webp) pairs the original on the left with the packed texture on the right, before arena lighting. The numbers identify the sprite group and number.

![Original and illustrated combat sprites for all 43 Bleach roster slots](bleach-motion.webp)

The [transformation comparison](bleach-forms.jpg) follows the opening actions of 14 form changes, plus Tōshirō’s winged dash. The engine test enters these states and checks each opening action and drawing. The combat tests also lock the illustrated silhouettes in those sequences. See the [match audit](match-audit.md) for the test procedure and known source issues.

[Compare nine corrected sequences](bleach-revisions.webp) against the original sprite and the first 7.6.0 build. The second pass replaced 24 drawings, including Yoruichi’s 12-frame spinning kick, Ikkaku’s spear and Äs Nödt’s bow. It added 17 paired poses from the two Zangetsu packs. Both fighters in these particular frames belong to the same source sprite. They do not spawn additional fighters.

### Coverage and limits

* Of 13,985 nonempty animation actions, 7,605 use illustrations. Of these, 63 also use available native sprites. Another 6,227 use native sprites alone. Actions include separately animated hits, projectiles, helpers and effects. One ability can use several actions.
* The original action files reference [1,937 sprite IDs missing from their own archives](bleach-motion-gaps.csv). In 153 actions every referenced ID is absent. No substitute poses are assigned to those references.
* An additional 584 atlas bindings cover poses outside each fighter’s own action list, including reactions that another fighter can request during a throw.
* The build checks the source archive digest. An unmatched archive, an alternate palette remap, or an unmapped ID retains native handling. The engine still controls timing, movement, collisions and effects. The largest individual pack is 11.4 MiB on disk. The existing 24 MiB GPU pose cache is shared across a match.

## Naruto combat artwork in 7.5.1

The [combat audit](naruto-combat.csv) and [motion inventory](naruto-motion.csv) cover the same 56 roster entries. Version 7.5.1 adds 82 sprite bindings and replaces 14 earlier illustrations. Kakashi's group 3000 now has 22 armoured poses, including the winged attacks. Only the illustrated body uses normal alpha blending during full additive lighting. Fades, weapon effects and aura layers keep their own blend settings.

The pairs below show the original sprite on the left and the new texture on the right, before arena lighting.

![Kakashi's 22 Susanoo poses paired with the source sprites](kakashi-susanoo.jpg)

The 56 packs now contain 12,566 drawings counted per fighter, covering 14,553 sprite IDs. Of 16,987 nonempty animation actions, 9,519 use illustrated art. These include 95 that also use native sprites. Another 7,441 use native sprites alone. The remaining 27 actions reference only [missing source IDs](naruto-motion-gaps.csv). No replacement art was assigned to absent source IDs.

## Naruto combat artwork in 7.5.0

The [roster inventory](naruto-motion.csv) covers 56 fighter slots, including alternate versions, Boruto and Goruto. The 55 new packs contain **12,348 drawings** generated from the game's pose references. Two summoned fighter poses share the same artwork across Kabuto and Orochimaru. The existing Neji pack contributes another 137 drawings. Together the packs map 14,471 sprite IDs to 12,485 drawings counted per fighter.

The left image in each pair shows the original sprite. The right image shows the combat texture before battle lighting. The numbers identify its group and sprite number. Some moves draw a summoned fighter, a weapon or an effect separately from the main body.

![Twelve attack, transformation and reaction frames from the original and illustrated packs](naruto-motion.webp)

### What the numbers mean

- Of 16,987 nonempty animation actions, 9,491 use illustrated artwork. Of these, 137 also reference native sprites. Another 7,469 use native sprites without an illustrated pose. Actions include effects, projectiles, cut-ins and other helpers. One move can use several actions.
- The packs also bind 1,031 IDs outside the fighters' own animation lists. These include reactions that another fighter can request during a throw.
- The original animation files reference [334 IDs absent from the matching sprite archives](naruto-motion-gaps.csv). In 27 actions every referenced ID is absent. These references predate the artwork. Their purpose and reachability can vary. The game retains its original handling for them.

The new drawings cover movement, attacks, transformations and reactions. The art pass preserves the original animation files, frame timings, collision boxes, commands and state controllers. Alternate palette remaps, some transformation inserts, afterimages and separately rendered effects keep the game's native rendering. The two Raikage slots follow their respective archives. The Raiton Mode archive (`raikage_a_konn12`) contains a caped fighter with a hammer, while `raikage_ay` contains the blond fighter with gold gauntlets.

The build matches each pack to the SHA-256 of its source sprite archive. It checks the published motion catalog against the fighter report. The regression tests cover the expected sprite IDs, source rectangles, offsets, visible pixels, page sizes and a 16 MiB download limit per pack. Only the selected fighters need their pages for a match. The renderer retains its existing 24 MiB pose texture cache.

## One Piece combat remasters

### Combat frame audit in 7.4.1

[Review the 129 changed frames](motion-review.webp) from the shipped textures. The [frame list](motion-changes.csv) gives each sprite’s group, number and animation actions. Thirteen packs gained **127 new drawings**. Two more sprite IDs share artwork with another frame. This adds 94 previously unmapped IDs and replaces the artwork for 35 Egghead Luffy IDs. Examples include Chopper’s Monster Point, Jinbei’s punch, Aokiji’s ice reform and the sword sequences for Shanks and Zoro. The frame changes leave animation timing, attack reach and collision boxes intact.

The [audit of all 45 combat packs](motion-audit.csv) covers 10,959 nonempty actions and 52,396 distinct sprite IDs counted per fighter. Of the 6,948 actions that use a pack, 49 also use native sprites. Native artwork includes particles, props and deliberate silhouettes. A mixed action alone does not establish that a fighter drawing is missing.

The [source gap list](motion-gaps.csv) identifies 2,047 sprite IDs referenced in animation files but absent from the corresponding source archives. Of these, 1,090 belong to Kaido. Some references may be placeholders or unused. Without a source pose, the audit cannot establish what should appear or whether a move is affected. The game retains the original handling for those references.

### Changes in 7.3.0

All 43 One Piece sets beyond Egghead Luffy now have individually redrawn frames. Luffy’s existing pack was the reference. Mihawk received 16 new drawings and 219 refined illustrations. The other 42 sets received **298 new drawings and 9,684 refined illustrations**. The 85 source-based remasters across the 43 sets still carry effects such as afterimages. A new drawing replaces an existing pose and keeps its original sprite ID, timing, canvas and anchor.

The new artwork covers breathing cycles, movement and selected attacks, including Kaido’s club swings and dragon frames, Blackbeard’s eating taunt and Whitebeard’s polearm swings. For existing illustrations, the offline pass used the uncompressed artwork, neural edge reconstruction, local contrast and color adjustments. It preserved the masks of 48 previously corrected transition poses. Across the 11,105 mapped sprite IDs of these 42 fighters, median texture height went from 202 to 325 pixels. Texture height measures stored detail. It is independent of the smaller standing size on screen.

#### Where the 9,903 refined poses came from

The 9,903 poses started from earlier AI-generated drawings and composites. The 7.3.0 pass refined those drawings offline. The 314 fresh drawings in this release are counted separately.

The audit traced all 9,903 refined poses to 148 generated sheets. Each sheet matched the corresponding saved generation file by SHA-256. Extracting the drawings again reproduced all 9,902 distinct source cells byte for byte. Two Wano Zoro trail frames (0/205 and 0/215) share one drawing with different transparency masks. The separate 85 source-based remasters include flashes, trails, silhouettes and other effects.

These examples show the original game sprite, the earlier generated drawing and the refined combat texture at the same display size. All ten come from the 9,903 refined poses.

- [Mihawk, Sanji, Shanks, Wano Zoro and Kaido](one-piece/origins-1.webp)
- [Ace, Robin, Chopper, Whitebeard and Nami](one-piece/origins-2.webp)

#### Compare combat poses

Each image shows the previous and current textures in pairs at equal scale. The green bar marks the new version. The numbers identify the sprite group and number. Each row includes two new drawings and one example of the broader detail pass. These previews omit battle lighting. See the [frame inventory](one-piece-motion.csv) for every redrawn ID and the exact size of each download.

| Texture comparison | Fighters |
| --- | --- |
| [Group 1](one-piece/combat-1.webp) | Ace, Akainu, Aokiji, Arlong, Blackbeard, Bonney |
| [Group 2](one-piece/combat-2.webp) | Both Brooks, Buggy, Captain Morgan, Chopper, Crocodile |
| [Group 3](one-piece/combat-3.webp) | Doflamingo, both Frankys, Fujitora, both Jinbeis |
| [Group 4](one-piece/combat-4.webp) | Kaido, Katakuri, Kid, Kizaru, Kuma, Law |
| [Group 5](one-piece/combat-5.webp) | Lucci, Nami, Rayleigh, Robin, Roger, Ryokugyu |
| [Group 6](one-piece/combat-6.webp) | Sanji, Sengoku, Shanks, Shiryu, both Smokers |
| [Group 7](one-piece/combat-7.webp) | Usopp, both Whitebeards, all three Zoros |
| [Mihawk](mihawk-comparison.webp) | Stance, run and sword movements |

#### Combat and rendering

All illustrated fighters now use four opacity-weighted samples when a screen pixel covers more than 1.3 texture pixels on either axis. This reduces flicker along narrow edges during camera movement. The renderer records the fighter’s identity before capturing afterimages so trails can use the same artwork.

The 43 fighters beyond Egghead Luffy gain 265 short inputs for quarter-circle moves. For example, down, forward and A within ten ticks can trigger the full roll even if the touchscreen misses down-forward. The engine accepts the final direction and button together. Existing command names, power requirements and form checks still apply. Conflicting short inputs are skipped. Luffy keeps his own input corrections.

Whitebeard and Whitebeard Prime remember the last basic attack while the CPU is in control. The two most frequent openers have a 75-tick repeat delay and the others have a 30-tick delay. A different basic attack replaces that memory. Combo cancels and human inputs remain available. The CPU can close the gap from 60 units for Whitebeard and 48 for Prime. Mihawk’s alternate CPU entry for specials now checks the same cooldowns as his ranked moves.

### Coverage

Version 7.1.0 introduced illustrated combat artwork for the 43 active One Piece fighters beyond Egghead Luffy, including alternate versions. The [roster comparison](one-piece-roster.webp) shows the first remaster and the illustrated version of each fighter’s opening stance. The examples below compare original sprites with the packed combat artwork at matching sizes before arena lighting.

![Punch, staff, suit, sword, Monster Point and dragon poses at the same scale](one-piece-combat.webp)

The packs contain **10,310 AI-assisted illustrations and composites** and **85 source-based remasters**. The 10,395 unique poses serve 11,443 sprite IDs, including 11,357 IDs with illustrated artwork. Of the 6,155 actions that reference these packs, 6,146 use at least one illustrated frame. An action can also include native effects or helpers. See the [per-fighter counts and download sizes](one-piece-motion.csv).

Redraws use the original poses as guides. The offline process compares silhouettes, proportions and color against the source, then packs each accepted drawing at its original position in the animation. The [earlier cleanup](one-piece-followup.webp) includes Brook’s running cycle, Chopper’s reaction, Franky’s supporting characters, Robin’s arm movements and Zoro’s sword streaks. The source-based remasters preserve effects such as Kaido’s dragon flash, Robin’s arm lattice and Shiryu’s fading outlines. [Real-ESRGAN animevideov3](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) and [Anime4K](https://github.com/bloc97/Anime4K) refine edges and shading offline.

The compiler matches the source archive digest and stores each pose as 13 unsigned 16-bit fields sorted by sprite group and number. The engine searches that index after sprite remapping. The original fighter still selects every frame, attack, collision box and transformation. Default external ACT colors can use the pack. Alternate palette remaps, separate particle effects and unmapped sprites keep the native renderer.

The 365 WebP pages for these 43 fighters total about 272.1 MiB, up from 168.1 MiB in 7.2.0. Each set is 2.4–11.8 MiB. Only selected sets load for combat. Mirror matches share pages, aliases share textures and the same 24 MiB texture cache serves both players. The combat tests check the source geometry, the original 1,047 shared sprite links and the additional Franky link and nonempty rectangles on every page.

The picker starts fetching art as players choose fighters. Before the first visible frame, the engine passes the exact page filenames for the loaded teams to the browser. This works in Cup matches and other modes that skip selection. The browser retries a failed load once. Each completed page renews the eight-second wait, up to 30 seconds for the lineup. If a worker stalls for four seconds, the browser tries its image decoder and frees the queue. A fighter with a missing or incorrectly sized page releases the partial download and uses the standard contour renderer for the entire match. A complete opponent keeps their illustrations. Hiding the HUD, a late download or a new round cannot switch packs. A new match can try loading again.

For regression checks, include Nami and Sanji’s movement and attacks in sprite group 8805, Sanji’s suit in 61, Chopper’s Monster Point in 300, Bonney’s change in 3004 and Kaido’s dragon in 22202. Check both directions, a palette swap and a rematch. Confirm that thin weapons keep their original reach and that translucent smoke still fades away.

## Luffy (Egghead) in combat

Egghead Luffy’s pack maps 1,876 sprite IDs to illustrations, composites and source-based remasters. The 7.4.1 drawings include Giant Head, Giant Hand, Gear 4 reach and stretch attacks. The open hand, closed fist and finishing sandal use separate drawings. The longest attacks retain their original limb paths. Twelve Gear 5 poses keep their previous remasters, covering the spin (0/1686–1688), cloud (0/1721–1725) and flurry (0/1749–1752).

All 702 AIR actions that use this pack retain their source timing, original sprite IDs, anchors and collision boxes. Coverage includes movement, guards, attacks, taking damage, abilities, transformations and helpers. The other 225 nonempty actions use native rendering and include separate effects, cut-ins and unresolved source IDs. The game keeps the original inactive hold at the end of action 305 to match its extended hurt box.

The compiler checks the original SFF digest against `tools/engine/motion/luffy/atlas.json` before publishing the pack. Each frame row records the group and number, original canvas size, visible rectangle, page number and destination rectangle. Both rectangles use left, top, width and height. The renderer looks up the actual sprite after remapping, including linked poses, so timing and facing stay tied to the source. A palette override keeps indexed rendering.

The optional 32 WebP pages total about 23.4 MiB. The same pre-match loading rules apply to Egghead Luffy. The selector uses four newly illustrated Egghead poses with the same outfit as the attack strip.

A worker decodes one page at a time and stores nontransparent pixel runs by row in CPU memory. It indexes the runs every 128 pixels so a new pose can skip unrelated artwork to its left. Canceling a selection also interrupts any active decode for the discarded pages. The renderer uploads only a pose's exact rectangle on a cache miss. A 24 MiB WebGL texture cache shared by both sides reuses poses across repeats and aliases, evicts the least recently used poses first and releases them at match end. This limit covers motion textures only. CPU memory for the decoded rows depends on the selected fighters. Luffy’s rows use about 121 MiB in Chromium, shared when both players choose him. Changing the selection cancels unused pages. Browsers without worker canvas support crop the pose on a regular canvas.

### Checking Luffy’s controls

Directions are relative to the opponent. Roll from down toward forward or back, then press the button. The original diagonal inputs still work. A quick roll completed within 10 ticks also works if the touch pad misses the diagonal sample.

| Gear 5 button | Down to forward | Down to back |
| --- | --- | --- |
| A | Rubber Ray | Gigant Stomp |
| B | Giant Assault | Rolling the World |
| C | Giant Hand | Sky Fury |
| Y | Giant Throw | Giant Head |
| Z | Giant Lift Up | Se Desconocieron |

The A moves require grounded control. Both C moves need 2,000 power. The other eight require 1,000. For Gigant Stomp, check the rising kick, impact, recovery and a second summon. For Giant Hand, watch the fingers close on the grab and stay closed as the arm rises. For Sky Fury, wait for the final sandal after the punches.

At 3,000 power on the ground, down to forward plus X enters Nightmare from base form and starts Ultra Slash in Nightmare. Plain X keeps BoundMan and Elephant Gatling respectively. In Nightmare at full meter, check plain Y for Gigant Gatling, down to forward plus Y for Sword MAX and down to back plus Y for Taunt.

#### Gear 4 TankMan

From base form, stand on the ground and **hold Down and tap X** with at least 1,000 power. Keep holding Down through the button press even at full meter. TankMan spends 1,000 power once. After inflation, walk forward or back to set up a strike.

| Button | Action |
| --- | --- |
| A | Lunge into a quick belly check. |
| B | Curl into a rolling charge. Contact ends the roll. |
| C | Wind up a longer, harder cannon strike. |
| Y | Brace just before a normal or special melee hit to rebound. Throws and projectiles bypass the counter. |
| X | Leave the stance when ready to act. |

The stance lasts 600 game ticks (about 10 seconds at 60 Hz). An attack in progress can finish. A clean hit or throw interrupts the form. The Egghead pack supplied the input, animations and collision boxes but lacked the combat states. The timing, damage and controls above are reconstructed. Watch for alternating steam and a moving highlight on the illustrated armor that speeds up on attacks.

## What is illustrated

The [fighter inventory](illustration-coverage.csv) covers 70,238 distinct nonempty actions and 308,226 sprite references, counted once per fighter and sprite ID. The source includes effects, helpers, reused poses and animations that never draw a fighter. These counts describe the material to review. They cannot predict an exact number of drawings needed.

The separate action-sheet library contains 812 stance drawings and 32 attack drawings across six fighters. Its coverage report counts whole sets submitted through that library. The compiler publishes 44 One Piece and 56 Naruto motion packs separately by sprite ID. The build keeps partial action-sheet sets out of combat.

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
