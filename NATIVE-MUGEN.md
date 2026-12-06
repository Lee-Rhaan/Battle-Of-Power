# Native M.U.G.E.N setup — V0.5

## What changed

The home screen retains the classic Battle of Power prototype and adds a separate native battle entry. The native mode uses the open-source Ikemen GO WebAssembly browser port (fiiight), which executes character command/state scripts instead of converting them into the prototype's five generic moves. It uses the port's own fighting screens and touch controls. It is not a 3D console renderer. The classic mode has named S1/S2/S3 buttons, a form move preview and queued transformations; forms last until changed or the round ends. Its existing sprites are unchanged.

## Publish from GitHub on mobile

1. Extract the V0.5 ZIP. Upload the root files, replacing same-name files. Preserve any existing `assets/` folder.
2. **Preserve directories.** In GitHub's web UI, use **Add file → Create new file** with the path `.github/workflows/battle-of-power.yml` and paste the contents of that file if your phone cannot upload the hidden directory. Likewise create `tools/prepare-native.py` with its supplied contents if folder upload is unavailable. These two paths are required for the build.
3. In repository **Settings → Pages → Build and deployment**, select **GitHub Actions** as Source. Ensure Actions is enabled. If another Pages workflow exists, disable that competing workflow.
4. Open **Actions → Battle of Power - Build native MUGEN and deploy → Run workflow** (main). The workflow fetches the upstream browser port from its main branch, builds WebAssembly with Go, assembles a static website and deploys it. If an upstream change breaks the build, inspect the Actions log. The workflow has not been run in the development environment.
5. Open your published game. With no packs installed, the M.U.G.E.N button opens the upstream demo roster. The classic Luffy/Zoro prototype is still available. If the build has not been deployed, the button opens a setup page instead.

## Add actual Luffy and Zoro

The two complete archives are required. They are not included. Suggested creator listings:

- Luffy TS by Shadow Mercer: https://www.mugendb.com/2021/03/luffy-ts-shadow-mercer.html — advertised transformations through Gear 4, not necessarily Gear 5.
- Zoro candidates: https://www.mugendb.com/p/one-piece.html — choose a pack with the attacks and forms you want (e.g. WN-Zoro by Wolf_Stak). Confirm its own readme and licence.

Download from the creator links and verify you have permission to redistribute the packs. Do not upload unknown executables. If an archive is RAR, extract it and ZIP the character folder. Use `mugen-packs/luffy.zip` and `mugen-packs/zoro.zip`, or extracted directories named `mugen-packs/luffy/` and `mugen-packs/zoro/`. Each needs a DEF and referenced SFF, AIR, CMD, CNS/ST files, sounds and palettes where applicable. Preserve names and relative directory layout inside each archive. A GitHub browser upload has a 25 MiB per-file limit; use a smaller permitted pack or split the extracted files into appropriate paths, or use Git tooling for files above the web limit. GitHub's general file-size limits also apply. If the repository is public, any committed archive is public.

When both packs are present, the workflow installs each original character directory, checks its direct file references, and writes the native select.def with Luffy, Zoro and random select. It retains the bundled stage options. The native mode runs whatever is actually coded in the selected packs: transformation commands, AI, special moves, super pauses, helpers, effects and sounds. No claim is made that all forms or effects work in the browser port before testing. Read the pack's move list for input combinations. No One Piece native stages are installed by this update.

For private testing without publishing character data, the upstream browser demo at https://mathmati.github.io/fiiight/ supports loading a M.U.G.E.N content ZIP locally. The overlay needs the game-style directory layout and roster config; a bare character ZIP alone may not select correctly. The upstream demo's current CDN roster can differ from its bundled demo.

## Attribution

- Ikemen GO: https://github.com/ikemen-engine/Ikemen-GO
- Browser port: https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight
- Upstream build/port notices and bundled content manifest are copied into the deployed native directory.
- One Piece is owned by its respective rights holders. Third-party assets retain their original terms.
