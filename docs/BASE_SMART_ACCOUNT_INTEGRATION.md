# Base Mainnet smart-account integration boundary

## Fixed configuration

- Network: Base Mainnet, chain ID 8453 (`0x2105`).
- Expected MetaMask owner EOA: `0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1`.
- The owner EOA and the smart-account contract address are different configuration concepts. Never infer that they are the same.
- OS-independent browser integration uses the EIP-1193 provider exposed by MetaMask; no operating-system-specific wallet assumptions are made.

## Implemented in this change

- EIP-1193 provider presence check.
- Base chain-ID validation, including rejection of Ethereum Mainnet and malformed IDs.
- Interactive MetaMask account request and exact comparison to the configured owner EOA.
- Second chain check after the interactive account request.
- Mandatory contract-specific, read-only on-chain owner-verifier callback. Missing verifier, missing smart-account address, or a false result fails closed.
- Account/network/disconnect event invalidation hook.
- Automated Node tests for chain mismatch, owner mismatch, missing smart-account address, missing verifier, failed owner verification, and successful verification.
- No private-key/seed-phrase handling and no transaction submission path.

## Still blocked pending authoritative contract details

The repository does not yet identify the deployed smart-account address, smart-account implementation, factory, or ABI on Base. Therefore an actual on-chain owner read cannot honestly be completed by this generic adapter. The application must provide all of the following before the verifier can return true:

1. The deployed smart-account contract address on Base Mainnet.
2. The exact account implementation (for example, Safe, Kernel, or another ERC-4337 account) and its verified ABI/version.
3. The correct read-only owner/authorization method for that implementation.
4. A trusted Base RPC endpoint and chain-specific deployment/EntryPoint configuration if ERC-4337 is enabled.

Do not substitute the EOA for the smart-account address. Do not guess an owner method or factory. The verifier must read the deployed contract on chain 8453 and return literal `true` only when the supplied EOA is authorized.

## Signing, ERC-4337, and live-trading obligations

- Any future transaction must be presented to MetaMask for explicit user approval; backend services must never custody the seed phrase or private key.
- ERC-4337 and Pimlico remain disabled adapter boundaries until account implementation, EntryPoint version, bundler, paymaster policy, and simulation are verified for Base.
- Store any Pimlico credential only as a repository Actions secret named `PIMLICO_API_KEY`; never commit it or paste it into source.
- No live trade route is added by this change. Keep `TRADING_MODE=paper` and `LIVE_TRADING_ENABLED=false`.
- A future live release requires independent contract/security review, fork tests, quote and token-decimal validation, slippage/gas/MEV controls, nonce/reorg handling, explicit operator authorization, and a separate reviewed release change.

## Status

This is a tested wallet identity and verification boundary, not a completed smart-account deployment, not an ERC-4337 submission implementation, and not authorization to trade live funds.
