# Battle Rhythm match audit

[The roster table](match-audit.csv) covers all 203 playable packs, including separate versions of the same fighter. It records where a controller change applies and how much combat art each pack uses. A blank measurement means that the sample had no readable pose.

Version 7.5.0 updates the two atlas columns for the [Naruto roster](naruto-motion.csv). The measurements and controller counts retain the 7.4.0 baseline.

## Reading the numbers

* AIR actions include effects and helpers. The 308,226 referenced sprite IDs across the roster include linked sprites that reuse art. An action counts as using an atlas when at least one referenced frame is mapped. A complete redraw requires checking the remaining frames individually.
* The 100 combat atlases include 44 One Piece packs and 56 Naruto packs. The [two sheets for Neji (Gabrieldra)](../tools/engine/motion/neji_gabrieldra) contain 137 poses mapped to 202 IDs in 91 of 106 actions. The other 103 fighters still lack combat atlases. Selection artwork is tracked separately.
* Heights are medians of visible source pixels in actions 0, 20, 200 and 5000. The wider sample of 4,580 pose IDs also includes actions 5, 21, 120, 130, 5001, 5010, 5020 and 5030 where available. Weapons, effects and isolated pixels affect this measure. Compare poses within a pack before applying the [standing height standard](fighter-art.md). Genos has a 69-pixel idle and a 3,280-pixel walking extent because of distant pixels.
* The controller columns count matching instructions in the baseline scripts. The scan found 527 scale changes across 25 fighters, six repeated low-health flashes and 251 extreme shake controllers across 59 fighters. CPU charge marks the eleven added routes and Genos's repaired route. Existing means this change leaves the pack's charging routes alone.
* The baseline was the published 7.3 content. The asset host denied six script requests. For those files the audit used the pinned source packs for Sukuna (Shibuya), Ben (Master Control and Ultimate Alien), Vegito (SSJ and SSJBlue), and Tanjiro (WaterBreathing). The compiler check used locally installed One Piece packs and the remaining roster's baseline scripts with the targeted controller changes applied.

## Regression checks

Use a disposable prepared build with the patched engine and installed roster. From the repository root, set `BUILD` to that build's absolute path and run the following.

```sh
cp tools/tests/engine/bop_match_test.go "$BUILD/engine/src/"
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
