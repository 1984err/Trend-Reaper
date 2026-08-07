# Trend Reaper dashboard

The dashboard is a local, read-only view of Trend Reaper collection and paper
simulation data. For normal use, run `OPEN TREND REAPER DASHBOARD.cmd` from the
project root.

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

The dashboard reads `public/data/dashboard.json`, which the Python collector
updates after every successful snapshot. It does not read `.env.local`, connect
to exchanges, or place trades.
