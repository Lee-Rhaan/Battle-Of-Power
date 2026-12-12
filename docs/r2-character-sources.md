# R2 character sources

The existing Git roster remains supported. R2 bundles use exactly the same universal manifests and split character archives, materialized before prepare-native.py. The production asset deployment is unchanged.

## One-time setup

1. Create a Standard R2 bucket named `bop-character-sources` (default location, no jurisdiction restriction). Leave public access disabled and do not attach a public domain.
2. Under R2 API tokens, create an Object Read only account token scoped to this bucket. Store its S3 Access Key ID and Secret Access Key in repository Actions secrets named `BOP_R2_SOURCE_ACCESS_KEY_ID` and `BOP_R2_SOURCE_SECRET_ACCESS_KEY`. Never commit credentials.
3. Add repository Actions variable `BOP_R2_SOURCE_ACCOUNT_ID` with the Cloudflare account ID (32 hex characters).
4. Upload the four original prepared BOP-Dragon-Ball ZIP bundles to the bucket root using the exact names in `tools/r2-dragon-ball-pending.json`. Do not extract or overwrite active object keys with modified contents.
5. After all uploads and credentials are configured, promote the pending bundle entries into `tools/r2-character-sources.json` in a separate PR and allow CI to qualify the expanded roster. The initial lock is deliberately empty so infrastructure can be merged safely before setup.

## Future expansions

Upload another uniquely named ZIP (max 300,000,000 bytes) with one universal manifest and its flat, checksummed 20 MiB parts. Append its exact key, bytes and SHA-256 to the active lock, keeping existing entries. A changed lock participates in native build identity. Missing or mismatched objects, unsafe ZIP entries and conflicting local roster files fail before native preparation. Old Git packs stay in place.

Exact native cache hits skip R2 entirely; on native misses the independent checksum-addressed source cache can reuse previously validated ZIPs. Force rebuild bypasses cache restore. GitHub Actions caches are not a confidentiality boundary in a public repository, so do not store confidential material in character bundles. The R2 bucket itself remains private; CI uses read-only credentials and never puts credentials into the cache.

No additional mandatory fight shards are added. Weekly/full qualification remains unchanged. If PRs from forks need to build the active roster and have no secrets or verified cache, they will fail closed rather than deploy an incomplete roster.
