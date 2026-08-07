# Security audit — 2026-08-08

## Result

- Dashboard production dependencies: 0 known vulnerabilities (`npm audit`).
- Complete dashboard dependency tree: 0 known vulnerabilities after upgrades.
- Python tests: 6 passed.
- Dashboard production build: passed.
- Dashboard binds to `127.0.0.1`; it is not exposed to the LAN by default.
- No administrator privileges are requested.
- No live-order or wallet-signing capability exists.
- GitHub export secret scan: passed.

## Mitigations applied

- Updated React, Vite, Cloudflare Vite tooling, and Wrangler to patched releases.
- Removed unused Drizzle database dependencies from the dashboard package.
- Added comprehensive ignore rules for secrets, databases, logs, builds, caches,
  personal spreadsheets, and generated research outputs.
- Added an allowlist-based GitHub package builder with a credential scan.
- Restricted both dashboard configuration and the clickable launcher to loopback.

## Required owner action

Rotate the CoinGecko Demo API key that was present during the audit, then replace
the value only in the ignored local `.env.local` file. Never commit that file.

Security is a continuing process. Re-run `npm audit` after dependency updates and
rebuild the safe package before each public release.
