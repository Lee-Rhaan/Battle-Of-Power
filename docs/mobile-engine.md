# Mobile performance in 6.0.0

## Display settings

**Settings → Display & storage → Automatic** chooses a 16:9 render target when the browser starts. The canvas and the native offscreen buffers use the same size. Saved manual choices take priority.

| Display | Automatic selection | Presentation at a 60 Hz simulation rate |
| --- | --- | --- |
| 864 × 486 | At most 4 GiB of reported memory or four logical CPUs | Aim for 30 FPS |
| 960 × 540 | Intermediate or unknown capabilities | Aim for 60 FPS and respond to missed deadlines |
| 1280 × 720 | At least 8 GiB, eight logical CPUs and a screen with a long edge of at least 1280 CSS pixels | Same adaptive timing |

On the adaptive path, 18 missed deadlines in 120 ticks switch presentation to half rate. Four stable windows with at most two missed deadlines each restore full rate. A sustained history of slow matches can lower resolution by one tier on a later startup. The game never restarts just to adjust resolution. Manual presets leave frame scheduling to the native engine. Network games, rollback and screenshots bypass the additional pacing.

## Reading the reports

The flight export records the display tier and last completed match counters under `diagnostics.display`. The counters distinguish deliberate omissions from native late frames. They also include offscreen sprites culled, page hits, standalone uploads and atlas uploads. Browser animation callbacks can run at a different rate from the engine. WebAssembly allocation is the reserved linear memory size and can stay high after objects are released.

The generated `native/bop-network-report.json` lists the largest primary transfers under `mobile`. Each row separates animation definitions, bundled scripts, sprites and audio. The estimate excludes shared content and additional forms loaded through other definitions. The largest read is the largest ordinary uncompressed primary asset or block. A legacy whole-file cache can take a different path.

## Validation

- The browser install test uses 77 synthetic portraits. It checks a cold installation, a one-portrait update, and cached retrieval after going offline.
- The catalogue test uses 500 synthetic fighters. It checks grouping, animation lookup and transfer estimates. It does not measure gameplay with a 500-fighter installation.
- The engine fixture checks atlas turnover, page restoration, collision parity, tile order, visibility and pacing. Character fights remain outside CI.
- On a phone, compare the same matchup and stage on a fresh install, a warm restart and a cup transition. Check first use of effects and camera edges, then compare engine FPS, missed deadlines, peak memory and texture lifetime. Repeat on battery saver and with data saver enabled.

The game loads the selected fighters' required scripts, sprites and sounds before combat. It keeps individual moves available locally to avoid network stalls during attacks. The atlas uses lossless single-channel palette indices. The game does not require a hardware-specific texture compression extension.

## Portrait rendering in v7

On illustrated stages, touch devices in portrait mode can use a taller WebGL render target. The original 16:9 playfield stays centred. Scripts, hitboxes and stage bounds use the same coordinates in either orientation. Widescreen replays capture the centre of the rendered frame.

[These test captures](portrait-effects.webp) show a local Ashen District match with a fighter scaled to four times normal size and a blue screen flash. Both changes were confined to the test fixture. Check that the compact display leaves the head visible, the feet stay on the platform and the flash reaches behind the controls.

The engine keeps explicit sprite clipping windows. Artwork cropped in the source file cannot extend beyond its own edges. The training grid, MSAA and external post-processing shaders retain the standard viewport.
