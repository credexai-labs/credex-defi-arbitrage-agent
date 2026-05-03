# CredexAI DeFi Arbitrage Agent

XRPL DEX arbitrage scanner with consensus-verified opportunity detection. Monitors order books across trading pairs, identifies circular arbitrage paths, and verifies each opportunity through the CredexAI 5-verifier Consensus Verification API before execution.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    DeFi Arbitrage Agent                          │
├─────────────────────────────────────────────────────────────────┤
│  POST /scan                                                     │
│    ├── 1. Fetch order books from XRPL node                      │
│    ├── 2. Detect arbitrage paths (graph analysis)               │
│    ├── 3. Verify each opportunity via CredexAI 5-verifier API   │
│    ├── 4. Generate execution transactions (if auto_execute)     │
│    └── 5. Issue provenance certificate                          │
├─────────────────────────────────────────────────────────────────┤
│  CREDX Transactions:                                            │
│    • 1 CREDX per opportunity verification                       │
│    • Execution tx hashes stored in provenance audit trail       │
└─────────────────────────────────────────────────────────────────┘
```

## API Reference

### `POST /scan`

Submit an arbitrage scan job. Returns immediately with a job ID for polling.

**Request Body:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `trading_pairs` | array | Yes | 2–20 trading pairs to scan |
| `min_profit_bps` | integer | No | Minimum profit threshold (basis points, default: 50) |
| `max_slippage_bps` | integer | No | Maximum slippage tolerance (basis points, default: 100) |
| `auto_execute` | boolean | No | Auto-execute verified opportunities (default: false) |

Each trading pair requires:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `base_currency` | string | Yes | Base currency code (e.g., "USD", "XRP") |
| `base_issuer` | string | No | Issuer address (null for XRP) |
| `quote_currency` | string | Yes | Quote currency code |
| `quote_issuer` | string | No | Issuer address (null for XRP) |

**Response (202 Accepted):**

```json
{
  "job_id": "uuid",
  "status": "pending",
  "poll_url": "/scan/{job_id}"
}
```

### `GET /scan/{job_id}`

Retrieve scan results.

**Response:**

```json
{
  "job_id": "uuid",
  "status": "completed",
  "submitted_at": "2026-01-15T10:30:00Z",
  "completed_at": "2026-01-15T10:30:05Z",
  "opportunities": [
    {
      "opportunity_id": "opp-abc12345",
      "path": ["USD/XRP", "XRP/EUR", "EUR/USD"],
      "estimated_profit_bps": 75,
      "estimated_profit_xrp": 0.45,
      "verification_status": "verified",
      "verification_tx_hash": "SIM_NO_XRPL_WALLET_a1b2c3d4",
      "confidence_score": 0.87
    }
  ],
  "total_credx_spent": 2,
  "transaction_hashes": ["SIM_NO_XRPL_WALLET_a1b2c3d4", "SIM_NO_XRPL_WALLET_e5f6g7h8"],
  "provenance_certificate": { ... }
}
```

### `GET /health`

Health check for container orchestration.

## Environment Setup

```bash
cp .env.example .env
# Edit .env with your configuration

# Required:
# - PROVENANCE_SIGNING_KEY: Generate with `openssl rand -hex 32`
# - CREDEXAI_API_KEY: From https://credexai.live/dashboard

# Optional:
# - XRPL_WALLET_SEED: Leave empty for simulation mode
# - XRPL_NODE_URL: Defaults to Ripple's public node
```

## Running Locally

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8007 --reload
```

## Docker

```bash
docker build -t credexai-defi-arbitrage .
docker run -p 8007:8007 --env-file .env credexai-defi-arbitrage
```

## Transaction Model

Each scan generates multiple CREDX transactions:

1. **Verification transactions** — 1 CREDX per detected opportunity, paid to the 5-verifier consensus network
2. **Execution transactions** — Generated when `auto_execute=true` and opportunity is verified

All transaction hashes (verification and execution) are stored in the provenance audit trail for full traceability.

## Integration with Other Agents

- **Delegation Agent**: Can orchestrate this agent as part of a multi-strategy DeFi portfolio, scheduling scans at configurable intervals
- **Invoice Processing Agent**: Can process arbitrage P&L records for accounting and tax reporting

## Simulation Mode

When `XRPL_WALLET_SEED` is not configured, the agent operates in simulation mode:
- Transaction hashes are prefixed with `SIM_NO_XRPL_WALLET_` to clearly indicate they are not real
- Order book data is simulated
- No real transactions are submitted to the XRPL

## License

MIT — see [LICENSE](./LICENSE)
