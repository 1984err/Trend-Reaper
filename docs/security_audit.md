# Security audit — 2026-08-20

## Result

- Python tests: 21 passed.
- Dashboard production build: passed.
- Dashboard production dependency audit: 0 known vulnerabilities.
- Allowlist-based GitHub package scan: passed.
- No credential files, private keys, databases, logs, spreadsheets, or files
  near GitHub's 100 MB limit were found in the package.
- No CoinGecko key, Telegram token, chat ID, or wallet credential is included.
- No live-order, wallet-signing, or exchange-authentication capability exists.
- Dashboard and helper services bind only to `127.0.0.1`.

## Network and credential controls

- CoinGecko and Telegram values load from ignored `.env.local`.
- CoinGecko calls use bounded retries and temporary-rate-limit backoff.
- The hourly Hyperliquid collector uses one primary-market metadata request.
- The 15-minute scanner refreshes the known matched universe and evaluates only
  explicitly saved alert rules; there is no hidden default strategy.
- Telegram request failures are converted to sanitized errors so the bot token,
  which Telegram requires inside its API URL, cannot enter a traceback or log.
- The local rule/analyst helper checks the browser Origin against the expected
  loopback dashboard origins and limits saved-rule payload size and count.
- Hermes is manually invoked in read-only safe mode and receives summarized
  evidence rather than the database or credentials.

## Research leakage controls

- Backfill remains labelled and separate from prospective candidate outcomes.
- The Challenger Funnel uses chronological 60% discovery, 20% selection, and
  20% final-holdout segments.
- Final holdout results cannot affect challenger ranking or status.
- Funnel filters use only information available at signal time.
- Outcome-only inspection filters are not transferred into the Simulator.
- Frozen candidates count only continuous signals occurring after their freeze
  timestamp.

## Publishing boundary

Run `tools\build_github_package.ps1` from the private working project and push
only `github-package\trend-reaper`. The package builder preserves that folder's
existing `.git` directory while replacing only its allowlisted working files.

Security remains an ongoing process. Re-run the package builder, Python tests,
dashboard build, dependency audit, and `git status` before each public release.
