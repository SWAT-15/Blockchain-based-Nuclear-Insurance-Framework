"""Environment-backed service configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    model_path: Path
    rpc_url: str
    deployment_path: Path
    admin_private_key: str | None
    oracle_private_key: str | None
    commissioner_private_key: str | None
    operator_private_key: str | None
    insurer_private_key: str | None
    api_key: str | None
    transaction_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model_path=Path(
                os.getenv(
                    "MODEL_PATH",
                    PROJECT_ROOT / "artifacts" / "pctrans_detector.joblib",
                )
            ).resolve(),
            rpc_url=os.getenv("RPC_URL", "http://127.0.0.1:8545"),
            deployment_path=Path(
                os.getenv(
                    "DEPLOYMENT_PATH",
                    PROJECT_ROOT / "blockchain" / "deployments" / "localhost.json",
                )
            ).resolve(),
            admin_private_key=os.getenv("ADMIN_PRIVATE_KEY", "").strip(),
            oracle_private_key=os.getenv("ORACLE_PRIVATE_KEY", "").strip(),
            commissioner_private_key=os.getenv("COMMISSIONER_PRIVATE_KEY", "").strip(),
            operator_private_key=os.getenv("OPERATOR_PRIVATE_KEY", "").strip(),
            insurer_private_key=os.getenv("INSURER_PRIVATE_KEY", "").strip(),
            api_key=os.getenv("NUCLEAR_API_KEY", "").strip(),
            transaction_timeout_seconds=int(
                os.getenv("TRANSACTION_TIMEOUT_SECONDS", "120")
            ),
        )
