# Battle of Power

An anime crossover fighting game built on the Ikemen GO WebAssembly browser port, with M.U.G.E.N-compatible character scripts and animations.

## Playing v7

- Open **Arena** before a fight to choose a location. Competitions also let you pick an arena for the grand final. Saved Cups keep their original arena choices, with Crown Coliseum replacing Takezo’s BG.
- In **Settings → Cinematic director**, choose the lighting, detail, adaptive music and instant replay options. Balanced and Cinematic can show short knockout replays. Performance mode, reduced motion and low frame rates disable capture.
- While spectating, use **Match menu → Hide controls** for a clean view. Tap the screen to bring back the menu.
- After the Cup, save the winner’s poster, review the bracket or play the last three captured finishes. Clips stay in memory in the current tab and disappear on reload or when a new competition starts.

## Building the game

The GitHub Pages workflow builds the native engine and installs character packs from `mugen-packs/` using `tools/prepare-native.py`. The site opens directly into the native game.

Engine: [Ikemen GO](https://github.com/ikemen-engine/Ikemen-GO). Browser port: [Fiiight](https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight). Character assets retain their original credits and distribution terms.
