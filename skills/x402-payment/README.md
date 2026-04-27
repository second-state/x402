# x402-payment skill

A Claude Code skill that pays x402-gated URLs by opening a local browser page
for MetaMask to sign, then retries the request with the signed payment header.

Vendored here so x402 Hub development/testing doesn't depend on the external
`x402-chatbot` repo. Usage is documented in `SKILL.md`.

## Quick test against x402 Hub

```bash
# 1. Start the hub in one terminal
uv run flask --app app run

# 2. Hit a paid listing from another terminal
python3 skills/x402-payment/x402_pay.py http://localhost:5000/paid/<listing_id>

# POST example
python3 skills/x402-payment/x402_pay.py http://localhost:5000/paid/<listing_id> \
  --method POST \
  --body '{"hello":"world"}'
```

A browser tab opens on `localhost:18402` with payment details (amount, token,
recipient); sign in MetaMask and the script retries the URL with the signed
`X-PAYMENT` header, printing the upstream response as JSON on stdout.

Requires MetaMask in the default browser with a Base Sepolia USDC balance.

## Files

| File | Purpose |
|---|---|
| `SKILL.md` | Skill manifest + invocation reference (read by the agent). |
| `x402_pay.py` | Entry-point script. Stdlib only, no Python deps. |
| `payment_page.html` | Browser page served at `localhost:18402`; shows payment info and triggers signing. |
| `wallet_entry.js` | Source for the MetaMask/viem signing logic. |
| `dist/wallet.bundle.js` | Pre-built browser bundle loaded by `payment_page.html`. Committed so users don't need Node. |
| `build_wallet.mjs` | esbuild script to regenerate `dist/wallet.bundle.js`. |
| `package.json`, `pnpm-lock.yaml` | JS dependencies used only when rebuilding the bundle. |

## Rebuilding the wallet bundle

Only needed if you change `wallet_entry.js`:

```bash
cd skills/x402-payment
pnpm install
pnpm build            # runs build_wallet.mjs -> dist/wallet.bundle.js
```

## Compatibility

- x402 protocol **v2** (matches `x402==2.8.0` on the hub server).
- Payment header sent as both `X-PAYMENT` and `PAYMENT-SIGNATURE` for
  v1/v2 compatibility.
- Supports `exact` EVM scheme on Base and Base Sepolia.
