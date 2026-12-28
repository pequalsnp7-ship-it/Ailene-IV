# AILENE IV — ChatGPT + Google Gemini bridge

Both assistants call the same production API and the same execution engine. There is
one operator credential, one route policy, and one receipt source; neither assistant
gets a private key or a separate trading implementation.

## Shared API contract

- OpenAPI file: [ailene-iv-openapi.yaml](./ailene-iv-openapi.yaml)
- Production base URL: https://ailene-iv-live-console.onrender.com
- Health: GET /health
- Execute: POST /api/live/execute
- Chain: Base (8453)
- Route: USDC → WETH on Uniswap, then WETH → USDC on Sushi, submitted atomically.
- Default input: 5 USDC. The caller may specify another positive USDC amount.
- Maximum notional: $5,000,000 per execution.
- Output token: Base WETH only.

## ChatGPT

Create a GPT Action and import `ailene-iv-openapi.yaml`. Configure Action
authentication as HTTP Bearer and enter the AILENE operator token in the GPT's
secret authentication settings. Do not put the token in the OpenAPI file, prompt,
or conversation. The Action operation is `executeAileneBaseTrade`.

## Google Gemini

Create an API/function tool using the same OpenAPI contract. Configure the request
header `Authorization: Bearer <AILENE_OPERATOR_TOKEN>` in the platform's secret
or server-side credential facility. Do not place the token in a Gemini system
instruction, user-visible prompt, source repository, or client-side code. Expose
`executeAileneBaseTrade` as the callable function. If the Gemini surface in use
does not accept imported OpenAPI, define the same POST operation from the schema
in the OpenAPI file and keep the credential in its server-side secret store.

## Execution response handling

- `state=confirmed`: report success only with the returned `execution.transactionHash`
  and `explorer` URL.
- `state=pending`: report pending and check the operation status; do not submit again.
- `state=pruned`: no operation was submitted; report the returned route reason.
- `state=failed`: report failure and inspect the returned execution receipt.
- HTTP timeout or uncertain submission: check UserOperation status before any retry.

The API retains the server-side signer, designated-wallet restriction, live quote and
simulation path, actual sponsorship check, atomic batching, and independent M-311
Boolean-state verification. The assistants are API clients only; neither receives
wallet signing material.
