# Battle Rhythm match audit

[The roster table](match-audit.csv) covers all 203 playable packs, including separate versions of the same fighter. It records where a controller change applies and how much combat art each pack uses. A blank measurement means that the sample had no readable pose.

Version 7.8.0 updates the two atlas columns for the [last 30 packs](remaining-motion.csv). The measurements and controller counts in the main roster table retain the 7.4.0 baseline.

## CPU duels in 11.0.0

### How to read a fight

* **On hit**, the CPU compares the defender's remaining stun with startup and travel time. A connecting launcher can raise the priority of an aerial follow-up. A blocked attack doesn't open that window. Optional CPU chains can stop at the existing recovery after repeated blocks or pushback. The compiler requires a separate animation exit and keeps the original inputs, costs and hit conditions.
* **On a miss**, the opponent checks whether the current animation still has an attack box ahead. For finite recovery, a short pursuit needs a reachable direct strike before the window closes. A fighter can still pursue a charging opponent. None of these decisions read buffered opponent commands.
* **Under pressure**, two blocks can trigger a 250-meter push block. Four recent eligible grounded impacts can trigger a 500-meter Breakaway. It releases the defender from ordinary standing or crouching hit reactions into their own state 0, uses the engine's six-tick hit protection and separates the pair. The two moves share a 210-tick cooldown. Throw and fall flags, scripted control, binds, dizzy, guard break, airborne states, partners, human control and safe mode prevent a combo escape.
* **With meter**, a CPU under repeated pressure can reserve 500 for defense. A confirmed opening or affordable finishing attack can take priority. The CPU can prefer a native counter during the recovery window, avoid charging into a threat and release a savings goal when a punish is available. Deferrals expire so the original commands remain available.
* **After a transformation**, the engine keeps separate observations for recognized forms, including positive-state avatar controls. Kaido can weigh Boro Breath at range and Tornado against an approach. Gear 5 can favor grabs and extended attacks, while Tankman can brace in guard range. Goku DBS, Vegeta and Ichigo weigh fast close attacks and ranged pressure in transformed states. Other forms use the shared timing and outcome rules.

### Where move data comes from

The build reads the installed commands and state definitions and generates a typed move table. At match initialization the CPU reads the installed AIR animation durations, active boxes, vertical reach and fighter scale. A dynamic animation or delayed helper can leave timing unknown. Missing evidence never proves that an ability missed or that it should be removed.

[Calibration data](../tools/engine/combat-samples.csv) contains 4,862 completed v10 attack sequences across 1,993 fighter, form and opening-state combinations. The engine starts each duel with a private copy of the relevant measurements. It updates reach, hit and block rates, interruptions, aerial performance and follow-ups during play. These are sequence-level observations. They can include later stages of a move or unrelated damage during the sequence. They are ranking inputs, never a source of damage or a substitute for the native collision system. A fighter that starts a strike via a different hold or dash state can defer the next repeated entry without suppressing the release.

### Results

| Measure | 102 pairings v10 | v11 | 12 long bouts v10 | v11 |
| --- | ---: | ---: | ---: | ---: |
| Attack starts | 3617 | 3507 | 1439 | 1402 |
| Repeated openers | 229 | 208 | 111 | 96 |
| Completed sequences with a recorded hit | 1092 | 1048 | 510 | 484 |
| Follow-up hits | 97 | 108 | 59 | 54 |
| Interrupted sequences | 858 | 904 | 411 | 402 |
| Special entries | 1433 | 1489 | 553 | 527 |
| Super entries | 367 | 364 | 174 | 162 |
| Transformation entries | 80 | 83 | 19 | 18 |
| Charge entries | 1017 | 1034 | 298 | 294 |
| Breakaways with control before further HP loss | 19 / 77 | 74 / 74 | 10 / 33 | 20 / 20 |
| Breakaways with HP loss within 12 ticks | 41 / 77 | 31 / 74 | 18 / 33 | 13 / 20 |

Every fighter started an attack in the roster run. The comparison also found trade-offs. The roster run had more interrupted sequences. In the longer bouts, fighters used fewer supers and connected fewer follow-ups. HP loss soon after an escape was still common, especially in longer bouts. The defender can respond but can still be hit again.

### Genos and move availability

[Eight focused comparisons](combat-11-genos.csv) put Genos on the left against Master Roshi, Whitebeard, Sanji and Vegeta with seeds 74 and 319. The Roshi pairing at seed 74 is also part of the pressure set. Repeated openings include normals. A sequence can begin with a normal and transition into the barrage.

| Build | Barrage entries / specials and supers | Repeated openers | KO wins | KO losses | Tick limit |
| --- | ---: | ---: | ---: | ---: | ---: |
| v10 | 103 / 181 | 43 | 4 | 2 | 2 |
| v11 | 104 / 187 | 51 | 2 | 4 | 2 |

Genos still favors the barrage. Requiring contact before cancelling into any of six techniques resulted in five losses in eight matches. A separate experiment limiting only the barrage to confirmed cancels increased repeated openings to 61. Neither rule shipped. Two narrower guard and range checks also increased repeated openings in these trials and were excluded.

The 240-scene neutral sweep selected 2,897 distinct fighter and destination pairs for v11 and 2,905 for v10. All 36 v10 choices absent at the initial seed were selected in follow-up checks covering 27 packs. Those checks vary rolls, phase, distance and meter without forcing states. They establish that the CPU could select those routes. They don't establish that every move will execute successfully in every matchup.

[All roster pairings](combat-11.csv) use seed 0 and a limit of 3,600 ticks. [Longer matchups](combat-11-pressure.csv) use seed 74 and up to 14,400 ticks. Both stop at KO. There are 204 player rows across 203 packs because the roster is odd. The calibration and replay sets overlap. Use these as regression checks. Independent win rates would require new matchups and seeds.

A repeated opener is a second consecutive attack sequence beginning in the same state. A follow-up hit requires an earlier successful sequence, an opponent still in a hit reaction within 12 active ticks and a hit from the next sequence. Escapes count when control returns or HP drops. Since v11 returns control directly, the additional HP-loss column checks the next 12 simulation ticks, including damage from other sources. An escape doesn't guarantee safety against a new attack. The hit and block counters use root contact flags. They don't count every delayed projectile or helper hit.

The local headless WASM runs used reconstructed decision tables, installed character scripts, simplified intros, AIR timings and collision data, and sprite indices in place of full textures and audio. They check missing pose references, ownership and combat transitions. They cannot establish final rendering quality or frame rate on a phone.

### Reproduce

Use the v11 trace tests with both engines and separate installed character directories. Follow [Regression checks](#regression-checks) to compile the test binaries. Run the live ability checks in their own process because they install common engine states.

```sh
runner="$(go env GOROOT)/lib/wasm/go_js_wasm_exec"
for build in "$V10" "$V11"; do
  for kind in pairs-only pressure; do
    python3 tools/tests/duels.py run "$build/engine" "$build/content/chars" "$runner" "$build/engine/match-tests.wasm" "$build/$kind" --"$kind"
  done
done
python3 tools/tests/duels.py outcomes "$V10/pairs-only" "$V11/pairs-only" comparison.csv
python3 tools/tests/duels.py outcomes "$V10/pressure" "$V11/pressure" pressure.csv --pressure
python3 tools/combat_profiles.py "$V10/pairs-only" "$V10/pressure" --out calibration.csv
```

The v10 checkout needs just the v11 versions of `bop_duel_test.go` and `bop_sample_test.go` to emit these measurements. Keep the calibration output separate until it has been reviewed.

## CPU duels in 10.0.0

### What to watch for

A fighter with room to breathe can build meter. An opponent who sees that charge can close the gap, choose a ranged attack or make a short pursuit. Up close, a fighter who gets blocked repeatedly can back off to draw out a swing or look for an available throw. The CPU samples completed frames, closing speed and approaching projectiles. Its reaction delay depends on difficulty and whether it recognizes a repeated opening. The native command scripts still determine which moves can start.

| Mechanic | Trigger in a grounded CPU duel | Cost and limits |
| --- | --- | --- |
| Pursuit | Close on a missed attack or charge at medium range | No meter. Up to 42 local units over six active ticks. At least 100 ticks between pursuits. |
| Push block | Two recent blocks against close pressure | 250 meter. The defender gives ground and pushes the attacker back. |
| Breakaway | Four recent grounded hit reactions to sustained pressure | 500 meter. Creates space without cancelling hit stun or granting invulnerability. |

The paid moves share a 210-tick cooldown. Throws, knockdowns, borrowed states, airborne fighters, paused gameplay, human input, partners and safe mode exclude these movement assists. The engine checks the stage and screen bounds after each step. The existing HUD shows the defensive calls and a short pursuit trail when effects are enabled.

The CPU records the first attacking state in a sequence, including attacks entered through a dash or a computed command. Recovery begins when the sequence ends. The controller also tracks recent specials and supers, so another CPU command cannot immediately restart the same technique through an unconfirmed cancel. Internal scripted transitions and hit confirms retain their timing.

### Evidence

The [paired results](combat-10.csv) cover 102 identical matchups per build, up to 3,600 ticks or a knockout. All 203 fighters appear, with Sakura (Damaylor) appearing on both sides in different matches. The [longer regression fights](combat-10-pressure.csv) use a second seed and a 14,400-tick limit. Seven ended in a knockout and five reached the test limit.

| Measure across 204 appearances | v9.0.1 | v10 |
| --- | ---: | ---: |
| Attack sequences | 3,429 | 3,617 |
| Consecutive sequences with the same opener | 275 | 229 |
| Distinct attack states summed across appearances | 3,384 | 3,405 |
| Appearances with a standard block impact | 105 | 140 |
| Standard block impacts | 681 | 877 |
| Special entries | 1,403 | 1,433 |
| Super entries | 390 | 367 |
| Counter entries | 80 | 85 |
| Charge entries | 1,029 | 1,017 |
| Form entries | 79 | 80 |
| Returns to an attack state within 30 ticks, including combos | 18 | 33 |
| Appearances with no opponent HP loss | 1 | 0 |

The repeat rate went from 8.0% to 6.3% of starts. The new mechanics recorded 374 pursuits, 85 push blocks and 76 breakaways. Rapid returns to the same attack state rose. These include Aizen (Akashi)'s alternating airborne attacks. They warrant a separate check because suppressing every repeated state would cut off legitimate combos.

The longer samples also show variation between fighters. Against Roshi, Genos went from 19 repeated openings in 139 starts to 4 in 166. In the Sanji and Jinbei rematch the pair went from 9 in 107 to 16 in 115. Both fights reached a knockout on both builds. The comparison includes the full duration of each fight.

A start is a transition into an owned attack sequence. A repeat means the same opening state started two successive sequences. Individual hits, guard hits and changes of state inside a continuous attack do not count as new starts. Distinct states and special, super, charge and form entries describe observed script states. A state can be part of a longer ability. HP loss is the sum of observed decreases, including chip or self-damage, before subtracting any healing. Blocks count entries into standard states 150, 152 and 154. Custom defenses may use other states.

### Issues found in play

* Whitebeard's CPU could interrupt a normal to start the Haki walk with 500 meter even though the move debits 1,000. Against Kaido with seed 74, v9.0.1 used the walk 18 times in 22 special and super entries. With the cost check and repeat guard, v10 used it 6 times in 24 entries. Distinct special and super states went from 3 to 10. The fights lasted 8,063 and 9,864 ticks respectively.
* Luffy's TankMan stance checked distance alone and could keep choosing the belly check. The last action now affects the next choice. Gaara's Shukaku stance uses custom standing and walking controls. Those states now observe the same recovery window as a regular dash opener.
* Rayleigh's dash action 1801 requested a missing image. It can reuse the preceding startup pose if the replacement exists. Grimmjow's action 5600 requested a sprite some defenders lack. The engine can now resolve that pose from the defender's get-up action. The original frame durations, offsets, rotation and collision boxes remain in place.

These are local headless Ikemen GO WebAssembly runs with installed scripts, AIR timings, hitboxes, helper logic and sprite indices. Both builds used the same reconstructed fighter decision tables and simplified round start. Rendering and audio were disabled. Separate Chromium tests exercise HUD calls and menus. These samples cannot establish device frame rates, visual continuity of every pose or coverage of every possible ability and matchup.

### Repeat these checks

Prepare separate builds for v9.0.1 and v10 and compile each test binary using [Regression checks](#regression-checks). From the repository root use the v10 runner for both versions. Set `OLD` and `BUILD` to the two prepared roots. The old binary can emit its usual traces without the new movement counters.

```sh
runner="$(go env GOROOT)/lib/wasm/go_js_wasm_exec"
python3 tools/tests/duels.py run "$OLD/engine" "$OLD/content/chars" "$runner" "$OLD/engine/match-tests.wasm" before --pairs-only
python3 tools/tests/duels.py run "$BUILD/engine" "$BUILD/content/chars" "$runner" "$BUILD/engine/match-tests.wasm" after --pairs-only
python3 tools/tests/duels.py exchanges before after comparison.csv
python3 tools/tests/duels.py run "$BUILD/engine" "$BUILD/content/chars" "$runner" "$BUILD/engine/match-tests.wasm" pressure --pressure
python3 tools/tests/duels.py rounds pressure pressure.csv --pressure
```

## Ability effects in 9.0.1

The review screened the installed scripts for 203 fighters and checked 407 existing CPU traces for long captures with no further HP loss. A capture can set up a throw, drain meter or wait for an input. For example, Usopp’s state 1505 removes meter and Shisui’s Genjutsu accepts follow-up strikes with C. These effects retain their original behavior.

The table shows the HP changes in controlled engine replays against Genos. Both players started with CPU input disabled, the attacker had full meter and the test entered each move directly. Each replay ran the character scripts, animation timing, collisions and recovery checks. The figures include Genos’s defense where applicable.

| Move | Before | After |
| --- | --- | --- |
| Ichigo TYBW, Bankai protection | Shield only | Shield and 100 HP restored |
| Ichigo TYBW, Shikai assist | 92 damage | 92 damage and 100 HP restored |
| Gojo, full Domain | 230 damage, delayed first pulse | 240 damage, first pulse on capture |
| Gojo, short Domain | 180 damage, delayed first pulse | 180 damage, first pulse on capture |
| Boruto Sage, kunai sequence | Released before impact | 405 damage |
| Jiren, state 3000 | Released before impact | 90 damage |
| Tsunade, state 3000 | Released before impact | 450 damage |
| Renji, Final Hikotsu Taiho | Knockout pose with HP remaining | Finishes an eligible target at 1,200 HP |

Orihime restores 2.5% of maximum HP once per successful summon, limited to missing health. Bankai pays out when the shield activates. Shikai pays out when Orihime appears. Domain pulses deal 30 nonlethal damage every 45 ticks while the target is captured and the field is active. Recapture preserves the cooldown. Renji’s final hit is capped at one third of maximum HP, matching the command’s health threshold.

The [17 replay cases](../tools/tests/engine/bop_ability_test.go) include forced interruptions, near-full healing, a low-HP Domain capture and return of control to surviving defenders. Seven additional CPU matchups ran for 3,600 ticks each. These checks cover specific effects and cannot establish that every move is reachable in every form or matchup. The local replays used the same reconstructed decision tables described in the v9 audit.

## Continuous CPU fights in 9.0.0

The [per-fighter comparison](combat-9.csv) covers 305 identical matchup and seed combinations per version. The [longer round results](combat-9-rounds.csv) cover another 102 pairings on v9. Every pack played on both sides in the comparison and at least one longer round. One pack plays twice in each odd-sized pairing pass.

### What changed in a fight

* The CPU measures range in its own coordinate system. At long range it can advance on a charge or prioritize an eligible projectile. It can back away from a sustained threat and give ground after a long juggle. The input adjustment changes standing movement only. Human commands, attack buttons and air movement keep their original input paths.
* Native CPU commands can choose destinations at runtime. The engine remembers the last four accepted starts, defers an immediate repeat for 36 active ticks and can try another legal command in the same pass. It also avoids repeating a direct miss at the same range. A CPU that has kept a defender in hit or down states for 70 ticks gives them a short opportunity to respond. An answering attack reopens play.
* A long throw used to lose its target after 720 active ticks, even during a scripted hit sequence. The new check matches the attacker, target, state ownership and active move against reviewed sequences for 20 packs. Normal captures keep their previous limit. Recovery for abandoned targets and extreme positions remains active. An independent 1,700-tick ceiling covers even a broken matched sequence. Both Itachi variants have a scripted release at 1,600.
* The compiler corrects combat controllers in nine packs and the health checks that hide Genos and Neji. Changes to damage, guard flags, position and miss recovery apply to human players as well. No extra attacks are granted and no form requirements are bypassed.

### Observed behavior

| Measure across the same 305 matchups | v8 | v9 |
| --- | ---: | ---: |
| Attack state entries | 21,452 | 19,484 |
| Returns to the same attack state within 30 ticks | 457 | 101 |
| Rapid returns per 100 attack entries | 2.13 | 0.52 |
| Distinct attack states summed across fighters | 5,486 | 5,470 |
| Special entries | 4,725 | 4,341 |
| Super entries | 1,235 | 1,170 |
| Counter entries | 176 | 232 |
| Charge entries | 2,846 | 3,105 |
| Form entries | 208 | 236 |
| Fighters entering a form state | 55 | 64 |
| Fighters entering a special or super | 203 | 203 |

The biggest improvement was fewer short repeat loops. Genos went from 206 rapid returns to 0, Shunsui from 69 to 7 and Whitebeard from 6 to 0. Shunsui had two branches that skipped the distance and probability checks for returning to slash 200. The comparison also shows fewer total attacks, specials and supers. Some fighters used fewer distinct states.

The longer pass covered 1,264,316 simulation ticks. Of 102 pairings, 51 ended with one fighter at zero HP, one with both at zero, and 50 reached the 14,400-tick limit. The longer pass and targeted replays exposed issues that short checks missed.

* **Minato (Armor Broken) against Rayleigh.** With a non-unit roster scale, two controllers assigned random velocities on both axes. The same matchup went from 349 samples of idle, walk or crouch control more than 25 units from the floor to zero. Neither attack motion nor sprite scale needed changing.
* **Luffy against Frieza.** The Gear 5 sequence released Frieza from state 73013 before the next impact. The replay reached 73016 and 73019. Itachi (Salah) against Chopper reached the intended release instead of letting Chopper fight during the second half. Master Roshi, Boruto, Sagat and other long captures use the same ownership checks. Tsunade's brief underground movement is allowed only during her paired attack.
* **Sengoku against Orochi.** Reinstating the original commented-out guard flags on 24 ordinary hit and projectile controllers gave Sengoku a chance to fight back. He entered 27 attack states instead of two and still lost. Orochi keeps his armour and throws.
* **Other move repairs.** Wano Zoro's multi-cut helpers and Abyss Rugal's 100-hit beam each inflicted excessive damage per contact. Their timing and hit counts stay intact. Fullbring Bankai Ichigo's 420-point finisher required an odd tick and tick 280 simultaneously. It now applies once. Gaara (Kimisei) can exit a sand wave if the required helper disappears. Goku DBS and Äs Nödt recover on a miss and keep their original successful branches.

### Fighter visibility and hit reactions

The first comparison counted attack states even when the fighter vanished mid-move. The follow-up checks the sprite requested on each simulation tick against 354,909 entries in the installed archives. [Visibility by fighter](visibility-9.csv) covers all 203 packs. The harness records hit-pause backups, explicit invisibility, blank AIR elements and missing sprites separately. A missing root drawing needs investigation because a helper can also draw the character.

Across 305 pairings and 2,191,564 fighter ticks, the final visibility pass found zero unresolved own sprites and no unexpected empty action 6. The 890 unresolved borrowed ticks all had a matching Jiraiya transformation helper. The CSV also records 37,011 authored blank ticks and 6,314 explicit hiding ticks. These include moves such as teleports and are outside the automatic failure rule. Each fighter counts once per tick, including hit pauses.

* Genos and Neji (BabyDesu) compared the game's normalized health with their original 1,000 HP. Both switched to an empty action when the comparison failed. Across three seeded fights each, Genos spent 4,869 of 10,800 ticks in the empty action and Neji spent 6,296. The same pairings after the correction recorded zero for both. Their timing checks and effects still use the original rules.
* A throw can play the attacker's animation with the defender's sprite archive. If a required hit sprite is absent, the engine now looks up a compatible hit drawing in the defender's own actions. Only the displayed image changes. This addresses gaps in sequences such as Hashirama against Nagato and Sagat against Crocodile. Existing sprites, offsets, collision boxes and the attacker's element clock remain intact.
* The installer corrects 19 absent frame references across ten packs when the replacement exists and the original is missing. These use compatible existing drawings. Akuma's kick also lost the first tick after 73 zero-duration elements. Priming its first image eliminated five single-tick gaps across three fights.
* Jiraiya's frog technique uses a separate drawing helper. The trace checks the matching helper on each tick that lacks a target sprite. The move previously hit the engine's 720-tick recovery limit. The verified target now reaches the scripted release at helper tick 900. Lost targets and the absolute capture ceiling still have recovery checks.
* [Master Roshi before and after](roshi-poses.png) shows 12 poses sampled from the browser loader. The enhanced renderer places the face from his existing stance sheet over 74 distinct poses used by 138 sprite IDs. The registration is specific to these two motion pages. It runs during preload. The mobile tests check each pose in both the worker and canvas paths. A missing reference image leaves the original page usable.

The artwork scan checked 54,001 distinct rectangles on 1,091 motion pages. Each had at least 0.5% of its pixels above the renderer's alpha threshold. This detects empty or nearly invisible regions. Assessing the likeness of a face still requires visual review.

The version comparison and longer-round figures above use the original round fixture, including focused replays. That fixture left the winner field at player one during active play, so scripts testing Win or Lose could take a post-round branch early. The visibility pass initializes the field to “no winner” as the game does. In particular this lets Jiraiya's transformation run. Use the same fixture for both sides of a new comparison. Results can differ from the historical tables.

### What the traces establish

The headless test loads both fighters' installed commands, scripts, AIR timings and collision boxes. It advances the engine's character and projectile updates, collision checks, hit pause, helpers, meter, recovery and camera bounds. It uses the illustrated stage geometry at 1280 × 720, AI level 8, and a new WASM instance per matchup. It stops at the first zero HP or the tick budget. Supers can freeze the round timer, so a budget expiry need not be a game timeout.

For this audit the local engine used reconstructed decision tables from installed routes and available profiles. The baseline script and AIR files were verified against the deployed v8 checksums. The comparison uses the same reconstruction on both sides. Focused reruns replace affected traces after fixes. A clean production build can produce different choices. Textureless sprites, silent audio, simplified intro and timer handling mean these traces cannot establish rendering quality, audio sync, mobile performance or tournament behavior.

The comparison counts a new owned state on entry or on return from an opponent's state. Attack entries include attack move types and classified specials and supers. Rapid returns can include intended combos. Repeated hit ticks in one unchanged state count once. Categories come from the engine's move profiles. An entry alone does not establish a successful hit, completed transformation or coverage of every ability. The longer table reports the longest consecutive sequence controlled by an opponent, including pauses.

Five fighters saw no opponent health loss in a short sample, up from four on v8. Sasuke FMS was also shut out by Zangetsu Kuro v2 in the longer run. All six matchups had opponent health loss on a different seed with a 7,200-tick budget. Gaara G6 against Sai G6, Orochi against Sengoku and Hashirama against Goku DBS still deserve balance testing. Health loss can include self-damage. Legacy controller warnings remain in the installed packs.

### Repeat the audit

Compile the test binary as described under [Regression checks](#regression-checks). Run from the repository root with the prepared engine's common data under its data directory. Use a fresh output directory per pass. The runner indexes sprite IDs and dimensions, creates temporary definitions without media references and leaves installed scripts unchanged. The visibility check flags blank action 6 outside its own state and unresolved draws lacking a recognized replacement. Intentional blank elements and explicit invisibility remain available for review in the CSV.

```sh
runner="$(go env GOROOT)/lib/wasm/go_js_wasm_exec"
python3 tools/tests/duels.py abilities "$BUILD/engine" "$BUILD/content/chars" "$runner" "$BUILD/engine/match-tests.wasm"
python3 tools/tests/duels.py run "$BUILD/engine" "$BUILD/content/chars" "$runner" "$BUILD/engine/match-tests.wasm" v9-traces
python3 tools/tests/duels.py run "$BUILD/engine" "$BUILD/content/chars" "$runner" "$BUILD/engine/match-tests.wasm" v9-long --extended
python3 tools/tests/duels.py rounds v9-long rounds.csv
python3 tools/tests/duels.py visibility v9-traces visibility.csv --check
python3 tools/tests/duels.py compare v8-traces v9-traces comparison.csv
```

For the baseline, copy only `bop_duel_test.go` into the prepared v8 engine, compile against its original code and repeat the first command with that build and `v8-traces`. The comparison uses shuffle seed 89, the split roster with seed 0, and a one-position rotation with seed 74. Each comparison duel runs up to 3,600 ticks. The extended pass uses shuffle seed 220 and simulation seed 319. The local audit reused the compiled WASM module across fresh instances for speed.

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
