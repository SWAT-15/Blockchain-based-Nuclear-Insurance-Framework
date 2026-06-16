// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface INuclearRegistryForAudit {
    function plantExists(bytes32 plantId) external view returns (bool);
    function isPlantActive(bytes32 plantId) external view returns (bool);
}

interface INuclearPremiumForAudit {
    function policyStatus(bytes32 plantId)
        external
        view
        returns (
            uint256 currentPremium,
            uint256 coverageExpiresAt,
            bool active,
            uint256 latestRiskScore,
            uint256 lastRiskUpdated
        );
}

contract NuclearComplianceAuditor {
    INuclearRegistryForAudit public immutable registry;
    INuclearPremiumForAudit public immutable premiumCalculator;

    mapping(bytes32 => bool) public lastComplianceStatus;
    mapping(bytes32 => uint256) public lastAuditAt;

    event ComplianceChecked(
        bytes32 indexed plantId,
        bool compliant,
        uint256 coverageExpiresAt,
        string message
    );
    event ComplianceViolationAlert(
        bytes32 indexed plantId,
        uint256 expiredBySeconds,
        string message
    );

    error InvalidPlant();

    constructor(address registryAddress, address premiumCalculatorAddress) {
        require(registryAddress != address(0), "Registry address is required");
        require(premiumCalculatorAddress != address(0), "Premium address is required");
        registry = INuclearRegistryForAudit(registryAddress);
        premiumCalculator = INuclearPremiumForAudit(premiumCalculatorAddress);
    }

    function evaluateCompliance(bytes32 plantId)
        public
        view
        returns (bool compliant, uint256 coverageExpiresAt, string memory message)
    {
        if (!registry.plantExists(plantId)) revert InvalidPlant();
        if (!registry.isPlantActive(plantId)) {
            return (true, 0, "Plant is not operational");
        }

        bool policyActive;
        (, coverageExpiresAt, policyActive, , ) =
            premiumCalculator.policyStatus(plantId);
        if (!policyActive) {
            return (
                false,
                coverageExpiresAt,
                "Operational plant has expired, unpaid, or disabled insurance"
            );
        }
        return (true, coverageExpiresAt, "Operational plant has active insurance");
    }

    function checkComplianceHeartbeat(bytes32 plantId) external returns (bool) {
        (bool compliant, uint256 coverageExpiresAt, string memory message) =
            evaluateCompliance(plantId);
        lastComplianceStatus[plantId] = compliant;
        lastAuditAt[plantId] = block.timestamp;

        emit ComplianceChecked(plantId, compliant, coverageExpiresAt, message);
        if (!compliant) {
            uint256 expiredBySeconds = coverageExpiresAt > 0 && block.timestamp > coverageExpiresAt
                ? block.timestamp - coverageExpiresAt
                : 0;
            emit ComplianceViolationAlert(plantId, expiredBySeconds, message);
        }
        return compliant;
    }
}
