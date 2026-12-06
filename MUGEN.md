# M.U.G.E.N character packs

Battle of Power 0.4 has an original, limited browser adapter for AIR animation definitions and SFF archives. It does not run the native M.U.G.E.N executable or its state-controller scripting language.

## Import on a phone

1. Obtain an authorized character pack and extract it. Do not run downloaded executables.
2. Find its `.air` and `.sff` files (often named after the character). The `.def` file normally identifies the correct files under `[Files]`.
3. Open Battle of Power → Settings → Import. Expand the relevant character's M.U.G.E.N character pack section.
4. Select the `.air` and `.sff` files together, with an optional mapping JSON. The import status reports decoded sprites and unsupported formats.
5. Start Training Ground. Turn on hitboxes from the pause menu. Check idle, run, light, heavy, techniques, super and ultra. Imported animations use AIR timings and collision boxes when available.

The file picker imports for the current browser session only. For a permanent, authorized installation, upload files with these exact names:

```
assets/luffy/mugen/fighter.air
assets/luffy/mugen/fighter.sff
assets/luffy/mugen/map.json
assets/zoro/mugen/fighter.air
assets/zoro/mugen/fighter.sff
assets/zoro/mugen/map.json
```

`map.json` is optional. The default adapter uses common action numbers (0 idle, 100 run, 200 light, 210 heavy, etc.). Those are not guaranteed to be the correct numbers for a custom anime pack. To use the character's actual techniques, locate the move's `[Statedef ...]` in the CNS/ST file, inspect its `anim` value and any `ChangeAnim` or `Explod` actions, then look up the matching `[Begin Action ...]` in the AIR file. The sample `mugen-map.example.json` illustrates the mapping syntax; its numbers are examples only, not verified Luffy or Zoro animation IDs. Rename to `map.json` after editing it.

## Compatibility

- AIR: action numbers, durations in 60 Hz ticks, Loopstart, sprite offsets, flips, default and per-frame Clsn1/Clsn2 collision boxes, basic additive blending. Imported attack timing uses first/last attack box for simple actions. Interpolation, custom alpha expressions and all CNS-driven transitions are not implemented.
- SFF v1: indexed 8-bit PCX sprites, basic shared palettes and linked sprites.
- SFF v2: indexed raw and RLE8 data, embedded PNG formats 10–12, linked sprites and basic embedded palettes. PNG palette remapping, RLE5, LZ5 and ACT overrides are not implemented. Some character packs will fail or partially render. Maximum 100 MB archive; decoded pixel budget 40 million.
- Mapping: choose AIR actions for movement, attacks, forms and optional impact effects. The Battle of Power move catalogue still supplies damage, power and other game rules; the imported archive does not supply native CNS logic.
- Not supported: execution of CNS/ST/CMD, custom helpers, native projectiles, custom opponent states, native SuperPause/Explod logic, native AI, SND audio, entire M.U.G.E.N screenpacks. Those need an actual compatible engine or manual porting. The adapter does not run any downloaded scripts.
- Existing sprite rendering is retained as a fallback. If a mapped action cannot be decoded, the game may use the old animation instead. This is not a complete port of any M.U.G.E.N character.

## Technical references

- AIR specification: https://network.mugenguild.com/justnopoint/1.1docs/air.html
- CNS format and HitDef: https://mugen-net.work/wiki/index.php/M.U.G.E.N_Documentation%3ACNS_Format
- Example original M.U.G.E.N Kung Fu Man AIR and CNS files: https://github.com/fanyer/mugen/tree/master/chars/kfm
- SFF format reference: https://github.com/fakoli/FightersParadise/blob/main/docs/format-specs/sff-v2.md
- Directory of existing One Piece character packs (third-party, check authorization and compatibility): https://www.mugendb.com/p/one-piece.html

No M.U.G.E.N Luffy or Zoro archives are included. They were not downloaded or tested during development of this release.

Example mapping syntax: `"moves": {"Gum-Gum Pistol": {"action": 1000, "effect": 1001}}` would use AIR actions 1000 and 1001 if those were the correct actions for that particular pack. Use the actual IDs in your own file. Form idle mappings use `"forms": {"Gear 5": 3000}` with the same caveat. Optional `"scale": 1.5` sets world units per source pixel.
