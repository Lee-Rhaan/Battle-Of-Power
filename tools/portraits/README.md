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

The picker and Cup use the same square AI portraits. During site assembly,
`install.py` saves the pack artwork extracted by the native build under
`bop-ui/banners/<id>.webp` before installing those squares. When pack art is
missing, the banner uses the curated portrait. Both paths work offline.

The light home screen uses `glacier/cover.webp`, adapted from the menu artwork.
The two columns and three rows of `glacier/scenes.webp` hold the six painted
backgrounds used by `renderMatchSlot`. Keep each sheet below 512 KiB so that
it fits in an offline transfer bundle.

Run `python tools/tests/build.py` to check installation and bundle contents.
With Playwright and Chromium installed, run `python tools/tests/mobile.py`
to check menu layouts and touch navigation. Set `CHROMIUM` to use a local
browser executable.
