"""Periodic premium-finalization and compliance heartbeat worker."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime

from .blockchain import BlockchainClient
from .config import Settings


def run() -> None:
    interval_seconds = int(os.getenv("COMPLIANCE_INTERVAL_SECONDS", "3600"))
    if interval_seconds <= 0:
        raise ValueError("COMPLIANCE_INTERVAL_SECONDS must be positive.")

    client = BlockchainClient(Settings.from_env())
    print(
        "Maintenance worker started "
        f"(interval={interval_seconds}s, chain_id={client.web3.eth.chain_id})"
    )
    while True:
        started_at = datetime.now(UTC).isoformat()
        try:
            results = client.run_maintenance_sweep()
            finalized = sum(
                result["premium_finalization"] is not None for result in results
            )
            print(
                f"{started_at} audited {len(results)} registered plants; "
                f"finalized {finalized} due premiums"
            )
        except Exception as error:
            print(f"{started_at} maintenance sweep failed: {error}")
        time.sleep(interval_seconds)


if __name__ == "__main__":
    run()
