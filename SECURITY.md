# Security policy

Trend Reaper is a research and paper-simulation project. It does not place live
orders and should not be given exchange trading keys, wallet seed phrases, or
private keys.

## Local security defaults

- The dashboard binds to `127.0.0.1` only and is not intended to be reachable
  from other computers.
- CoinGecko and Telegram credentials belong only in `.env.local`, which Git ignores.
- Telegram request errors are sanitized so token-bearing request URLs do not
  enter logs or tracebacks.
- Local databases, logs, generated builds, analysis workbooks, and simulation
  outputs are excluded from the GitHub package.
- The dashboard and local rule/analyst helper bind to `127.0.0.1`. The helper
  accepts browser requests only from the two expected loopback dashboard origins.
- No component requires administrator privileges.

## Before publishing

Run `tools/build_github_package.ps1`. The script creates an allowlisted export
and stops if common credential patterns are found. Review its report before
publishing.

Publish only `github-package\trend-reaper`. Do not publish the outer working
folder, even though its private files are also covered by ignore rules.

If a secret is ever committed, revoke or rotate it immediately. Removing it in
a later commit does not remove it from Git history.

The scanner is a safety net, not a guarantee. Never paste a credential into a
source file, command file, README, issue, screenshot, or committed dashboard
export. Do not force-add ignored files.

## Live trading

Do not add live execution without a separate security review, restricted API
permissions, withdrawal-disabled keys, position limits, kill switches, and a
paper-trading validation period.
