# Security Policy for the Monthly Forecast Assistant (MFA)

## Supported versions

Only the latest commit on the default branch is maintained.

## Reporting a vulnerability

Report suspected vulnerabilities privately through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability**. Do not open a public issue. Include the affected file or command, steps to reproduce and
the impact you expect.

## Scope

In scope: the `mfa` package, the `ui/` workspace, configuration files, CI workflows and committed data files.

Out of scope: the M5 and FreshRetailNet datasets themselves, third-party dependencies (report those upstream), and
any deployment not maintained by the author.

## Security design

- No credentials are stored in the repository. Live AI calls read `ANTHROPIC_API_KEY` from a git-ignored `.env` file
  or from `ant auth login`; run manifests and logs redact keys.
- No model is called without a credential. Live investigations are additionally disabled in the committed
  configuration (`agent.live_calls_authorized: false`); the Planning Copilot stays offline unless `MFA_COPILOT_LIVE=1`;
  the Signal Agent and evaluation commands call the API when a key is present unless `agents_enabled: false` is set
  in `config/policy.yaml`. Backend calls are capped by a cost ledger with a hard budget stop; the Copilot has its own
  session and total limits.
- Agent SQL is read-only, SELECT-only, restricted to allow-listed views and columns, row-limited and time-limited.
- Email and announcement text is treated as untrusted input; extracted text cannot become SQL, a tool call or a policy
  change.
- The audit log is append-only and hash-chained; `mfa audit-verify` detects edits inside the chain.
- The Streamlit workspace sends no usage statistics, hides error details and never writes to the backend. It binds to
  localhost when started as documented (`--server.address localhost`); the committed configuration sets no address so
  that a managed host can serve it.

## Known limits

There is no authentication: approver names are self-declared, and anyone with access to the project folder can read
and change every file. MFA is a single-user analyst tool, not a multi-user service.
