# GitHub Releases character sources

No payment details, new account, external API token or R2 subscription are required. Existing Git-based characters and Cloudflare production deployment stay unchanged.

## First upload

1. Open https://github.com/Lee-Rhaan/Battle-Of-Power/releases/new.
2. Choose a tag, type `bop-dragon-ball-v1` and create that tag from main. Set the release title to "Dragon Ball character source packs".
3. Attach the four original prepared BOP-Dragon-Ball ZIP bundles using their exact filenames. Do not extract or rename them. Wait until all four uploads complete.
4. Mark it as a pre-release (source assets, not a game release) and publish it, not a draft. Do not mark it as the latest game release. Public downloads must be available without authentication.
5. After upload, the maintainer checks the published asset names and sizes against `tools/release-dragon-ball-pending.json`, then activates the locked entries in `tools/release-character-sources.json` through a separate PR. The initial active lock is empty so the infrastructure can be merged before upload.

## Future expansions

Attach uniquely named prepared ZIP bundles (maximum 300,000,000 bytes per bundle in this importer) to a new tagged public release. Each ZIP has one universal manifest and its checksummed 20 MiB parts. Append the exact tag, filename, bytes and SHA-256 to the active lock, keeping existing entries. Never replace or delete a locked asset; use a new tag and update the lock when replacing a pack. Release assets and the existing public repo are public, so only upload content suitable for public redistribution.

The build fetches only from this repository over HTTPS, checks archive sizes and SHA-256, rejects unsafe ZIP entries and conflicting local files, then invokes the same existing roster importer. A changed lock participates in native build identity. Exact native cache hits skip downloads; independent verified source caching reduces repeat transfers on native misses. Force rebuild bypasses cache restore. Missing or mismatched assets fail the build rather than silently omitting characters.

No extra mandatory full-length fights are added. The weekly/full qualification strategy and existing deployment remain unchanged. GitHub standard public-repository Actions runners and Releases do not require a paid storage subscription.
