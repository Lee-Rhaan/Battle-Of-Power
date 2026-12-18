# Battle of Power

An anime crossover fighting game built on the Ikemen GO WebAssembly browser port, with M.U.G.E.N-compatible character scripts and animations.

## Playing v7

- Open **Arena** before a fight to choose a location. Competitions also let you pick an arena for the grand final. Saved Cups keep their original arena choices, with Crown Coliseum replacing Takezo’s BG.
- Browse 27 illustrated arenas and the training room. Tap a locked arena to see its download size and save it. Automatic chooses from saved stages and offers a first download when needed.
- On touch devices in portrait orientation, each illustrated arena uses one tall painting. Special attacks and tall transformations can extend above and below the fighting platform. The [portraits](docs/portrait-arenas.webp) shrink temporarily and the health bars move higher to give large forms more room. Rotate to landscape for the wide view. Combos, heavy hits and close finishes build camera and lighting effects without changing combat timing.
- In **Settings → Cinematic director**, choose the lighting, detail, adaptive music and instant replay options. Balanced and Cinematic can show short knockout replays. Performance mode, reduced motion and low frame rates disable capture.
- While spectating, use **Match menu → Hide controls** for a clean view. The match menu stays visible so you can restore the controls at any time.
- After the Cup, save the winner’s poster, review the bracket or play the last three captured finishes. Clips stay in memory in the current tab and disappear on reload or when a new competition starts.

## Building the game

The GitHub Pages workflow builds the native engine and installs character packs from `mugen-packs/` using `tools/prepare-native.py`. The site opens directly into the native game.

Engine: [Ikemen GO](https://github.com/ikemen-engine/Ikemen-GO). Browser port: [Fiiight](https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight). Character assets retain their original credits and distribution terms.
