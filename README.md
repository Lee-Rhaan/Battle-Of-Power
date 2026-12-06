# Battle of Power

Browser-based crossover fighting-game prototype with a fixed-step combat engine, tactical CPU, training mode, transformations, and super/ultra cut-ins.

## Run
Extract the release ZIP and upload its **contents** to the root of a GitHub Pages repository. No build step or API key. Use landscape on phones. The sprite mode attempts to load animation images online; if unavailable, diagnostic markers make the mechanics testable. See `assets-guide.md` for local artwork and optional animated GLB models. The release does not include copyrighted models, sprite sheets, stage images or music.

## Controls
Touch controls are visible in battle. On keyboard: WASD/arrows move, J light, K heavy, U guard, O dash, L technique, T cycle technique, I super, P ultra, C charge, F form, Esc pause. Guard + light throws; down + guard blocks low attacks. A confirmed light can cancel to heavy, then technique, then super. Training pause menu offers CPU, guard, hitboxes and infinite power.

## Structure
`index.html` / `style.css`: interface; `catalog.js`: fighters, forms and moves; `engine.js`: simulation and AI; `renderer.js`: sprite animation and camera; `models.mjs`: optional Three.js GLB animation renderer; `app.js`: input and navigation.

Unofficial fan prototype. One Piece characters belong to their respective rights holders. The engine does not grant rights to third-party art. Obtain permission before distributing those assets.
