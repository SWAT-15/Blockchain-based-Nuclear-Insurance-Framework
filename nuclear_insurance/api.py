"""FastAPI service joining sensor inference and blockchain transactions."""

from __future__ import annotations

import secrets
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from pctrans_detector.runtime import load_detector

from .blockchain import BlockchainClient
from .config import Settings
from .risk import RiskEngine


class OperatorRequest(BaseModel):
    address: str
    name: str = Field(min_length=1)


class PlantRequest(BaseModel):
    plant_id: str
    operator_address: str
    location: str = Field(min_length=1)
    capacity_mw: int = Field(gt=0)


class PlantStateRequest(BaseModel):
    active: bool


class PolicyRequest(BaseModel):
    plant_id: str
    base_premium_wei: int = Field(gt=0)


class RenewalRequest(BaseModel):
    amount_wei: int | None = Field(default=None, gt=0)


class TelemetryRequest(BaseModel):
    plant_id: str
    sensors: dict[str, float]
    timestamp: float | None = None
    stream_id: str | None = None
    submit_on_chain: bool = True


class PoolDepositRequest(BaseModel):
    amount_wei: int = Field(gt=0)


class ClaimRequest(BaseModel):
    claim_id: str
    plant_id: str
    ipfs_award_cid: str = Field(min_length=1)
    award_document_hash: str
    victim_fund_address: str
    payout_wei: int = Field(gt=0)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    risk_engine = RiskEngine(load_detector(settings.model_path))
    app = FastAPI(
        title="Nuclear Insurance Orchestrator",
        version="1.0.0",
        description=(
            "Runs the PCTRAN detector off-chain and submits auditable risk scores "
            "to the integrated nuclear insurance smart contracts."
        ),
    )
    chain_holder: dict[str, BlockchainClient | Exception | None] = {"value": None}

    def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
        if settings.api_key and (
            x_api_key is None
            or not secrets.compare_digest(x_api_key, settings.api_key)
        ):
            raise HTTPException(status_code=401, detail="Invalid API key")

    def chain() -> BlockchainClient:
        current = chain_holder["value"]
        try:
            if current is None or isinstance(current, Exception):
                current = BlockchainClient(settings)
                chain_holder["value"] = current
            current.validate_deployment()
        except Exception as error:
            chain_holder["value"] = error
            raise HTTPException(
                status_code=503,
                detail=f"Blockchain integration unavailable: {error}",
            ) from error
        return current

    secured = [Depends(require_api_key)]

    @app.get("/health")
    def health() -> dict[str, Any]:
        blockchain_health: dict[str, Any]
        try:
            blockchain_health = chain().health()
        except HTTPException as error:
            blockchain_health = {"connected": False, "error": error.detail}
        return {
            "status": "ok" if blockchain_health.get("connected") else "degraded",
            "model_version": risk_engine.model_version,
            "model_type": type(risk_engine.detector.artifact["binary_model"]).__name__,
            "probability_scope": risk_engine.detector.artifact["probability_scope"],
            "required_sensors": list(risk_engine.detector.sensors),
            "blockchain": blockchain_health,
        }

    @app.post("/operators", dependencies=secured)
    def register_operator(request: OperatorRequest) -> dict[str, Any]:
        return chain().register_operator(request.address, request.name)

    @app.post("/plants", dependencies=secured)
    def onboard_plant(request: PlantRequest) -> dict[str, Any]:
        return chain().onboard_plant(
            request.plant_id,
            request.operator_address,
            request.location,
            request.capacity_mw,
        )

    @app.patch("/plants/{plant_id}/state", dependencies=secured)
    def set_plant_state(
        plant_id: str, request: PlantStateRequest
    ) -> dict[str, Any]:
        return chain().set_plant_state(plant_id, request.active)

    @app.get("/plants/{plant_id}")
    def get_plant(plant_id: str) -> dict[str, Any]:
        return chain().get_plant(plant_id)

    @app.get("/plants")
    def list_plants() -> dict[str, Any]:
        return {"plant_ids": chain().list_plant_ids()}

    @app.post("/policies", dependencies=secured)
    def initialize_policy(request: PolicyRequest) -> dict[str, Any]:
        return chain().initialize_policy(
            request.plant_id, request.base_premium_wei
        )

    @app.post("/policies/{plant_id}/renew", dependencies=secured)
    def renew_policy(
        plant_id: str, request: RenewalRequest
    ) -> dict[str, Any]:
        return chain().renew_policy(plant_id, request.amount_wei)

    @app.post("/policies/{plant_id}/finalize", dependencies=secured)
    def finalize_premium(plant_id: str) -> dict[str, Any]:
        return chain().finalize_premium(plant_id)

    @app.get("/policies/{plant_id}")
    def get_policy(plant_id: str) -> dict[str, Any]:
        return chain().get_policy(plant_id)

    @app.post("/telemetry", dependencies=secured)
    def submit_telemetry(request: TelemetryRequest) -> dict[str, Any]:
        assessment = risk_engine.assess(
            plant_id=request.plant_id,
            sensors=request.sensors,
            timestamp=request.timestamp,
            stream_id=request.stream_id,
        )
        transaction = None
        if request.submit_on_chain and assessment["eligible_for_chain"]:
            transaction = chain().log_risk(
                request.plant_id,
                assessment["risk_score"],
                assessment["observation_hash"],
                assessment["model_version_hash"],
            )
        return {
            **assessment,
            "submitted_on_chain": transaction is not None,
            "transaction": transaction,
        }

    @app.post("/streams/{stream_id}/reset", dependencies=secured)
    def reset_stream(stream_id: str) -> dict[str, Any]:
        return risk_engine.reset(stream_id)

    @app.post("/compliance/{plant_id}/check", dependencies=secured)
    def check_compliance(plant_id: str) -> dict[str, Any]:
        return chain().check_compliance(plant_id)

    @app.post("/compliance/sweep", dependencies=secured)
    def sweep_compliance() -> dict[str, Any]:
        results = chain().run_compliance_sweep()
        return {"plant_count": len(results), "results": results}

    @app.post("/maintenance/sweep", dependencies=secured)
    def sweep_maintenance() -> dict[str, Any]:
        results = chain().run_maintenance_sweep()
        return {"plant_count": len(results), "results": results}

    @app.get("/pool")
    def get_pool() -> dict[str, Any]:
        return chain().get_pool()

    @app.post("/pool/deposit", dependencies=secured)
    def deposit_pool(request: PoolDepositRequest) -> dict[str, Any]:
        return chain().deposit_pool_capital(request.amount_wei)

    @app.post("/claims", dependencies=secured)
    def settle_claim(request: ClaimRequest) -> dict[str, Any]:
        return chain().settle_claim(
            request.claim_id,
            request.plant_id,
            request.ipfs_award_cid,
            request.award_document_hash,
            request.victim_fund_address,
            request.payout_wei,
        )

    @app.get("/claims/{claim_id}")
    def get_claim(claim_id: str) -> dict[str, Any]:
        return chain().get_claim(claim_id)

    return app


app = create_app()


def main() -> None:
    uvicorn.run(
        "nuclear_insurance.api:app",
        host="127.0.0.1",
        port=8080,
        reload=False,
    )


if __name__ == "__main__":
    main()
