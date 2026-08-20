# Trend Reaper dashboard

The dashboard is Trend Reaper's local research interface. It displays the
Challenger Funnel, simulations, Robustness Gate, frozen prospective candidates,
saved Telegram rules, collection health, and the optional manual Hermes report.
It does not place trades. For normal use, run `OPEN TREND REAPER DASHBOARD.cmd`
from the project root.

## Development

Requirements: Node.js 22.13 or newer.

```powershell
npm install
npm run dev
```

The development server binds to `127.0.0.1` only.

## Verification

```powershell
npm run build
node --test tests\rendered-html.test.mjs
```

The dashboard reads `public/data/dashboard.json` and
`public/data/scenarios.json`, which Python refreshes after collection. It does
not read `.env.local`, connect directly to exchanges, or place trades. The
launcher also starts a loopback-only helper on port 3011 for saved alert rules
and manually requested Hermes analysis.
