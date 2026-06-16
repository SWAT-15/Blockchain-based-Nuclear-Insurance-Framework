from types import SimpleNamespace

import pytest

from nuclear_insurance.blockchain import (
    PREMIUM_PERIOD_SECONDS,
    BlockchainClient,
)


class FakeEth:
    @staticmethod
    def get_block(_block_name):
        return {"timestamp": 4_000_000}


def test_deployment_validation_rejects_empty_contract_addresses() -> None:
    client = BlockchainClient.__new__(BlockchainClient)
    client.web3 = SimpleNamespace(
        eth=SimpleNamespace(get_code=lambda _address: b"")
    )
    client.contracts = {
        "NuclearRegistry": SimpleNamespace(address="0x1"),
    }

    with pytest.raises(RuntimeError, match="deploy:local"):
        client.validate_deployment()


def test_maintenance_sweep_finalizes_only_due_premiums() -> None:
    client = BlockchainClient.__new__(BlockchainClient)
    client.web3 = SimpleNamespace(eth=FakeEth())
    client.validate_deployment = lambda: None
    client.list_plant_ids = lambda: ["due", "not-due"]
    client.get_policy = lambda plant_id: {
            "report_count": 3,
            "last_premium_finalized_at": (
                4_000_000 - PREMIUM_PERIOD_SECONDS
                if plant_id == "due"
                else 4_000_000
            ),
    }
    client.finalize_premium = lambda plant_id: {"finalized": plant_id}
    client.check_compliance = lambda plant_id: {"audited": plant_id}

    results = client.run_maintenance_sweep()

    assert results[0]["premium_finalization"] == {"finalized": "due"}
    assert results[1]["premium_finalization"] is None
    assert all(result["compliance"] for result in results)
