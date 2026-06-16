// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface INuclearRegistryForPremium {
    function plantExists(bytes32 plantId) external view returns (bool);
    function operatorOf(bytes32 plantId) external view returns (address);
    function receivePremium(bytes32 plantId) external payable;
}

contract NuclearPremiumCalculator {
    struct PremiumProfile {
        uint256 basePremium;
        uint256 currentPremium;
        uint256 totalRiskScore;
        uint256 reportCount;
        uint256 lastRiskUpdated;
        uint256 lastPremiumFinalizedAt;
        uint256 coverageExpiresAt;
        uint256 latestRiskScore;
        bool enabled;
    }

    mapping(bytes32 => PremiumProfile) public premiumProfiles;

    uint256 public constant SCALE_FACTOR = 100;
    uint256 public constant RISK_MULTIPLIER = 2;
    uint256 public constant POLICY_TERM = 30 days;
    uint256 public constant PREMIUM_PERIOD = 30 days;

    address public regulatoryAdmin;
    address public oracleNode;
    INuclearRegistryForPremium public immutable registry;

    event PolicyInitialized(bytes32 indexed plantId, uint256 basePremium);
    event PolicyRenewed(
        bytes32 indexed plantId,
        address indexed payer,
        uint256 amount,
        uint256 coverageExpiresAt
    );
    event PolicyEnabledChanged(bytes32 indexed plantId, bool enabled);
    event OperationalRiskLogged(
        bytes32 indexed plantId,
        uint256 riskScore,
        bytes32 indexed observationHash,
        bytes32 indexed modelVersionHash,
        uint256 timestamp
    );
    event PremiumCalculated(
        bytes32 indexed plantId,
        uint256 averageRiskScore,
        uint256 finalPremium,
        uint256 timestamp
    );
    event OracleChanged(address indexed oracleNode);

    error Unauthorized();
    error InvalidPlant();

    modifier onlyAdmin() {
        if (msg.sender != regulatoryAdmin) revert Unauthorized();
        _;
    }

    modifier onlyOracle() {
        if (msg.sender != oracleNode) revert Unauthorized();
        _;
    }

    modifier onlyAdminOrOracle() {
        if (msg.sender != regulatoryAdmin && msg.sender != oracleNode) revert Unauthorized();
        _;
    }

    constructor(address registryAddress, address oracleAddress) {
        require(registryAddress != address(0), "Registry address is required");
        require(oracleAddress != address(0), "Oracle address is required");
        regulatoryAdmin = msg.sender;
        registry = INuclearRegistryForPremium(registryAddress);
        oracleNode = oracleAddress;
    }

    function setOracleNode(address oracleAddress) external onlyAdmin {
        require(oracleAddress != address(0), "Oracle address is required");
        oracleNode = oracleAddress;
        emit OracleChanged(oracleAddress);
    }

    function initializePolicy(bytes32 plantId, uint256 basePremium) external onlyAdmin {
        if (!registry.plantExists(plantId)) revert InvalidPlant();
        require(premiumProfiles[plantId].basePremium == 0, "Policy already initialized");
        require(basePremium > 0, "Base premium must be greater than zero");

        premiumProfiles[plantId] = PremiumProfile({
            basePremium: basePremium,
            currentPremium: basePremium,
            totalRiskScore: 0,
            reportCount: 0,
            lastRiskUpdated: 0,
            lastPremiumFinalizedAt: block.timestamp,
            coverageExpiresAt: 0,
            latestRiskScore: 0,
            enabled: true
        });
        emit PolicyInitialized(plantId, basePremium);
    }

    function renewPolicy(bytes32 plantId) external payable {
        PremiumProfile storage profile = premiumProfiles[plantId];
        require(profile.basePremium > 0, "Policy is not initialized");
        require(profile.enabled, "Policy is disabled");
        address operatorAddress = registry.operatorOf(plantId);
        if (msg.sender != operatorAddress && msg.sender != regulatoryAdmin) revert Unauthorized();
        require(msg.value >= profile.currentPremium, "Premium payment is insufficient");

        uint256 coverageStart = profile.coverageExpiresAt > block.timestamp
            ? profile.coverageExpiresAt
            : block.timestamp;
        profile.coverageExpiresAt = coverageStart + POLICY_TERM;
        registry.receivePremium{value: msg.value}(plantId);
        emit PolicyRenewed(plantId, msg.sender, msg.value, profile.coverageExpiresAt);
    }

    function setPolicyEnabled(bytes32 plantId, bool enabled) external onlyAdmin {
        require(premiumProfiles[plantId].basePremium > 0, "Policy is not initialized");
        premiumProfiles[plantId].enabled = enabled;
        emit PolicyEnabledChanged(plantId, enabled);
    }

    function logOperationalRisk(
        bytes32 plantId,
        uint256 riskScore,
        bytes32 observationHash,
        bytes32 modelVersionHash
    ) external onlyOracle {
        if (!registry.plantExists(plantId)) revert InvalidPlant();
        PremiumProfile storage profile = premiumProfiles[plantId];
        require(profile.basePremium > 0, "Policy is not initialized");
        require(riskScore <= 100, "Risk score out of bounds");
        require(observationHash != bytes32(0), "Observation hash is required");
        require(modelVersionHash != bytes32(0), "Model version hash is required");

        profile.totalRiskScore += riskScore;
        profile.reportCount += 1;
        profile.latestRiskScore = riskScore;
        profile.lastRiskUpdated = block.timestamp;

        emit OperationalRiskLogged(
            plantId,
            riskScore,
            observationHash,
            modelVersionHash,
            block.timestamp
        );
    }

    function finalizeMonthlyPremium(bytes32 plantId) external onlyAdminOrOracle {
        PremiumProfile storage profile = premiumProfiles[plantId];
        require(profile.basePremium > 0, "Policy is not initialized");
        require(profile.reportCount > 0, "No operational risk reports");
        require(
            block.timestamp >= profile.lastPremiumFinalizedAt + PREMIUM_PERIOD,
            "Premium period has not elapsed"
        );

        uint256 averageRisk = profile.totalRiskScore / profile.reportCount;
        uint256 riskIncrease =
            (profile.basePremium * averageRisk * RISK_MULTIPLIER) /
            SCALE_FACTOR;
        profile.currentPremium = profile.basePremium + riskIncrease;
        profile.totalRiskScore = 0;
        profile.reportCount = 0;
        profile.lastPremiumFinalizedAt = block.timestamp;

        emit PremiumCalculated(
            plantId,
            averageRisk,
            profile.currentPremium,
            block.timestamp
        );
    }

    function isPolicyActive(bytes32 plantId) public view returns (bool) {
        PremiumProfile storage profile = premiumProfiles[plantId];
        return
            profile.basePremium > 0 &&
            profile.enabled &&
            profile.coverageExpiresAt >= block.timestamp;
    }

    function policyStatus(bytes32 plantId)
        external
        view
        returns (
            uint256 currentPremium,
            uint256 coverageExpiresAt,
            bool active,
            uint256 latestRiskScore,
            uint256 lastRiskUpdated
        )
    {
        PremiumProfile storage profile = premiumProfiles[plantId];
        return (
            profile.currentPremium,
            profile.coverageExpiresAt,
            isPolicyActive(plantId),
            profile.latestRiskScore,
            profile.lastRiskUpdated
        );
    }
}
