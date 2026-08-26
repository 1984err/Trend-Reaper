# Trend Reaper dashboard

The dashboard is a local Vinext/React interface with four routes:

- `/` — live Major Trend status
- `/research` — thesis reliability and failure diagnostics
- `/behavior` — cross-sectional asset behavior
- `/analyst` — manual, cached Hermes review

It reads `public/data/dashboard.json`, refreshes without caching, and binds to
`127.0.0.1`. It does not read `.env`, contact exchanges, place trades, or call AI.

Run locally with `npm run dev`; verify with `npm test`.
