"""
CredexAI DeFi Arbitrage Agent — XRPL DEX Arbitrage Scanner

Scans the XRPL DEX for price discrepancies across trading pairs, monitors order
books, identifies arbitrage opportunities, and uses the CredexAI 5-verifier
Consensus Verification API to verify that detected opportunities are real before
executing. Each verification costs 1 CREDX.

Architecture:
    - Async pipeline with fire-and-forget job submission
    - In-memory job storage for demo mode
    - Multiple CREDX transactions per scan (opportunity detection + verification)
    - XRPL transaction generation for both verification and trade execution

Related agents:
    - The Delegation Agent can orchestrate this agent as part of a multi-strategy portfolio
    - The Invoice Processing Agent can track arbitrage P&L for accounting
"""

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CREDEXAI_API_URL = os.getenv("CREDEXAI_API_URL", "https://api.credexai.live")
CREDEXAI_API_KEY = os.getenv("CREDEXAI_API_KEY", "")
XRPL_NODE_URL = os.getenv("XRPL_NODE_URL", "https://s1.ripple.com:51234")
XRPL_WALLET_SEED = os.getenv("XRPL_WALLET_SEED", "")
PROVENANCE_SIGNING_KEY = os.getenv("PROVENANCE_SIGNING_KEY", "")

if not PROVENANCE_SIGNING_KEY:
    raise ValueError(
        "PROVENANCE_SIGNING_KEY environment variable is required. "
        "Generate one with: openssl rand -hex 32"
    )

# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="CredexAI DeFi Arbitrage Agent",
    description=(
        "Scans the XRPL DEX for arbitrage opportunities and verifies them "
        "through the CredexAI 5-verifier Consensus Verification API before execution."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Validate critical configuration at startup
if not CREDEXAI_API_KEY:
    import warnings
    warnings.warn(
        "CREDEXAI_API_KEY is not set. Verification calls will fail. "
        "Get your key at https://credexai.live/dashboard",
        stacklevel=2,
    )

# ---------------------------------------------------------------------------
# In-memory job storage (Demo mode: use Redis/PostgreSQL in production deployments)
# ---------------------------------------------------------------------------

jobs: dict = {}

# ---------------------------------------------------------------------------
# Enums & Schemas
# ---------------------------------------------------------------------------


class JobStatus(str, Enum):
    PENDING = "pending"
    SCANNING = "scanning"
    VERIFYING = "verifying"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"


class TradingPair(BaseModel):
    """A trading pair on the XRPL DEX."""

    base_currency: str = Field(..., min_length=3, max_length=40, description="Base currency code or hex")
    base_issuer: Optional[str] = Field(None, description="Issuer address for non-XRP base")
    quote_currency: str = Field(..., min_length=3, max_length=40, description="Quote currency code or hex")
    quote_issuer: Optional[str] = Field(None, description="Issuer address for non-XRP quote")


class ArbitrageScanRequest(BaseModel):
    """Request to scan for arbitrage opportunities across XRPL DEX pairs."""

    trading_pairs: list[TradingPair] = Field(
        ..., min_length=2, max_length=20, description="Trading pairs to scan for arbitrage"
    )
    min_profit_bps: int = Field(
        default=50, ge=1, le=10000, description="Minimum profit threshold in basis points"
    )
    max_slippage_bps: int = Field(
        default=100, ge=1, le=5000, description="Maximum acceptable slippage in basis points"
    )
    auto_execute: bool = Field(
        default=False, description="Whether to auto-execute verified opportunities"
    )


class ArbitrageOpportunity(BaseModel):
    """A detected arbitrage opportunity."""

    opportunity_id: str
    path: list[str]
    estimated_profit_bps: int
    estimated_profit_xrp: float
    verification_status: str
    verification_tx_hash: str
    confidence_score: Optional[float] = None


class ArbitrageScanResponse(BaseModel):
    """Response for an arbitrage scan job."""

    job_id: str
    status: JobStatus
    submitted_at: str
    completed_at: Optional[str] = None
    opportunities: list[ArbitrageOpportunity] = []
    total_credx_spent: int = 0
    transaction_hashes: list[str] = []
    provenance_certificate: Optional[dict] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# XRPL Helpers
# ---------------------------------------------------------------------------


def generate_xrpl_tx_hash(memo: str) -> str:
    """
    Generate an XRPL transaction hash.

    Demo mode: When XRPL_WALLET_SEED is not configured, returns an obviously
    fake hash prefixed with SIM_NO_XRPL_WALLET_ to indicate simulation mode.
    """
    if not XRPL_WALLET_SEED:
        short_id = uuid.uuid4().hex[:8]
        return f"SIM_NO_XRPL_WALLET_{short_id}"
    # Demo mode: In a real deployment, this would sign and submit via xrpl-py
    tx_blob = hashlib.sha256(f"{memo}:{uuid.uuid4().hex}".encode()).hexdigest().upper()
    return tx_blob


async def fetch_order_book(pair: TradingPair) -> dict:
    """
    Fetch order book from XRPL node for a given trading pair.

    Demo mode: Returns simulated order book data. In a real deployment,
    this would query the XRPL node via the book_offers RPC method.
    """
    # Demo mode: Simulated order book response
    return {
        "pair": f"{pair.base_currency}/{pair.quote_currency}",
        "asks": [
            {"price": 1.0012, "amount": 10000},
            {"price": 1.0015, "amount": 5000},
        ],
        "bids": [
            {"price": 0.9988, "amount": 8000},
            {"price": 0.9985, "amount": 12000},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def detect_arbitrage_paths(order_books: list[dict], min_profit_bps: int) -> list[dict]:
    """
    Analyze order books to detect circular arbitrage paths.

    Demo mode: Returns simulated arbitrage opportunities for demonstration.
    In production, this would implement Bellman-Ford or similar graph algorithms
    to detect negative-weight cycles across the order book graph.
    """
    # Demo mode: Simulated opportunity detection
    opportunities = []
    if len(order_books) >= 2:
        opportunities.append({
            "path": [ob["pair"] for ob in order_books[:3]] + [order_books[0]["pair"]],
            "estimated_profit_bps": min_profit_bps + 25,
            "estimated_profit_xrp": 0.45,
        })
    if len(order_books) >= 3:
        opportunities.append({
            "path": [ob["pair"] for ob in order_books[1:4]] + [order_books[1]["pair"]],
            "estimated_profit_bps": min_profit_bps + 10,
            "estimated_profit_xrp": 0.22,
        })
    return opportunities


# ---------------------------------------------------------------------------
# CredexAI Consensus Verification (5 independent GPT-4.1-mini verifiers)
# ---------------------------------------------------------------------------


async def verify_opportunity(opportunity: dict) -> dict:
    """
    Submit an arbitrage opportunity to the CredexAI 5-verifier Consensus
    Verification API. Each verification uses 5 independent GPT-4.1-mini
    verifiers and costs 1 CREDX transaction.

    Returns verification result with consensus score and transaction hash.
    """
    verification_payload = {
        "claim": (
            f"Arbitrage opportunity exists on XRPL DEX path "
            f"{' -> '.join(opportunity['path'])} with estimated profit of "
            f"{opportunity['estimated_profit_bps']} basis points "
            f"({opportunity['estimated_profit_xrp']} XRP)"
        ),
        "context": {
            "domain": "defi_arbitrage",
            "dex": "xrpl",
            "path": opportunity["path"],
            "profit_bps": opportunity["estimated_profit_bps"],
        },
        "verification_type": "factual_consensus",
    }

    # Generate CREDX payment transaction for verification
    verification_tx_hash = generate_xrpl_tx_hash(
        f"credx_verification:{json.dumps(opportunity['path'])}"
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{CREDEXAI_API_URL}/v1/verify",
                json=verification_payload,
                headers={"Authorization": f"Bearer {CREDEXAI_API_KEY}"},
            )
            if response.status_code == 200:
                result = response.json()
                return {
                    "status": "verified" if result.get("consensus", False) else "FAILED",
                    "confidence_score": result.get("confidence_score", 0.0),
                    "verification_tx_hash": verification_tx_hash,
                    "verifier_count": 5,
                }
            else:
                return {
                    "status": "FAILED",
                    "confidence_score": 0.0,
                    "verification_tx_hash": verification_tx_hash,
                    "error": f"API returned {response.status_code}",
                }
    except Exception as e:
        return {
            "status": "FAILED",
            "confidence_score": 0.0,
            "verification_tx_hash": verification_tx_hash,
            "error": str(e),
        }


# ---------------------------------------------------------------------------
# Provenance Certificate
# ---------------------------------------------------------------------------


def generate_provenance_certificate(job_id: str, opportunities: list, tx_hashes: list) -> dict:
    """Generate a signed provenance certificate for the arbitrage scan."""
    certificate_data = {
        "certificate_id": f"prov-arb-{uuid.uuid4().hex[:12]}",
        "job_id": job_id,
        "agent": "defi_arbitrage_agent",
        "platform": "credexai.live",
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "opportunities_scanned": len(opportunities),
        "verification_method": "5-verifier consensus (5 independent GPT-4.1-mini verifiers)",
        "transaction_hashes": tx_hashes,
    }
    # Sign the certificate
    payload_bytes = json.dumps(certificate_data, sort_keys=True).encode()
    signature = hashlib.sha256(
        payload_bytes + PROVENANCE_SIGNING_KEY.encode()
    ).hexdigest()
    certificate_data["signature"] = signature
    return certificate_data


# ---------------------------------------------------------------------------
# Background Pipeline
# ---------------------------------------------------------------------------


async def run_arbitrage_scan(job_id: str, request: ArbitrageScanRequest):
    """
    Async pipeline for arbitrage scanning:
    1. Fetch order books for all trading pairs
    2. Detect arbitrage paths
    3. Verify each opportunity via CredexAI 5-verifier consensus
    4. Optionally generate execution transactions
    5. Generate provenance certificate
    """
    job = jobs[job_id]
    all_tx_hashes: list[str] = []
    credx_spent = 0

    try:
        # Phase 1: Scan order books
        job["status"] = JobStatus.SCANNING
        order_books = []
        for pair in request.trading_pairs:
            ob = await fetch_order_book(pair)
            order_books.append(ob)

        # Phase 2: Detect arbitrage paths
        raw_opportunities = detect_arbitrage_paths(order_books, request.min_profit_bps)

        if not raw_opportunities:
            job["status"] = JobStatus.COMPLETED
            job["completed_at"] = datetime.now(timezone.utc).isoformat()
            job["opportunities"] = []
            job["provenance_certificate"] = generate_provenance_certificate(
                job_id, [], all_tx_hashes
            )
            return

        # Phase 3: Verify each opportunity (1 CREDX per verification)
        job["status"] = JobStatus.VERIFYING
        verified_opportunities = []

        for opp in raw_opportunities:
            verification_result = await verify_opportunity(opp)
            credx_spent += 1
            all_tx_hashes.append(verification_result["verification_tx_hash"])

            verified_opp = ArbitrageOpportunity(
                opportunity_id=f"opp-{uuid.uuid4().hex[:8]}",
                path=opp["path"],
                estimated_profit_bps=opp["estimated_profit_bps"],
                estimated_profit_xrp=opp["estimated_profit_xrp"],
                verification_status=verification_result["status"],
                verification_tx_hash=verification_result["verification_tx_hash"],
                confidence_score=verification_result.get("confidence_score"),
            )
            verified_opportunities.append(verified_opp)

        # Phase 4: Execute verified opportunities (if auto_execute is enabled)
        if request.auto_execute:
            job["status"] = JobStatus.EXECUTING
            for opp in verified_opportunities:
                if opp.verification_status == "verified":
                    exec_tx_hash = generate_xrpl_tx_hash(
                        f"arb_execute:{opp.opportunity_id}"
                    )
                    all_tx_hashes.append(exec_tx_hash)

        # Phase 5: Generate provenance certificate
        job["status"] = JobStatus.COMPLETED
        job["completed_at"] = datetime.now(timezone.utc).isoformat()
        job["opportunities"] = [o.model_dump() for o in verified_opportunities]
        job["total_credx_spent"] = credx_spent
        job["transaction_hashes"] = all_tx_hashes
        job["provenance_certificate"] = generate_provenance_certificate(
            job_id, verified_opportunities, all_tx_hashes
        )

    except Exception as e:
        job["status"] = JobStatus.FAILED
        job["error"] = str(e)
        job["completed_at"] = datetime.now(timezone.utc).isoformat()
        job["transaction_hashes"] = all_tx_hashes


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------


@app.post("/scan", response_model=dict, status_code=202)
async def submit_arbitrage_scan(
    request: ArbitrageScanRequest, background_tasks: BackgroundTasks
):
    """
    Submit an arbitrage scan job. The scan runs asynchronously — poll the
    /scan/{job_id} endpoint for results.

    Each detected opportunity is verified through the CredexAI 5-verifier
    Consensus Verification API (1 CREDX per verification).
    """
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "job_id": job_id,
        "status": JobStatus.PENDING,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "opportunities": [],
        "total_credx_spent": 0,
        "transaction_hashes": [],
        "provenance_certificate": None,
        "error": None,
    }
    background_tasks.add_task(run_arbitrage_scan, job_id, request)
    return {"job_id": job_id, "status": "pending", "poll_url": f"/scan/{job_id}"}


@app.get("/scan/{job_id}", response_model=ArbitrageScanResponse)
async def get_scan_result(job_id: str):
    """Retrieve the status and results of an arbitrage scan job."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return ArbitrageScanResponse(**jobs[job_id])


@app.get("/health")
async def health_check():
    """Health check endpoint for container orchestration."""
    return {
        "status": "healthy",
        "agent": "defi_arbitrage_agent",
        "version": "1.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/")
async def root():
    """Agent information and capabilities."""
    return {
        "agent": "CredexAI DeFi Arbitrage Agent",
        "version": "1.0.0",
        "platform": "credexai.live",
        "description": (
            "Scans the XRPL DEX for arbitrage opportunities and verifies them "
            "through the CredexAI 5-verifier Consensus Verification API."
        ),
        "endpoints": {
            "POST /scan": "Submit arbitrage scan job",
            "GET /scan/{job_id}": "Get scan results",
            "GET /health": "Health check",
        },
        "verification": "5 independent GPT-4.1-mini verifiers per claim",
        "cost": "1 CREDX per opportunity verification",
    }
