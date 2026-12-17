# Selection portraits

Every playable fighter needs a unique AI-illustrated portrait named after its stable
manifest ID, for example `ace.webp`. Add it alongside the fighter in the same PR.
The release step checks coverage, format, dimensions and size.

Use the fighter's own artwork as a reference. Match the roster's inked anime style,
cel shading, dark blue background and colored rim light. Frame the head and shoulders
with a clear expression, keeping the eyes and chin inside the square. Leave out text
and borders. Check the face and costume against the correct variant at phone size.

Export one static 208 × 208 WebP up to 24 KiB per fighter. Check the display name
in the picker and bracket. Keep any name correction separate from the stable ID.

## Fight banners

The picker and Cup use the same square AI portraits. The selected fighters
get a separate illustration when their stable IDs appear in `duelSheets` in
`bop-assets.js`. Each `glacier/duel-N.webp` contains four 2:1 illustrations
in reading order. Each fighter faces right so the second panel can be mirrored.
Keep the eyes near the middle of the frame for portrait and landscape crops.

The picker shows the AI portrait over painted scenery while loading, for other
fighters and if the wide image is unavailable. The two columns and three rows
of `glacier/scenes.webp` provide the six backgrounds. Keep each sheet below
512 KiB so it fits in an offline transfer bundle.

The cover and wide illustrations were adapted from the game's menu and roster
art. Barlow Condensed Black Italic is bundled under the SIL Open Font License
in `glacier/OFL.txt`.

Run `python tools/tests/build.py` to check installation and bundle contents.
With Playwright and Chromium installed, run `python tools/tests/mobile.py`
to check menu layouts and touch navigation. Set `CHROMIUM` to use a local
browser executable.
