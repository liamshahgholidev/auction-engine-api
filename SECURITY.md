# Security policy

This project is a non-production portfolio reference. Please do not publish credentials or personal information in issues. Report potential vulnerabilities privately via the repository's security reporting feature if enabled, or contact the repository owner privately.

## Safe operation

- Create unique Django and database secrets. Real .env files, SQLite databases, bytecode and build outputs are excluded from source control.
- DEBUG is off by default. The loopback Docker demo explicitly enables development mode; do not expose it publicly.
- Rotate/revoke any credentials exposed through an earlier repository or clone. Removing a file from a later commit does not erase prior copies.
- Set trusted hosts, HTTPS, secure proxy settings, and protected authenticated services before deployment.
- Run PostgreSQL and Redis integration tests and dependency audits on every change.

No guarantee is made that the software is free of vulnerabilities. Do not use it with real personal information or money without independent production review.
