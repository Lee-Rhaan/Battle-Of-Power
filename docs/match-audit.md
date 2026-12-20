# Battle Rhythm match audit

[The roster table](match-audit.csv) covers all 203 playable packs, including separate versions of the same fighter. It records where a controller change applies and how much combat art each pack uses. A blank measurement means that the sample had no readable pose.

Version 7.6.0 updates the two atlas columns for the [Bleach roster](bleach-motion.csv). The measurements and controller counts in the main roster table retain the 7.4.0 baseline.

## Bleach combat checks in 7.6.0

The [sprite inventory](bleach-motion.csv) covers 43 fighter slots. Each pack is keyed to the original sprite archive. The compiler keeps the existing command bindings for these fighters. Movement, collision boxes, meter costs, helper lifetimes and transformation triggers still come from their installed scripts.

`TestMatchBleachForms` starts 14 transformation states across seven fighters. It reads each installed animation file and verifies the action number and opening atlas lookup. For example, Renji’s state 3500 starts action 132501. This check covers entry into a state. It cannot test all input conditions, cancellations or the rest of the sequence.

The baseline scan found nine direct references without a matching compiled state. Ichigo’s CPU references 470 and 640, Mayuri’s CPU references 220, and Shunsui’s conditional controllers reference 104000, 104002, 104008, 105250, 109929 and 109979. These are separate from [missing source sprites](bleach-motion-gaps.csv). A reference alone does not establish whether a player can trigger it.

## Naruto combat checks in 7.5.1

The [per-fighter results](naruto-combat.csv) compare the installed scripts with the repair pass applied to a separate copy. The WASM engine compiled both sets. Each row counts distinct literal ChangeState destinations from negative states, including movement, defenses, commands and AI. The startup check initialized each destination with the fighter's own AIR table. Some states choose their animation later or inherit a pose. These checks do not simulate a complete match or exercise every input combination.

- All 1,719 direct entry states resolved. The comparison retained the existing compiled state numbers, 3,338 hit, projectile and reversal controllers with their damage expressions, and 7,477 helper calls with their IDs.
- The scanner found 155 calls to missing state numbers. The repair pass gives 82 a working destination or an explicit end. Another 73 helper and hit-override calls now check the loaded state table before running. When the target is absent the engine skips that helper or keeps the normal hit reaction. These guards cannot recreate a missing script.
- The startup column counts 28 literal animation fixes. Four additional costume-dependent lookups in Gaara and Kabuto use matching base actions when the requested variant is missing. Five conflicting helper definitions in Kakashi and Sasuke (The Last) now have separate state numbers.
- The recovery checks count active ticks. A detached victim returns to their own states after 120 ticks with the attacker idle or defeated. Extreme vertical displacement has a 120-tick limit, extended to 360 while bound. A borrowed state chain has a 720-tick limit. Very long custom sequences should be checked against these limits.
- Browser checks load each pack, validate frame placement and mirroring, and exercise alternate palette handling. The [Susanoo comparison](fighter-art.md#naruto-combat-artwork-in-751) shows the source and illustrated frames before lighting.


## Reading the numbers

* AIR actions include effects and helpers. The 308,226 referenced sprite IDs across the roster include linked sprites that reuse art. An action counts as using an atlas when at least one referenced frame is mapped. A complete redraw requires checking the remaining frames individually.
* The 143 combat atlases include 44 One Piece, 56 Naruto and 43 Bleach packs. The [two sheets for Neji (Gabrieldra)](../tools/engine/motion/neji_gabrieldra) contain 137 poses mapped to 202 IDs in 91 of 106 actions. The other 60 fighters still lack combat atlases. Selection artwork is tracked separately.
* Heights are medians of visible source pixels in actions 0, 20, 200 and 5000. The wider sample of 4,580 pose IDs also includes actions 5, 21, 120, 130, 5001, 5010, 5020 and 5030 where available. Weapons, effects and isolated pixels affect this measure. Compare poses within a pack before applying the [standing height standard](fighter-art.md). Genos has a 69-pixel idle and a 3,280-pixel walking extent because of distant pixels.
* The controller columns count matching instructions in the baseline scripts. The scan found 527 scale changes across 25 fighters, six repeated low-health flashes and 251 extreme shake controllers across 59 fighters. CPU charge marks the eleven added routes and Genos's repaired route. Existing means this change leaves the pack's charging routes alone.
* The baseline was the published 7.3 content. The asset host denied six script requests. For those files the audit used the pinned source packs for Sukuna (Shibuya), Ben (Master Control and Ultimate Alien), Vegito (SSJ and SSJBlue), and Tanjiro (WaterBreathing). The compiler check used locally installed One Piece packs and the remaining roster's baseline scripts with the targeted controller changes applied.

## Regression checks

Use a disposable prepared build with the patched engine and installed roster. From the repository root, set `BUILD` to that build's absolute path and run the following.

```sh
cp tools/tests/engine/bop_match_test.go tools/tests/engine/bop_bleach_test.go "$BUILD/engine/src/"
export BOP_CHAR_ROOT="$BUILD/content/chars"
cd "$BUILD/engine"
GOOS=js GOARCH=wasm GOEXPERIMENT=arenas go test -vet=off -buildvcs=false -c -o match-tests.wasm ./src
"$(go env GOROOT)/lib/wasm/go_js_wasm_exec" match-tests.wasm -test.run '^TestMatch' -test.v
```

These tests compile the roster and exercise individual controllers. They check Ace's release at five offsets in both directions, Jinbei's descent with three initial velocities, mirrored drawing alignment, charge gain and interruption, and Whitebeard's full-meter choices. The CPU test presents repeated opportunities at fixed spacing. It cannot assess an entire match.

## Match checks for release

* Watch Rayleigh, Whitebeard and Mihawk idle, walk, guard and take a hit on both sides. Compare shoulder width and ground contact. Check Mihawk's crouch cycle and transitions below 40% life.
* Throw Entei at a stationary target, then try moving after release. A moving target should be able to dodge.
* Catch a rising Sanji in Jinbei (PintaX)'s Haki. Check the landing, return of input control and camera recovery.
* Watch both Whitebeards at several meter levels. Check that the quake settles, specials remain available after recovery and different follow-ups appear. Verify Genos can interrupt charging when approached.
