# Security audit — 2026-08-30

## Research-contract isolation — 2026-08-30

- Legacy BTC-targeted models and Hermes memory are preserved under a read-only
  archive manifest and excluded from live computation and active evidence.
- Research-memory rows carry a contract version; pre-transition rows default to
  `legacy-pre-transition` and cannot be edited through active recommendation APIs.
- Hermes evidence packet schema 12 contains the active turning-point contract,
  collection health and archive boundary only. It excludes legacy model output,
  candidate funnels, BTC-forward outcomes and prior-contract memory.
- The corrected Phase 4 writes ranked top/bottom-30 membership, origin episodes,
  extreme-list exits, opposite-tail confirmations, relapses and censoring inside
  the same transaction as the source run.
- The active collector no longer calls the archived sign-crossing feature,
  discovery or validation pipeline.
- The new contract starts prospectively. Existing top-200 rows are never
  relabeled as historical top-300 membership.
- A source run with fewer than 60 eligible assets fails closed because two
  disjoint 30-asset tails cannot be formed.
- The state ledger stores market measurements and lineage only. It contains no
  API keys, Telegram credentials, wallet information or order capability.
- The event registry is derived entirely from local read-only market history
  and adds no network calls, credentials, execution capability or alert action.

## Result

- Python tests: 67 passed; 3 archived sign-study modules explicitly skipped.
- Dashboard production build: passed.
- Dashboard rendered-interface tests: 3 passed.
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
