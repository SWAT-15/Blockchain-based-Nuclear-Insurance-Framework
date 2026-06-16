"""Web3 bindings for the integrated smart-contract suite."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Lock
from typing import Any

from web3 import Web3
from web3.contract.contract import Contract, ContractFunction

from .config import PROJECT_ROOT, Settings


CONTRACT_FILES = {
    "NuclearRegistry": "NuclearRegistry.sol",
    "NuclearPremiumCalculator": "NuclearPremiumCalculator.sol",
    "NuclearComplianceAuditor": "NuclearComplianceAuditor.sol",
    "NuclearClaimSettlement": "NuclearClaimSettlement.sol",
}
PREMIUM_PERIOD_SECONDS = 30 * 24 * 60 * 60


def bytes32_id(value: str) -> bytes:
    if value.startswith("0x") and len(value) == 66:
        return bytes.fromhex(value[2:])
    return Web3.keccak(text=value)


def bytes32_hash(value: str) -> bytes:
    if value.startswith("0x") and len(value) == 66:
        return bytes.fromhex(value[2:])
    return hashlib.sha256(value.encode("utf-8")).digest()


class BlockchainClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.web3 = Web3(Web3.HTTPProvider(settings.rpc_url))
        if not self.web3.is_connected():
            raise ConnectionError(f"Cannot connect to blockchain RPC at {settings.rpc_url}")

        deployment = json.loads(settings.deployment_path.read_text(encoding="utf-8"))
        self.deployment = deployment
        deployed_chain_id = int(deployment["chainId"])
        if self.web3.eth.chain_id != deployed_chain_id:
            raise ValueError(
                f"RPC chain ID {self.web3.eth.chain_id} does not match "
                f"deployment chain ID {deployed_chain_id}."
            )

        self.contracts = {
            name: self._load_contract(name, details["address"])
            for name, details in deployment["contracts"].items()
        }
        self.validate_deployment()
        self.transaction_lock = Lock()

    def _load_contract(self, name: str, address: str) -> Contract:
        artifact_path = (
            PROJECT_ROOT
            / "blockchain"
            / "artifacts"
            / "contracts"
            / CONTRACT_FILES[name]
            / f"{name}.json"
        )
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        return self.web3.eth.contract(
            address=Web3.to_checksum_address(address),
            abi=artifact["abi"],
        )

    def validate_deployment(self) -> None:
        missing = [
            name
            for name, contract in self.contracts.items()
            if len(self.web3.eth.get_code(contract.address)) == 0
        ]
        if missing:
            names = ", ".join(missing)
            raise RuntimeError(
                "No contract bytecode exists at the configured deployment "
                f"addresses for: {names}. Restarting Hardhat clears its chain "
                "state; run `cmd /c npm run deploy:local` and restart the API."
            )

    @staticmethod
    def _require_key(private_key: str | None, role: str) -> str:
        if not private_key:
            raise ValueError(f"{role} private key is not configured.")
        return private_key

    def _send(
        self,
        function: ContractFunction,
        private_key: str | None,
        role: str,
        value: int = 0,
    ) -> dict[str, Any]:
        self.validate_deployment()
        key = self._require_key(private_key, role)
        account = self.web3.eth.account.from_key(key)
        with self.transaction_lock:
            transaction = function.build_transaction(
                {
                    "from": account.address,
                    "value": value,
                    "nonce": self.web3.eth.get_transaction_count(
                        account.address, "pending"
                    ),
                    "chainId": self.web3.eth.chain_id,
                    "gasPrice": self.web3.eth.gas_price,
                }
            )
            estimated_gas = self.web3.eth.estimate_gas(transaction)
            transaction["gas"] = max(21_000, estimated_gas * 12 // 10)
            signed = self.web3.eth.account.sign_transaction(transaction, key)
            tx_hash = self.web3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = self.web3.eth.wait_for_transaction_receipt(
                tx_hash,
                timeout=self.settings.transaction_timeout_seconds,
            )
        if receipt.status != 1:
            raise RuntimeError(f"Transaction reverted: {tx_hash.hex()}")
        return {
            "transaction_hash": tx_hash.hex(),
            "block_number": receipt.blockNumber,
            "gas_used": receipt.gasUsed,
        }

    def health(self) -> dict[str, Any]:
        self.validate_deployment()
        return {
            "connected": self.web3.is_connected(),
            "chain_id": self.web3.eth.chain_id,
            "latest_block": self.web3.eth.block_number,
            "deployment_path": str(self.settings.deployment_path),
        }

    def register_operator(self, address: str, name: str) -> dict[str, Any]:
        function = self.contracts["NuclearRegistry"].functions.registerOperator(
            Web3.to_checksum_address(address), name
        )
        return self._send(function, self.settings.admin_private_key, "admin")

    def onboard_plant(
        self,
        plant_id: str,
        operator_address: str,
        location: str,
        capacity_mw: int,
    ) -> dict[str, Any]:
        function = self.contracts["NuclearRegistry"].functions.onboardPlant(
            bytes32_id(plant_id),
            Web3.to_checksum_address(operator_address),
            location,
            capacity_mw,
        )
        return self._send(function, self.settings.admin_private_key, "admin")

    def set_plant_state(self, plant_id: str, active: bool) -> dict[str, Any]:
        function = self.contracts[
            "NuclearRegistry"
        ].functions.setPlantOperationalState(bytes32_id(plant_id), active)
        return self._send(function, self.settings.admin_private_key, "admin")

    def initialize_policy(self, plant_id: str, base_premium_wei: int) -> dict[str, Any]:
        function = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.initializePolicy(bytes32_id(plant_id), base_premium_wei)
        return self._send(function, self.settings.admin_private_key, "admin")

    def renew_policy(self, plant_id: str, amount_wei: int | None = None) -> dict[str, Any]:
        if amount_wei is None:
            amount_wei = int(self.get_policy(plant_id)["current_premium"])
        function = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.renewPolicy(bytes32_id(plant_id))
        return self._send(
            function,
            self.settings.operator_private_key,
            "operator",
            value=amount_wei,
        )

    def log_risk(
        self,
        plant_id: str,
        risk_score: int,
        observation_hash: str,
        model_version_hash: str,
    ) -> dict[str, Any]:
        function = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.logOperationalRisk(
            bytes32_id(plant_id),
            risk_score,
            bytes32_hash(observation_hash),
            bytes32_hash(model_version_hash),
        )
        return self._send(function, self.settings.oracle_private_key, "oracle")

    def finalize_premium(self, plant_id: str) -> dict[str, Any]:
        function = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.finalizeMonthlyPremium(bytes32_id(plant_id))
        private_key = self.settings.oracle_private_key or self.settings.admin_private_key
        role = "oracle or admin"
        return self._send(function, private_key, role)

    def check_compliance(self, plant_id: str) -> dict[str, Any]:
        function = self.contracts[
            "NuclearComplianceAuditor"
        ].functions.checkComplianceHeartbeat(bytes32_id(plant_id))
        return self._send(function, self.settings.admin_private_key, "admin")

    def list_plant_ids(self) -> list[str]:
        values = self.contracts["NuclearRegistry"].functions.getPlantIds().call()
        return ["0x" + bytes(value).hex() for value in values]

    def run_compliance_sweep(self) -> list[dict[str, Any]]:
        results = []
        for plant_id in self.list_plant_ids():
            results.append(
                {
                    "plant_id": plant_id,
                    "transaction": self.check_compliance(plant_id),
                }
            )
        return results

    def run_maintenance_sweep(self) -> list[dict[str, Any]]:
        self.validate_deployment()
        chain_timestamp = int(
            self.web3.eth.get_block("latest")["timestamp"]
        )
        results = []
        for plant_id in self.list_plant_ids():
            policy = self.get_policy(plant_id)
            premium_transaction = None
            if (
                policy["report_count"] > 0
                and policy["last_premium_finalized_at"] > 0
                and chain_timestamp
                >= policy["last_premium_finalized_at"] + PREMIUM_PERIOD_SECONDS
            ):
                premium_transaction = self.finalize_premium(plant_id)
            results.append(
                {
                    "plant_id": plant_id,
                    "premium_finalization": premium_transaction,
                    "compliance": self.check_compliance(plant_id),
                }
            )
        return results

    def deposit_pool_capital(self, amount_wei: int) -> dict[str, Any]:
        function = self.contracts["NuclearRegistry"].functions.depositPoolCapital()
        return self._send(
            function,
            self.settings.insurer_private_key,
            "insurer",
            value=amount_wei,
        )

    def settle_claim(
        self,
        claim_id: str,
        plant_id: str,
        ipfs_cid: str,
        award_document_hash: str,
        victim_fund_address: str,
        payout_wei: int,
    ) -> dict[str, Any]:
        function = self.contracts[
            "NuclearClaimSettlement"
        ].functions.settleNuclearClaim(
            bytes32_id(claim_id),
            bytes32_id(plant_id),
            ipfs_cid,
            bytes32_hash(award_document_hash),
            Web3.to_checksum_address(victim_fund_address),
            payout_wei,
        )
        return self._send(
            function,
            self.settings.commissioner_private_key,
            "claims commissioner",
        )

    def get_plant(self, plant_id: str) -> dict[str, Any]:
        result = self.contracts["NuclearRegistry"].functions.nuclearPlants(
            bytes32_id(plant_id)
        ).call()
        return {
            "plant_id": "0x" + bytes(result[0]).hex(),
            "operator": result[1],
            "location": result[2],
            "capacity_mw": result[3],
            "is_active": result[4],
            "registered_at": result[5],
        }

    def get_policy(self, plant_id: str) -> dict[str, Any]:
        result = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.premiumProfiles(bytes32_id(plant_id)).call()
        active = self.contracts[
            "NuclearPremiumCalculator"
        ].functions.isPolicyActive(bytes32_id(plant_id)).call()
        return {
            "base_premium": result[0],
            "current_premium": result[1],
            "total_risk_score": result[2],
            "report_count": result[3],
            "last_risk_updated": result[4],
            "last_premium_finalized_at": result[5],
            "coverage_expires_at": result[6],
            "latest_risk_score": result[7],
            "enabled": result[8],
            "active": active,
        }

    def get_pool(self) -> dict[str, Any]:
        registry = self.contracts["NuclearRegistry"]
        return {
            "tracked_liquidity": registry.functions.totalPoolLiquidity().call(),
            "contract_balance": self.web3.eth.get_balance(registry.address),
        }

    def get_claim(self, claim_id: str) -> dict[str, Any]:
        result = self.contracts["NuclearClaimSettlement"].functions.claimRegistry(
            bytes32_id(claim_id)
        ).call()
        return {
            "plant_id": "0x" + bytes(result[0]).hex(),
            "ipfs_award_cid": result[1],
            "award_document_hash": "0x" + bytes(result[2]).hex(),
            "victim_fund_account": result[3],
            "payout_amount": result[4],
            "settled_at": result[5],
            "is_settled": result[6],
        }
