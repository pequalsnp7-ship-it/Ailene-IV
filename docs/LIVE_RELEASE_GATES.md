# AILENE IV live release gates

**Status: NOT CLEARED FOR REAL-FUNDS EXECUTION**

This file is the helper-agent operating contract and evidence checklist. It does not authorize trades.

## Helper-agent permissions

The first helper-agent release is read-only and advisory. It may:
- retrieve market quotes and calculate candidate net edge;
- run the independent risk preflight;
- monitor wallet batch status and transaction receipts;
- reconcile confirmed receipts against persisted trade intents;
- alert the operator about stale quotes, failed transactions, risk rejections, and missing receipts;
- write append-only audit events.

It may not:
- hold or request seed phrases, private keys, or signing credentials;
- sign, approve, or broadcast transactions;
- bypass or modify risk limits;
- turn on live trading or change production secrets;
- retry a transaction after an ambiguous wallet submission without first resolving the original batch/transaction status.

Every live transaction remains subject to an explicit operator review and MetaMask approval.

## Mandatory gates

- [ ] **Live risk parity:** every live preparation route calls the same independent risk engine as paper mode, fail-closed. Verify notional, daily realized loss, quote age, slippage, net edge after all costs, token/chain allowlists, and profile invariance.
- [ ] **Quote binding:** server-issued preparation IDs bind wallet, chain, token pair, amount, minimum output, quote expiry, and calldata digest. Reject stale, altered, replayed, duplicate, or cross-wallet requests.
- [ ] **Durable ledger:** persist intent, approval, wallet batch ID, transaction hash, receipt, revert reason, block, gas cost, sponsor cost, and reconciliation status. Use idempotency keys.
- [ ] **Paymaster hardening:** accept only required Pimlico paymaster RPC methods, chain 1, validated request shape and size; authenticate proxy calls; redact provider secrets and URLs from logs.
- [ ] **Helper agent:** implement read-only quote/risk/receipt monitor, alerting, and audit events. No autonomous signing or broadcasting.
- [ ] **Integration evidence:** API tests for authorization, risk rejection, provider failures, stale quote, replay, duplicate submission, altered calldata, and cross-wallet attempts.
- [ ] **Wallet rehearsal:** test on fork/testnet first; verify actual MetaMask atomic batch and paymaster capabilities; capture and independently reconcile a successful sponsored receipt.
- [ ] **Production configuration:** verify required secret key names exist without exposing values; verify safe status endpoint; rotate any secret that may have leaked.
- [ ] **CI and review:** all checks green on the exact release SHA; independent security review completed before unattended execution.

## Evidence record

For each gate, attach:
- exact commit SHA;
- command/test name and full pass/fail result;
- environment (local, fork, testnet, mainnet);
- transaction hash and receipt where applicable;
- reviewer and timestamp.

A Render deploy or HTTP 200 health response proves service availability only. It does not prove trading correctness, profitability, wallet authorization, or settlement.

## Research-proof boundary

The repository's reference SAT solver and certificate checkers are test utilities. They do not establish a polynomial-time 3-SAT algorithm or P=NP. Any such claim requires a complete formal statement and independent Lean kernel-checked proof, with no unverified assumptions.

## Release decision

Remain **NO-GO** for real funds until all mandatory gates have objective evidence and the operator explicitly authorizes the initial transaction.
