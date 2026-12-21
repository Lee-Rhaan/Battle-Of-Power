# Battle of Power

An anime crossover fighting game built on the Ikemen GO WebAssembly browser port, with M.U.G.E.N-compatible character scripts and animations.

## Playing v11

Version 11.0.0 changes how CPU fighters spend meter, escape combos and follow up after a hit. Watch for a defender breaking out of a grounded flurry or a fighter waiting for the last swing before closing in. The [v11 match audit](docs/match-audit.md#cpu-duels-in-1100) includes the rules and per-fighter comparisons.

Version 10.0.0 gives CPU fighters new ways to defend and take the initiative. Watch for a short dash after a miss, a **Push block** that costs 250 meter and a **Breakaway** that costs 500. These three movement mechanics apply to grounded one-on-one spectator fights. Fighters also react to range, charge attempts and repeated openings. See the [combat audit and matchup results](docs/match-audit.md#cpu-duels-in-1000).

Version 9.0.1 gives both of Ichigo TYBW’s Orihime assists a small heal and makes Gojo’s Domain deal damage on capture. It also fixes missed hits in four cinematic attacks. See the [ability checks](docs/match-audit.md#ability-effects-in-901) for damage, healing and interruption results.

Version 9.0.0 changes how CPU fighters manage distance, respond to pressure and recover after missed attacks. It also fixes interrupted throws, movement bugs and disappearing fighters. [Compare Master Roshi’s poses](docs/roshi-poses.png) and [check fighter visibility](docs/visibility-9.csv). See the [combat audit](docs/match-audit.md#continuous-cpu-fights-in-900), [compare all 203 fighters](docs/combat-9.csv) or [review the longer rounds](docs/combat-9-rounds.csv).

- Open **Arena** before a fight to choose a location. Competitions also let you pick an arena for the grand final. Saved Cups keep their original arena choices, with Crown Coliseum replacing Takezo’s BG.
- Browse 99 illustrated arenas and the training room. Filter the gallery by universe. Tap a locked arena to see its download size and save it. Automatic chooses from saved stages and offers a first download when needed.
- On touch devices in portrait orientation, each illustrated arena uses one tall painting. Special attacks and tall transformations can extend above and below the fighting platform. The [portraits](docs/portrait-arenas.webp) shrink temporarily and the health bars move higher to give large forms more room. Rotate to landscape for the wide view. Combos, heavy hits and close finishes build camera and lighting effects without changing combat timing.
- In **Settings → Cinematic director**, choose the lighting, detail, adaptive music and instant replay options. Balanced and Cinematic can show short knockout replays. Performance mode, reduced motion and low frame rates disable capture.
- While spectating, use **Match menu → Hide controls** for a clean view. The match menu stays visible so you can restore the controls at any time.
- After the Cup, save the winner’s poster, review the bracket or play the last three captured finishes. Clips stay in memory in the current tab and disappear on reload or when a new competition starts.

## Fighter visuals

Character selection previews all 203 fighters with illustrated stances. **Enhanced sprites** is the default, including in Performance mode. The game prepares the selected fighters’ combat artwork before the intro and keeps the same set across rounds. To use the original art, choose **Settings → Cinematic director → Classic sprites**.

Version 7.8.0 adds [combat artwork for the last 30 packs](docs/fighter-art.md#combat-artwork-in-780), bringing the total to 203. [Compare the original and illustrated poses](docs/remaining-motion.webp) or [review the coverage and exceptions](docs/remaining-motion.csv).

Version 7.7.0 adds [illustrated combat poses for all 30 Dragon Ball entries](docs/fighter-art.md#dragon-ball-combat-artwork-in-770). [Compare the roster](docs/dragon-ball-motion.webp), [see forms and attacks](docs/dragon-ball-forms.webp) or [review the move repairs and remaining source gaps](docs/match-audit.md#dragon-ball-combat-checks-in-770).

Version 7.3.0 reduces the [standing height](docs/fighter-art.md#standing-height-and-lighting) of all 203 fighters from 88 to 76 game units at the same zoom. Weapons can extend above the head. Attacks and transformations keep their different shapes and sizes. Updated lighting brings out fabric folds, hair and ink lines.

[Compare the updated combat artwork for all 43 One Piece fighters beyond Egghead Luffy](docs/fighter-art.md#compare-combat-poses). The 7.3.0 release includes 314 new drawings and 9,903 refined illustrations across those sets. The renderer smooths thin outlines when the camera pulls back, and afterimages retain the fighter’s artwork. One Piece fighters now accept short directional rolls when a touchscreen skips the diagonal. Whitebeard and his Prime version vary their CPU attacks and move back into reach when they run out of energy.

The game fetches the selected fighters’ artwork on demand, with [sizes listed per fighter](docs/remaining-motion.csv) for the latest 30 packs. Egghead Luffy’s illustrated set remains about 23 MiB. See [Luffy’s special inputs](docs/fighter-art.md#checking-luffys-controls).

## Living arenas

In all 99 illustrated arenas, the lead fighters start 864 stage units apart, up from 680. The camera can show up to 1,600 units across when fighters back away, giving them room to charge or launch ranged attacks. It returns to the usual close-up as they move back in.

The expansion adds ten locations each for Dragon Ball, Naruto, One Piece, Bleach, Demon Slayer and Jujutsu Kaisen, plus twelve guest locations. Each new arena includes an original AI-generated portrait painting and a separate landscape panorama. The first 27 arena IDs are unchanged.

On Balanced and Cinematic, watch the sky during a clash. Flocks scatter, lanterns sway and passing craft change course. Heavy hits startle nearby creatures. Slams send a brief shockwave across the arena and leave the floor clear. These are visual effects and do not change collision or damage. Performance and reduced motion turn them off.

The portrait camera holds each painting steady as fighters close in. On Balanced and Cinematic, look beneath the platform for shoals, diving birds, rising lanterns and passing traffic. The median standing height target is 76 units on a 320-unit stage. The browser smooths indexed sprites after looking up their palette colors. Cinematic mode also trails fast aerial movement.

CPU opponents recognize repeated attack openings. Vary your approach to keep them from anticipating another rush or ranged attack.

## Building the game

The GitHub Pages workflow builds the native engine and installs character packs from `mugen-packs/` using `tools/prepare-native.py`. The site opens directly into the native game.

Engine: [Ikemen GO](https://github.com/ikemen-engine/Ikemen-GO). Browser port: [Fiiight](https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight). Character assets retain their original credits and distribution terms.
