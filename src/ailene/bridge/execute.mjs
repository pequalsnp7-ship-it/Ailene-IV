import fs from "node:fs";
import { createPublicClient, http } from "viem";
import { base } from "viem/chains";
import { entryPoint08Address } from "viem/account-abstraction";
import { privateKeyToAccount } from "viem/accounts";
import { createSmartAccountClient } from "permissionless";
import { to7702SimpleSmartAccount } from "permissionless/accounts";
import { createPimlicoClient } from "permissionless/clients/pimlico";

const IMPLEMENTATION = "0xe6Cae83BdE06E4c305530e199D7217f42808555B";
const AUTHORIZED_WALLET = "0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1";

function readConfig(name) {
  const direct = (process.env[name] || "").trim();
  if (direct) return direct;
  const file = (process.env[name + "_FILE"] || `/etc/secrets/${name}`).trim();
  try { return fs.readFileSync(file, "utf8").trim(); } catch { return ""; }
}

function readSecret() {
  const value = readConfig("METAMASK_PRIVATE_KEY");
  if (!value) throw new Error("MetaMask signing key file is not mounted.");
  return value.startsWith("0x") ? value : "0x" + value;
}

function pimlicoConfig() {
  let url = readConfig("PIMLICO_BASE_RPC_URL");
  if (!url) {
    const key = readConfig("PIMLICO_API_KEY");
    if (!key) throw new Error("Pimlico Base RPC credentials are not configured.");
    url = `https://api.pimlico.io/v2/8453/rpc?apikey=${key}`;
  }
  const parsed = new URL(url);
  if (parsed.protocol !== "https:" || parsed.hostname !== "api.pimlico.io" || parsed.pathname.replace(/\/$/, "") !== "/v2/8453/rpc") {
    throw new Error("PIMLICO_BASE_RPC_URL must be the Pimlico Base endpoint.");
  }
  const queryPolicy = [...parsed.searchParams.entries()].find(([key, value]) => {
    const normalized = key.toLowerCase().replace(/[^a-z]/g, "");
    return ["sponsorshippolicyid", "policyid"].includes(normalized) && value.trim();
  })?.[1] || "";
  const policy = (readConfig("PIMLICO_BASE_SPONSORSHIP_POLICY_ID") || queryPolicy).trim();
  if (!policy) throw new Error("PIMLICO_BASE_SPONSORSHIP_POLICY_ID is not configured.");
  return { url, policy };
}

async function main() {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  const request = JSON.parse(input || "{}");
  if (request.mode === "sponsorship_check") {
    const owner = privateKeyToAccount(readSecret());
    if (owner.address.toLowerCase() !== AUTHORIZED_WALLET.toLowerCase() ||
        (request.expectedWallet || "").toLowerCase() !== AUTHORIZED_WALLET.toLowerCase()) {
      throw new Error("Server signer does not match the designated AILENE wallet.");
    }
    const { url, policy } = pimlicoConfig();
    const publicClient = createPublicClient({ chain: base, transport: http("https://mainnet.base.org") });
    if (await publicClient.getChainId() !== 8453) throw new Error("Base RPC chain ID verification failed.");
    const implementationCode = await publicClient.getCode({ address: IMPLEMENTATION });
    const entryPointCode = await publicClient.getCode({ address: entryPoint08Address });
    if (!implementationCode || implementationCode === "0x" || !entryPointCode || entryPointCode === "0x") {
      throw new Error("Base account implementation or EntryPoint 0.8 is not deployed.");
    }
    const code = (await publicClient.getCode({ address: owner.address })) || "0x";
    const expectedDelegation = "0xef0100" + IMPLEMENTATION.slice(2).toLowerCase();
    if (code !== "0x" && code.toLowerCase() !== expectedDelegation.toLowerCase()) {
      throw new Error("Authorized EOA is delegated to unexpected code.");
    }
    const account = await to7702SimpleSmartAccount({ client: publicClient, owner });
    if (account.address.toLowerCase() !== owner.address.toLowerCase()) {
      throw new Error("EIP-7702 account address does not match the authorized wallet.");
    }
    const pimlicoClient = createPimlicoClient({
      chain: base,
      transport: http(url),
      entryPoint: { address: entryPoint08Address, version: "0.8" }
    });
    const smartAccountClient = createSmartAccountClient({
      account,
      chain: base,
      bundlerTransport: http(url),
      paymaster: pimlicoClient,
      paymasterContext: { sponsorshipPolicyId: policy },
      userOperation: {
        estimateFeesPerGas: async () => await pimlicoClient.getUserOperationGasPrice().then(x => x.fast)
      }
    });
    const authorization = code.toLowerCase() === expectedDelegation.toLowerCase() ? undefined : await owner.signAuthorization({
      address: IMPLEMENTATION,
      chainId: base.id,
      nonce: await publicClient.getTransactionCount({ address: owner.address })
    });
    try {
      const prepared = await smartAccountClient.prepareUserOperation({
        calls: [{ to: "0x000000000000000000000000000000000000dEaD", value: 0n, data: "0x" }],
        ...(authorization ? { authorization } : {})
      });
      const finalPaymasterData = await pimlicoClient.getPaymasterData({
        ...prepared,
        chainId: base.id,
        entryPointAddress: entryPoint08Address,
        context: { sponsorshipPolicyId: policy }
      });
      const accepted = Boolean(finalPaymasterData?.paymaster && finalPaymasterData?.paymasterData &&
        finalPaymasterData.paymasterData !== "0x");
      process.stdout.write(JSON.stringify({
        state: accepted ? "sponsored" : "rejected",
        accepted,
        broadcast: false,
        chainId: base.id,
        sender: owner.address,
        entryPoint: entryPoint08Address,
        paymaster: finalPaymasterData?.paymaster || null,
        paymasterDataBytes: finalPaymasterData?.paymasterData ? (finalPaymasterData.paymasterData.length - 2) / 2 : 0,
        callCount: 1,
        callTarget: "0x000000000000000000000000000000000000dEaD",
        callValue: "0",
        preparedCallGasLimit: prepared.callGasLimit?.toString?.() || null,
        preparedVerificationGasLimit: prepared.verificationGasLimit?.toString?.() || null,
        preparedPreVerificationGas: prepared.preVerificationGas?.toString?.() || null
      }));
    } catch (error) {
      const reason = String(error?.shortMessage || error?.message || error)
        .replace(/https:\/\/api\.pimlico\.io\/v2\/8453\/rpc\?[^\s"'\x60]+/g, "https://api.pimlico.io/v2/8453/rpc?[redacted]")
        .slice(0, 500);
      process.stdout.write(JSON.stringify({
        state: "rejected",
        accepted: false,
        broadcast: false,
        chainId: base.id,
        sender: owner.address,
        reason
      }));
    }
    return;
  }
  if (!Array.isArray(request.calls) || request.calls.length < 2 || request.calls.length > 5) {
    throw new Error("Execution bridge requires 2–5 calls in one atomic batch.");
  }
  const calls = request.calls.map((call, index) => {
    if (!/^0x[0-9a-fA-F]{40}$/.test(call.to || "")) throw new Error(`Call ${index} has an invalid target.`);
    if (!/^0x(?:[0-9a-fA-F]{2})*$/.test(call.data || "")) throw new Error(`Call ${index} has invalid calldata.`);
    const value = BigInt(call.value ?? "0");
    if (value !== 0n) throw new Error("This USDC/WETH route must not send native value.");
    return { to: call.to, value: 0n, data: call.data };
  });

  const owner = privateKeyToAccount(readSecret());
  if (owner.address.toLowerCase() !== AUTHORIZED_WALLET.toLowerCase() ||
      (request.expectedWallet || "").toLowerCase() !== AUTHORIZED_WALLET.toLowerCase()) {
    throw new Error("Server signer does not match the designated AILENE wallet.");
  }

  const { url, policy } = pimlicoConfig();
  const publicClient = createPublicClient({ chain: base, transport: http("https://mainnet.base.org") });
  if (await publicClient.getChainId() !== 8453) throw new Error("Base RPC chain ID verification failed.");
  const implementationCode = await publicClient.getCode({ address: IMPLEMENTATION });
  const entryPointCode = await publicClient.getCode({ address: entryPoint08Address });
  if (!implementationCode || implementationCode === "0x") {
    throw new Error("The official Simple7702Account implementation is not deployed on Base.");
  }
  if (!entryPointCode || entryPointCode === "0x") {
    throw new Error("ERC-4337 EntryPoint 0.8 is not deployed on Base.");
  }

  const code = (await publicClient.getCode({ address: owner.address })) || "0x";
  const expectedDelegation = "0xef0100" + IMPLEMENTATION.slice(2).toLowerCase();
  if (code !== "0x" && code.toLowerCase() !== expectedDelegation.toLowerCase()) {
    throw new Error("The authorized EOA is already delegated to different code; refusing to overwrite it.");
  }

  const account = await to7702SimpleSmartAccount({ client: publicClient, owner });
  if (account.address.toLowerCase() !== owner.address.toLowerCase()) {
    throw new Error("EIP-7702 smart account did not preserve the authorized EOA address.");
  }

  const pimlicoClient = createPimlicoClient({
    chain: base,
    transport: http(url),
    entryPoint: { address: entryPoint08Address, version: "0.8" }
  });
  const smartAccountClient = createSmartAccountClient({
    account,
    chain: base,
    bundlerTransport: http(url),
    paymaster: pimlicoClient,
    paymasterContext: { sponsorshipPolicyId: policy },
    userOperation: {
      estimateFeesPerGas: async () => await pimlicoClient.getUserOperationGasPrice().then(x => x.fast)
    }
  });

  const isDeployed = code.toLowerCase() === expectedDelegation.toLowerCase();
  const authorization = isDeployed ? undefined : await owner.signAuthorization({
    address: IMPLEMENTATION,
    chainId: base.id,
    nonce: await publicClient.getTransactionCount({ address: owner.address })
  });

  let userOpHash;
  try {
    userOpHash = await smartAccountClient.sendUserOperation({
      calls,
      ...(authorization ? { authorization } : {})
    });
  } catch (error) {
    process.stdout.write(JSON.stringify({
      state: "pending",
      sender: owner.address,
      implementation: IMPLEMENTATION,
      entryPoint: entryPoint08Address,
      userOpHash: null,
      transactionHash: null,
      success: null,
      reason: "Pimlico submission response was uncertain; do not resubmit automatically. " + (error?.message || String(error))
    }));
    return;
  }

  try {
    const result = await smartAccountClient.waitForUserOperationReceipt({ hash: userOpHash, timeout: 180000 });
    const transactionHash = result?.receipt?.transactionHash || null;
    process.stdout.write(JSON.stringify({
      state: result?.success ? "confirmed" : "failed",
      sender: owner.address,
      implementation: IMPLEMENTATION,
      entryPoint: entryPoint08Address,
      userOpHash,
      transactionHash,
      success: Boolean(result?.success),
      actualGasCost: result?.actualGasCost?.toString?.() || null,
      blockNumber: result?.receipt?.blockNumber?.toString?.() || null,
      reason: result?.reason || null
    }));
  } catch (error) {
    process.stdout.write(JSON.stringify({
      state: "pending",
      sender: owner.address,
      implementation: IMPLEMENTATION,
      entryPoint: entryPoint08Address,
      userOpHash,
      transactionHash: null,
      success: null,
      reason: error?.message || String(error)
    }));
  }
}

main().catch(error => {
  process.stderr.write(error?.stack || String(error));
  process.exitCode = 1;
});
