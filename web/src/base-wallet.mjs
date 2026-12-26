export const BASE_MAINNET_CHAIN_ID = "0x2105";
export const BASE_MAINNET_DECIMAL_CHAIN_ID = 8453;
export const EXPECTED_OWNER = "0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1";

const ADDRESS_RE = /^0x[0-9a-fA-F]{40}$/;

function requireAddress(value, label) {
  if (typeof value !== "string" || !ADDRESS_RE.test(value)) {
    throw new Error(label + " is missing or is not a valid EVM address");
  }
  return value.toLowerCase();
}

function normalizeChainId(value) {
  if (typeof value !== "string" || !/^0x[0-9a-f]+$/i.test(value)) {
    throw new Error("Wallet returned an invalid chain ID");
  }
  return "0x" + BigInt(value).toString(16);
}

export async function assertBaseChain(provider) {
  if (!provider || typeof provider.request !== "function") {
    throw new Error("No EIP-1193 wallet provider is available");
  }
  const chainId = normalizeChainId(await provider.request({ method: "eth_chainId" }));
  if (chainId !== BASE_MAINNET_CHAIN_ID) {
    throw new Error("Wrong network: connect MetaMask to Base Mainnet (chain ID 8453)");
  }
  return chainId;
}

/**
 * Connects the user's existing MetaMask EOA and verifies that it is the owner
 * of the configured smart account. verifySmartAccountOwner MUST perform a
 * read-only check against the actual Base contract and its correct ABI.
 * This module deliberately has no private-key, signing, or transaction path.
 */
export async function connectAndVerifyBaseWallet(
  provider,
  { expectedOwner = EXPECTED_OWNER, smartAccountAddress, verifySmartAccountOwner } = {},
) {
  if (!provider || typeof provider.request !== "function") {
    throw new Error("No EIP-1193 wallet provider is available");
  }
  const owner = requireAddress(expectedOwner, "Expected MetaMask owner");
  const smartAccount = requireAddress(smartAccountAddress, "Smart-account address");
  if (typeof verifySmartAccountOwner !== "function") {
    throw new Error("A contract-specific on-chain owner verifier is required");
  }

  await assertBaseChain(provider);
  const accounts = await provider.request({ method: "eth_requestAccounts" });
  if (!Array.isArray(accounts) || accounts.length === 0) {
    throw new Error("MetaMask returned no connected account");
  }
  const connected = requireAddress(accounts[0], "Connected MetaMask account");
  if (connected !== owner) {
    throw new Error("Connected MetaMask account does not match the configured owner");
  }

  // Verify chain again after the interactive account request to catch a switch.
  await assertBaseChain(provider);
  const authorized = await verifySmartAccountOwner({
    provider,
    chainId: BASE_MAINNET_DECIMAL_CHAIN_ID,
    ownerAddress: accounts[0],
    smartAccountAddress,
  });
  if (authorized !== true) {
    throw new Error("On-chain smart-account owner verification failed");
  }

  return Object.freeze({
    chainId: BASE_MAINNET_DECIMAL_CHAIN_ID,
    ownerAddress: accounts[0],
    smartAccountAddress,
    ownerVerified: true,
    liveTradingEnabled: false,
  });
}

/** Attach fail-closed invalidation handlers to a previously verified session. */
export function watchWalletSession(provider, onInvalidated) {
  if (!provider || typeof provider.on !== "function") {
    throw new Error("Provider does not support EIP-1193 account/network events");
  }
  if (typeof onInvalidated !== "function") {
    throw new Error("An invalidation callback is required");
  }
  const invalidate = () => onInvalidated("Wallet account or network changed; reconnect and re-verify");
  provider.on("accountsChanged", invalidate);
  provider.on("chainChanged", invalidate);
  provider.on("disconnect", invalidate);
  return () => {
    provider.removeListener?.("accountsChanged", invalidate);
    provider.removeListener?.("chainChanged", invalidate);
    provider.removeListener?.("disconnect", invalidate);
  };
}
