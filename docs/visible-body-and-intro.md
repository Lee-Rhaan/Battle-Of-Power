# Visible body and attack alignment follow-up

Production build #278 was deployed successfully, but the sizing measure used SFF canvas dimensions, not visible body. Beerus's original prepared SFF1 was examined directly: idle sprite 102×87, visible nonzero indexed pixels 65 high, idle hurtbox about 64 high. Build #277 reported canvas 87, applied 0.77011 scale; actual visible body became about 50 px. His source also has an explicit shared geometry multiplier: state 999999 sets helper fvar(16) to 1; native attacks multiply origin coordinates and effect sizes by this. Update the multiplier once and preserve these expressions rather than double-scaling.

Preserve Bison's #278 on-screen size by deriving the new reference from his decoded visible body and previous 67px canvas target. Recalculate all available idle sprite heights with transparent pixels removed and conservative idle hurtbox fallback. Rescale root-relative literal and reviewed dynamic offsets and explicit head/mid/draw anchors; preserve world/enemy-relative and already scale-aware expressions. Include direct root bindings, exclude helper-only attack chains. AIR hitboxes already scale in Ikemen; avoid double scaling. Unknown geometry is reported. SFF2 unsupported compression uses collision evidence or canvas fallback. Sagat and Akuma release bytes were not locally available: their build-time audit and real browser tests remain necessary.

Akuma's reported button-skippable intro stall is consistent with native intro wait. Reuse Ikemen's existing button-skip reset path after 240 intro simulation ticks, only when Akuma participates. Add short no-input Akuma vs Sagat browser qualification, ending the match normally via Exit after active-round heartbeat. No new full-length routine matches. No source uploads or balance/palette changes. CI and visual verification still required.

## Combat regression checks

Run the following commands from the repository root with Python 3.12, Pillow and Node.js 20 or later.

```sh
python3 tools/tests/combat.py
node --test tools/tests/offline.mjs
```

The workflow also runs the native and WASM fixture tests on a generated engine. For local reproduction, use the Fiiight commit printed by `python3 tools/build-promotion-v4.py engine_revision`. Run the following steps on a disposable upstream checkout with submodules. Materialization writes the verified release packs into `mugen-packs`. Preparation rewrites the upstream copy in place.

```sh
python3 tools/release-character-sources.py materialize
python3 tools/prepare-native.py _fiiight mugen-packs
python3 tools/optimize-native.py prepare _fiiight
python3 tools/optimize-native.py selftest _fiiight
```

The manual combat audit captures the installed scripts and their hashes, then optionally captures the optimized scripts, generated Go director and measurement reports. The installed snapshot already includes importer repairs. Keep a copy of both stages when investigating a change.

- In `bop-reference-scale.json`, compare the measured roster with `roster-status.json`. Check the measurement sources and disagreements, especially for costumes with a large silhouette. Bison's idle pixels and canvas both measure 101.5 units in the locked archive. His individual 60-unit torso box previously reduced the target to 39.61. The full-body target is 67 at reference width 320. The compiler rereads the written CNS before enforcing the 2% tolerance. Camera zoom, dynamic transformations and final screen pixels still need gameplay review.
- In `bop-universal-report.json`, inspect the six Street Fighter profiles for the charge and ranked attacks. Native gates still control whether a route can actually execute. Inspect the four Ben Ultimate Alien projectile edits and both Beerus state 1030 scale windows. For visual review, check both facings at spawn, first contact and recovery.
- Full-match qualification requires a native end, owned attack ticks and actual opposing hit or guard damage from each side. Self-costs and healing cannot qualify a side. A shutout can fail qualification even if the match is legitimate. Review the trace before diagnosing an engine defect.
- The observer counts active simulation ticks. It reports 720 ticks of foreign ownership, a stationary held element without control, or a stationary two-state cycle with at least 12 transitions. It skips pauses and hit stops. It also reports the engine's nested state-change limit, missing projectile animation fallback and emergency recovery. These events fail qualification without forcing a state change in live play.
- Inspect `BOPCI MATCH PROGRESS` for the last state, state time, animation, element, ownership and health. A wall-clock timeout by itself does not establish an animation loop. Use the weekly or explicit full qualification suite for roster-wide comparisons. Keep the routine browser gate and its representative Ben match for ordinary pull requests.
