# Publishing Battle of Power

Players enter through [Arcadia](https://arcadia-4o4.pages.dev/). Keep developing and reviewing changes in this repository. Pushes to main and the existing scheduled build use the same native build, qualification, promotion, asset verification and GitHub Pages deployment. No manual copying is necessary.

## Distribution

The publisher runs `tools/arcadia/publish.py` after verifying the loader and remote assets. A non-executable ZIP contains the exact qualified shell, engine, manifest and small assets. The receipt records its SHA-256, qualified and production commits, workflow run, size and build ID. The external fighter service continues to serve the large files. Keep the live manifest, build metadata and release archive online. Turning off GitHub Pages would interrupt future imports.

Once the production receipt has been checked, GitHub supplies a short-lived workflow identity for Arcadia. Arcadia checks the signature, audience, repository, workflow, branch and release before starting its Pages build. Its encrypted deploy hook is managed in the Arcadia project. The final job compares the published Arcadia build ID with the qualified release. No extra API token is required in this repository.

For a failed publication, check the failing job and the Arcadia Pages build before releasing again. Retry the failed delivery once the cause is fixed. Keep the last working Arcadia deployment available and avoid advancing the remote asset retention window while an update is incomplete. A successful rollback needs a matching generation of the external assets.

## Local progress

The [backup page](https://lee-rhaan.github.io/Battle-Of-Power/saves.html) works in the original browser profile. Close other game tabs, download the JSON backup and choose it on [Arcadia's import page](https://arcadia-4o4.pages.dev/import-battle). Keep the file if an existing Cup takes priority. Original storage is retained. The new site downloads selected fighters again. No cloud save service is used.

The retirement marker in `tools/arcadia` replaces the old playable entries with a save transfer or return to Arcadia after packaging. The replacement service worker clears only its old launcher cache. Open tabs and devices that stay offline can retain an earlier build until they reconnect. To restore the original entry, revert the marker in a reviewed change and republish through the normal workflow. Retain the archive and backup routes.

From the repository root, run `python3 tools/tests/roster_safety.py` and `python3 tools/tests/legacy_entry.py` for the targeted regressions. The browser test uses Playwright and Chromium. It accepts `BOP_CHROMIUM` for a local executable. The Arcadia repository also contains the cross-origin browser test and live training check.
