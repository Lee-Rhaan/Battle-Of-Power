# Battle Rhythm match audit

[The roster table](match-audit.csv) covers all 203 playable packs, including separate versions of the same fighter. It records where a controller change applies and how much combat art each pack uses. A blank measurement means that the sample had no readable pose.

Version 7.8.0 updates the two atlas columns for the [last 30 packs](remaining-motion.csv). The measurements and controller counts in the main roster table retain the 7.4.0 baseline.

## Combat checks in 8.0.0

[The combat table](combat-8.csv) gives separate results for all 203 playable packs. This release changes CPU decisions and repairs native controllers. The build still uses the existing sprite sheets, action timing, authored attacks and collision boxes.

### What changed

* The CPU remembers its last eight attack entries against the current opponent. A blocked strike or a close attack that missed loses priority at that distance. Throws gain priority against a standing guard, projectiles gain priority at range and counters gain priority under pressure. The history expires. Multi-hit moves occupy one slot, and a projectile that is still travelling doesn't count as a miss.
* A short cooldown also applies to neutral attacks that the original AI starts outside the ranking system. It does not stop human inputs, helpers, borrowed states or active combo follow-ups. The additional CPU choices run after the ranked moves get a chance. They reuse the fighter's command conditions, including form flags and resource gates. Ambiguous combinations of inputs and game conditions stay with the original script.
* CPU fighters release their energy reserve when they can pay for the objective. They reconsider a goal after a form change or when its prerequisites disappear. Four Goku DBS forms and one Gotenks form use the variable cost from their commands. The new planning probes never pay meter or set a transformation flag.
* Sixteen additional transformation entries across 14 packs join the ranked choices. The ten Awakening routes enter through state 550 and retain the original wind-up. The others cover Hashirama, Kabuto Cloak, Madara All Forms and Sasuke Rinnegan. Cosmic Garou's template contains other form commands but its native script locks the pack to form 4. Those commands remain outside the selector.
* Obito's Rikudou activation was unconditional. It now waits for the helper spawned by the transformation. Toshiro's native adult-form AI now tests for Bankai and the same 2,000 power as the player command. Neji Gabrieldra's two hit sounds once again have separate form conditions.
* Sagat, Bang, Blackbeard Kuro and Reverse Flash now target the corresponding working states from their own packs. Bison's missing Zero Counter now uses his held counter pose, spends 2,000 power, then enters his existing hard punch or kick. Sukuna Shibuya's missing super jump uses his jump startup and returns control in the normal airborne state. These last two are reconstructed behaviors. The super jump launches at 1.25 times the native vertical speed.
* The recovery checks for missing states, abandoned throws, prolonged offscreen movement and orphaned effects now cover the playable roster. The guards allow active bindings, timed effects and ordinary launches to finish.

### How to read the comparison

Each side ran 240 seeded decisions per fighter in the WebAssembly engine, varying distance, enemy state, health and power. Each decision starts with ground control and runs the installed state -2 controllers. After a selection the simulation records an attack entry for the next decision. This isolates selection from movement, timing and opponent damage.

| Measurement across 48,720 scenarios per version | Before | After |
| --- | ---: | ---: |
| Attack selections | 27,255 | 31,022 |
| Distinct fighter and attack pairs | 2,092 | 2,275 |
| Consecutive selections of the same attack | 153 | 113 |
| Distinct ranked choices including charge and movement | 2,078 | 2,089 |

An attack here means a ranked special or super, or a state containing a HitDef, Projectile or ReversalDef. Consecutive repeats compare successive attack selections by the same fighter, skipping non-attacks. The CSV counts distinct state numbers per pack. Its first four numeric columns describe the updated build. The 1,136 alternatives are additional ways to select existing attacks, some of which already had native AI. They overlap with the 5,002 tracked attack states.

The neutral sample showed more distinct attacks for 89 packs, the same number for 105 and fewer for nine. A zero can indicate an absent intro helper. Further tests exercised air, crouch, command controllers and selected helper prerequisites. All 22 attack states seen only in the baseline sample were selected again in follow-up scenarios. The last was Luffy’s standing reversal with Gear 5 active and the opponent attacking.

The neutral sample selected 106 of 156 ranked form entries. The other 50 were selected in targeted tests with required conditions such as a previous transformation, sufficient watch charge or a later round. Each form's opening action also loaded. The tests do not establish that a full live match will reach every form or that every follow-up hits.

The local comparison used the published 7.7 combat scripts, which the 7.8 art update preserves, with reconstructed director profiles and the same starting weights on both sides. Eight animation files came from local source packs. Exact choice counts can change in a clean release build. The [engine checks below](#regression-checks) run on the installed build, including the seeded decision sweep, form-choice fixtures and roster-wide destination checks. The local run did not include rendered tournament matches.

## Combat checks in 7.8.0

The last 30 packs use the same commands, animation files, collision boxes and state controllers as before. The build keeps their input profiles unchanged when it finds new artwork. The regression suite checks an ordinary attack and a second opening for each fighter, including cases where the state number differs from the animation number. The check looks up the first drawable sprite. For example, Orochi’s action 200 starts with eight ticks of invisibility before sprite 9,10. A regression test checks both the delay and the sprite.

The local WebAssembly comparison uses the same installed scripts on both sides of the artwork change. It compares the compiled state numbers, then enters each literal state referenced by a ChangeState controller from a negative state. These include movement and CPU routes. Different commands can use the same state. Computed destinations fall outside this check.

* The comparison found the same 10,626 state numbers across these packs and the same 1,845 resolved entries. Eleven literal targets were already unresolved. They belong to Bang (612), Shibuya Sukuna (80 and 397), M. Bison (750), Sagat (255, 300, 310, 320 and 195500) and Reverse Flash (62 and 72).
* Of the 1,748 entries that selected an animation immediately, 1,742 used packed art and 1,721 had every referenced ID in the atlas. Ben Master Control state 133251 and Sun Wukong state 3200 start without drawable IDs. Ben Ultimate Alien states 56200 through 56500 in steps of 100 use single-pixel placeholders. The other entries can choose their animation later or inherit one.
* Local Chromium tests checked both facing directions, sprite offsets, texture reuse, cache limits and cleanup for the [new combat art](fighter-art.md#combat-artwork-in-780). A separate check compared floor pixels after repeated heavy hits and slams across all 99 arenas and verified that the brief shockwave and background reactions still fired.

These tests do not play every possible sequence, verify every drawing by eye or measure frame pacing on physical phones.

## Dragon Ball combat checks in 7.7.0

The [per-fighter comparison](dragon-ball-combat.csv) covers 30 packs. The WebAssembly engine compiled all 203 roster entries. Each Dragon Ball pack was checked against a copy of its installed scripts before the repairs.

- All 1,294 previously resolved direct entry states still loaded. Three reconstructed Majin Buu specials bring the total to 1,297. A direct entry is a distinct literal state number called from a negative state. Several commands may share a state, and a state can start an animation on a later tick.
- All previously compiled state numbers, 2,577 existing hit, projectile and reversal controllers with their damage expressions, and 7,282 helper calls were retained. The three new attacks bring the hit controller count to 2,580.
- Of 91 unresolved literal calls, 44 now have a destination or an explicit exit. The other 47 check the installed state table before running. These include optional effects, alternate endings and a CPU-only Final Flash branch for a Vegeta form the pack does not supply. A guard prevents an invalid transition. It cannot recreate a missing move.
- Trunks’ SS1 air B input uses the shared air B controller. SS2 keeps its own sequence. Beerus, Gohan, GT Goku and Omni God Vegeta use existing attacks for missing combo links. Janemba returns to idle after the first round. Majin Vegeta’s missing landing state uses the existing bounce.
- Vegito’s SSJ aerial A+B and kick effect had the same action numbers as his C attack and swing effect. The compiler now preserves both sequences. Gotenks’ charge aura and binding ring, Vegeta’s Prince Pride aura and Omni God Vegeta’s speed effect have independent helper states. Timeouts clear missed attacks from Full Power Jiren and Majin Vegeta. The roster also shares the recovery guards for orphaned effects, abandoned throws and prolonged offscreen launches.

### Majin Buu inputs

The original commands and power gates exist, but the three move scripts are absent. These are new implementations based on available animations and collision boxes. Test the timing and balance against both human and CPU opponents.

| Move | Input facing right | Meter | Implementation |
| --- | --- | ---: | --- |
| Brutal Voice | Half circle forward + A | 500 | Existing cast with the voice ring and a short shockwave |
| Evil Kick | Half circle back + B | 500 | Advancing kick using action 605 because the original leg sprites are absent |
| Extermination of Humanity | Half circle back + C | 1,500 | Original casting action with three timed grenades aimed around the opponent |

### Verification and limits

The engine tests check 72 openings against the actual animation files and packed drawings. Separate tests exercise Buu’s costs, projectile placement and recovery, Android 17’s default and alternate colors, and the two missed-attack timeouts. A local Chromium WebGL run checked 12,375 bindings in both directions, including source offsets, texture reuse, cache limits and release after a match.

The [source gaps](dragon-ball-motion-gaps.csv) and [art inventory](fighter-art.md#dragon-ball-combat-artwork-in-770) distinguish absent sprites from native effects and indexed recolors. The tests do not execute every conditional combo, prove every input is reachable or measure frame pacing on physical phones.

## Bleach combat checks in 7.6.0

The [per-fighter results](bleach-combat.csv) compare the existing scripts with a repaired copy for all 43 Bleach packs. The [sprite inventory](bleach-motion.csv) tracks separately drawn poses, effects and absent source sprites.

- The WebAssembly engine compiled all 203 packs. All 1,430 previously valid direct Bleach entry states still loaded. This counts distinct literal ChangeState destinations from negative states, including movement and CPU choices. It excludes computed destinations. Of these entries, 1,286 now start with an animation. Others can inherit one or choose it later. The only two changes to startup results were Ichigo’s forward and backward aerial dashes.
- The source comparison retained every previously compiled state number, all 2,170 hit, projectile and reversal controllers with their damage expressions, and all 5,996 helper calls with their IDs. These counts include controllers in duplicate definitions. Splitting three overlapping definitions lets Aizen (Akashi), Ginjo and Zangetsu Kuro use the intended effects for different callers.
- The scanner found 114 missing literal destinations across state changes, helpers, hit overrides and opponent state assignments. The repair pass routes 27 to existing moves, matching effects or explicit exits. The other 87 now check for the state before running. This lets the normal recovery or hit reaction continue when an optional controller is missing. A guard cannot supply an absent move.
- Nine of those 114 references were direct entries. Ichigo’s CPU now uses the player’s Down+C states 450 and 650. Mayuri’s CPU uses 300 for B. Six Shunsui crossover reactions run only if the installed scripts provide their target states.
- The five literal startup repairs in the table use existing animations. Tōshirō’s missing adult ice cast uses his adult casting action 131800, which lasts through the large pillar at tick 50. His second freeze sends the victim to 13723. Nnoitra’s grab releases the victim into their own fall animation. Byakuya’s three petal layers see the release signal before their parent disappears, leaving independent swords in flight.
- Bleach shares the Naruto recovery limits below for runaway launches, abandoned throws, unbounded trails and orphaned effects. Portrait spawners in Byakuya, Ichigo Mugetsu and Kenpachi no longer inherit a standing sprite.

`TestMatchBleachForms` verifies the opening action and atlas drawing for 14 transformation states across seven fighters. Additional engine tests cover Ichigo’s dashes in four forms, Tōshirō’s ice cast, Byakuya’s petal release and offscreen recovery. Browser checks exercised all 8,899 sprite bindings in both directions with WebGL. The [comparison](bleach-revisions.webp) shows changes from the packed textures. These checks do not simulate every input, cancel, matchup or device.

## Naruto combat checks in 7.5.1

The [per-fighter results](naruto-combat.csv) compare the installed scripts with the repair pass applied to a separate copy. The WASM engine compiled both sets. Each row counts distinct literal ChangeState destinations from negative states, including movement, defenses, commands and AI. The startup check initialized each destination with the fighter's own AIR table. Some states choose their animation later or inherit a pose. These checks do not simulate a complete match or exercise every input combination.

- All 1,719 direct entry states resolved. The comparison retained the existing compiled state numbers, 3,338 hit, projectile and reversal controllers with their damage expressions, and 7,477 helper calls with their IDs.
- The scanner found 155 calls to missing state numbers. The repair pass gives 82 a working destination or an explicit end. Another 73 helper and hit-override calls now check the loaded state table before running. When the target is absent the engine skips that helper or keeps the normal hit reaction. These guards cannot recreate a missing script.
- The startup column counts 28 literal animation fixes. Four additional costume-dependent lookups in Gaara and Kabuto use matching base actions when the requested variant is missing. Five conflicting helper definitions in Kakashi and Sasuke (The Last) now have separate state numbers.
- The recovery checks count active ticks. A detached victim returns to their own states after 120 ticks with the attacker idle or defeated. Extreme vertical displacement has a 120-tick limit, extended to 360 while bound. A borrowed state chain has a 720-tick limit. Very long custom sequences should be checked against these limits.
- Browser checks load each pack, validate frame placement and mirroring, and exercise alternate palette handling. The [Susanoo comparison](fighter-art.md#naruto-combat-artwork-in-751) shows the source and illustrated frames before lighting.


## Reading the numbers

* AIR actions include effects and helpers. The 308,226 referenced sprite IDs across the roster include linked sprites that reuse art. An action counts as using an atlas when at least one referenced frame is mapped. A complete redraw requires checking the remaining frames individually.
* The 203 combat atlases cover 44 One Piece, 56 Naruto, 43 Bleach, 30 Dragon Ball and 30 other packs. The [two sheets for Neji (Gabrieldra)](../tools/engine/motion/neji_gabrieldra) contain 137 poses mapped to 202 IDs in 91 of 106 actions. Selection artwork is tracked separately.
* Heights are medians of visible source pixels in actions 0, 20, 200 and 5000. The wider sample of 4,580 pose IDs also includes actions 5, 21, 120, 130, 5001, 5010, 5020 and 5030 where available. Weapons, effects and isolated pixels affect this measure. Compare poses within a pack before applying the [standing height standard](fighter-art.md). Genos has a 69-pixel idle and a 3,280-pixel walking extent because of distant pixels.
* The controller columns count matching instructions in the baseline scripts. The scan found 527 scale changes across 25 fighters, six repeated low-health flashes and 251 extreme shake controllers across 59 fighters. CPU charge marks the eleven added routes and Genos's repaired route. Existing means this change leaves the pack's charging routes alone.
* The baseline was the published 7.3 content. The asset host denied six script requests. For those files the audit used the pinned source packs for Sukuna (Shibuya), Ben (Master Control and Ultimate Alien), Vegito (SSJ and SSJBlue), and Tanjiro (WaterBreathing). The compiler check used locally installed One Piece packs and the remaining roster's baseline scripts with the targeted controller changes applied.

## Regression checks

Use a disposable prepared build with the patched engine and installed roster. From the repository root, set `BUILD` to that build's absolute path and run the following.

```sh
cp tools/tests/engine/bop_*_test.go "$BUILD/engine/src/"
export BOP_CHAR_ROOT="$BUILD/content/chars"
cd "$BUILD/engine"
GOOS=js GOARCH=wasm GOEXPERIMENT=arenas go test -vet=off -buildvcs=false -c -o match-tests.wasm ./src
"$(go env GOROOT)/lib/wasm/go_js_wasm_exec" match-tests.wasm -test.run '^Test(Match|Naruto)' -test.v
```

These tests compile the roster and exercise individual controllers. They check Ace's release at five offsets in both directions, Jinbei's descent with three initial velocities, mirrored drawing alignment, charge gain and interruption, and Whitebeard's full-meter choices. The CPU test presents repeated opportunities at fixed spacing. It cannot assess an entire match.

## Match checks for release

* Watch Rayleigh, Whitebeard and Mihawk idle, walk, guard and take a hit on both sides. Compare shoulder width and ground contact. Check Mihawk's crouch cycle and transitions below 40% life.
* Throw Entei at a stationary target, then try moving after release. A moving target should be able to dodge.
* Catch a rising Sanji in Jinbei (PintaX)'s Haki. Check the landing, return of input control and camera recovery.
* Watch both Whitebeards at several meter levels. Check that the quake settles, specials remain available after recovery and different follow-ups appear. Verify Genos can interrupt charging when approached.
