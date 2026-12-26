# AILENE IV — Preflight and Release-Gate Checklist

**Purpose:** one authoritative checklist for cleaning the repository and deciding whether a build is ready for paper-trading validation. This document does not authorize live trading.

## 1. Repository hygiene

- [ ] Inventory every tracked source, test, workflow, and documentation file on the release candidate branch.
- [ ] Mark each item as active, obsolete, duplicate, experimental, or blocked.
- [ ] Remove only code proven to be unreachable, superseded, or unused; preserve history and tests.
- [ ] Remove stale README statements and synchronize documentation with current behavior.
- [ ] Reconcile historical test suites and prior claimed results; do not report them as verified until imported and run.
- [ ] Run formatting, lint, type/static checks where configured, dependency audit, and secret scan.
- [ ] Confirm no credentials, seed phrases, private keys, RPC secrets, or tokens are committed.

## 2. Build and CI gate

- [ ] Install from a clean environment using the documented lock/dependency process.
- [ ] Run the full Python test suite.
- [ ] Run the Node wallet-guard test suite.
- [ ] Run lint/static checks and resolve all failures.
- [ ] Verify the workflow on the exact release-candidate commit (not an older commit).
- [ ] Record branch, commit SHA, workflow run ID, job results, and test totals.
- [ ] Confirm a clean checkout reproduces the result.

## 3. Strategy and quote correctness

- [ ] Define canonical token identity by chain ID and contract address, not ticker text.
- [ ] Validate token decimals, quote units, pool fee tier, route, quote size, and venue identity.
- [ ] Bind each quote to trusted source, block number/hash, timestamp, and chain.
- [ ] Reject stale, future-dated, cross-block-incoherent, malformed, or unverifiable quotes.
- [ ] Validate exact-input/exact-output math against independent venue/router simulation.
- [ ] Model gas, priority fees, slippage, price impact, MEV, transfer taxes, and failed/reverted transactions.
- [ ] Add deterministic fixtures and fork/testnet integration tests for each supported route.
- [ ] Keep opportunity analysis advisory until the quote adapters are independently validated.

## 4. Risk and paper-ledger gate

- [ ] Confirm all trader profiles use the same non-bypassable deterministic risk gate.
- [ ] Verify position, exposure, daily-loss, slippage, minimum-edge, stale-quote, and concentration limits.
- [ ] Replace automatic booking of estimated opportunity profit with explicit paper settlement outcomes.
- [ ] Ensure only settled simulated outcomes affect realized-simulation daily P&L.
- [ ] Make trade submission, settlement, and daily-loss accounting atomic under concurrency.
- [ ] Add persistent ledger storage, UTC-day boundary tests, idempotent settlement, and restart recovery.
- [ ] Record fees, gas, partial fills, failed fills, and adverse execution outcomes in the ledger.
- [ ] Test Stop during in-flight work and verify no new work is admitted while draining.
- [ ] Confirm daily-loss limits cannot be bypassed by restart, duplicate requests, profile changes, or parallel submissions.

## 5. API, dashboard, and operator security

- [ ] Require authentication on every sensitive route; keep only deliberate health/readiness routes public.
- [ ] Replace the single shared bearer token with appropriate operator identity, roles, rotation, and audit logging before multi-user deployment.
- [ ] Add rate limits, request-size limits, origin/CSRF protections as appropriate, and security headers.
- [ ] Ensure secrets never enter browser storage, URLs, logs, responses, or client bundles.
- [ ] Require HTTPS and deployment secret management.
- [ ] Verify dashboard Start/Stop/status behavior against the actual API.
- [ ] Confirm Stop semantics and failure behavior are documented accurately.
- [ ] Ensure Gemini is advisory only, cannot change limits or execute actions, and fails closed when configured as required.
- [ ] Test API authorization, malformed input, replay/duplicate requests, and service restart behavior.

## 6. Base wallet and smart-account gate

- [ ] Confirm Base Mainnet chain ID 8453 and the intended public owner EOA.
- [ ] Obtain and independently verify the deployed smart-account address.
- [ ] Identify the exact account implementation, factory, version, and verified ABI.
- [ ] Implement the real read-only on-chain owner/authorization check; do not use a mock callback in production.
- [ ] Verify the owner relationship against a trusted Base RPC and chain ID.
- [ ] Invalidate authorization on account, chain, provider, and disconnect changes.
- [ ] Keep private keys and seed phrases exclusively in the user's wallet; never collect or store them in AILENE.
- [ ] Keep signing, bundler submission, paymaster use, and transaction broadcast disabled until separately reviewed.

## 7. Live-trading release gate — currently NOT CLEARED

- [ ] Independent security review of the full codebase and smart-account integration.
- [ ] Independent strategy validation with realistic historical and out-of-sample data.
- [ ] Fork/testnet execution tests covering failures, reorgs, nonce handling, partial fills, and recovery.
- [ ] Operational monitoring, alerting, incident response, backups, and recovery drills.
- [ ] Explicit operator approval of a separately versioned live-execution design.
- [ ] Separate audited implementation and staged rollout with hard exposure caps and kill controls.

## 8. Current known status (last repository inspection)

- Paper-only execution: **implemented**; live transaction path is not present.
- Python and Node CI: **previously passed** on commit `9cc9d1309ae1a6620afab32feabd0124e2cf4339`; this does not certify a later branch head.
- Pull request #1: **open, not merged** at last inspection.
- Current PR head observed: `3bc601ba0f113cc1e15290143ebaba15e737dabe`.
- Paper daily P&L: **not settlement-based** in the inspected source; it currently sums estimated net profit on created paper trades.
- Paper ledger and automation state: **in-memory** and reset on process restart.
- Market data: **caller-supplied snapshots**; trusted live DEX quote adapters are not implemented.
- Base smart-account verification: **incomplete** until authoritative deployment details and real verifier are supplied.
- ERC-4337/Pimlico, signing, and live trading: **not implemented**.
- Security audit and historical-suite reconciliation: **not completed**.

## Release decision

**Current decision: NO-GO for live trading.** A paper-validation preflight may proceed only after the exact candidate commit passes the full build/test gate and the ledger/accounting behavior is corrected and covered by tests.

Update the status section only from evidence on the exact commit being reviewed. Never promote a planned, mocked, or user-reported item to implemented or verified without repository and test evidence.
