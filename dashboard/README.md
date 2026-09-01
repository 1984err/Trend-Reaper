# Trend Reaper dashboard

The dashboard is a read-only view of the local ranked-extreme turning-point
study and descriptive broad-market context.

The dashboard is a local Vinext/React interface with four routes:

- `/` — live descriptive market internals and active-contract status
- `/research` — top/bottom-30 definitions, current membership, turning-point
  attempts and outcomes, build boundary, and legacy archive
- `/behavior` — cross-sectional asset behavior
- `/analyst` — manual, cached review of the active contract only

It reads `public/data/dashboard.json`, refreshes without caching, and binds to
`127.0.0.1`. It does not read `.env`, contact exchanges, place trades, or call AI.

Run locally with `npm run dev`; verify with `npm test`.
