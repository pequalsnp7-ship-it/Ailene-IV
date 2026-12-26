import test from "node:test";
import assert from "node:assert/strict";
import {
  assertBaseChain,
  connectAndVerifyBaseWallet,
  EXPECTED_OWNER,
} from "../src/base-wallet.mjs";

const SMART_ACCOUNT = "0x1111111111111111111111111111111111111111";

function provider({ chainId = "0x2105", accounts = [EXPECTED_OWNER] } = {}) {
  return {
    async request({ method }) {
      if (method === "eth_chainId") return chainId;
      if (method === "eth_requestAccounts") return accounts;
      throw new Error("Unexpected RPC method: " + method);
    },
  };
}

test("accepts Base Mainnet chain ID 8453", async () => {
  assert.equal(await assertBaseChain(provider()), "0x2105");
});

test("rejects Ethereum Mainnet and every non-Base chain", async () => {
  await assert.rejects(() => assertBaseChain(provider({ chainId: "0x1" })), /Base Mainnet/);
});

test("rejects malformed chain IDs", async () => {
  await assert.rejects(() => assertBaseChain(provider({ chainId: "8453" })), /invalid chain ID/);
});

test("requires the configured MetaMask owner account", async () => {
  const other = "0x2222222222222222222222222222222222222222";
  await assert.rejects(
    () => connectAndVerifyBaseWallet(provider({ accounts: [other] }), {
      smartAccountAddress: SMART_ACCOUNT,
      verifySmartAccountOwner: async () => true,
    }),
    /does not match/,
  );
});

test("fails closed if smart-account address is absent", async () => {
  await assert.rejects(
    () => connectAndVerifyBaseWallet(provider(), {
      verifySmartAccountOwner: async () => true,
    }),
    /Smart-account address/,
  );
});

test("fails closed if no contract-specific owner verifier is supplied", async () => {
  await assert.rejects(
    () => connectAndVerifyBaseWallet(provider(), { smartAccountAddress: SMART_ACCOUNT }),
    /on-chain owner verifier/,
  );
});

test("fails closed when on-chain owner check returns false", async () => {
  await assert.rejects(
    () => connectAndVerifyBaseWallet(provider(), {
      smartAccountAddress: SMART_ACCOUNT,
      verifySmartAccountOwner: async () => false,
    }),
    /owner verification failed/,
  );
});

test("returns verified identity only after the on-chain verifier approves", async () => {
  const result = await connectAndVerifyBaseWallet(provider(), {
    smartAccountAddress: SMART_ACCOUNT,
    verifySmartAccountOwner: async ({ chainId, ownerAddress, smartAccountAddress }) =>
      chainId === 8453 &&
      ownerAddress.toLowerCase() === EXPECTED_OWNER.toLowerCase() &&
      smartAccountAddress === SMART_ACCOUNT,
  });
  assert.equal(result.chainId, 8453);
  assert.equal(result.ownerVerified, true);
  assert.equal(result.liveTradingEnabled, false);
});
