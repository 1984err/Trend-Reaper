# Security policy

Trend Reaper is a research and paper-simulation project. It does not place live
orders and should not be given exchange trading keys, wallet seed phrases, or
private keys.

## Local security defaults

- The dashboard binds to `127.0.0.1` only and is not intended to be reachable
  from other computers.
- CoinGecko credentials belong only in `.env.local`, which Git ignores.
- Local databases, logs, generated builds, analysis workbooks, and simulation
  outputs are excluded from the GitHub package.
- No component requires administrator privileges.

## Before publishing

Run `tools/build_github_package.ps1`. The script creates an allowlisted export
and stops if common credential patterns are found. Review its report before
publishing.

If a secret is ever committed, revoke or rotate it immediately. Removing it in
a later commit does not remove it from Git history.

## Live trading

Do not add live execution without a separate security review, restricted API
permissions, withdrawal-disabled keys, position limits, kill switches, and a
paper-trading validation period.
