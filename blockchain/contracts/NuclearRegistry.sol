// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

contract NuclearRegistry {
    struct Operator {
        string name;
        bool isAuthorized;
        uint256 registeredPlants;
    }

    struct NuclearPlant {
        bytes32 plantId;
        address operator;
        string location;
        uint256 capacityMW;
        bool isActive;
        uint256 registeredAt;
    }

    mapping(address => Operator) public operators;
    mapping(bytes32 => NuclearPlant) public nuclearPlants;
    mapping(address => uint256) public poolContributions;
    mapping(bytes32 => uint256) public plantPremiumContributions;
    bytes32[] private registeredPlantIds;

    uint256 public totalPoolLiquidity;
    uint256 public operatorCount;
    uint256 public plantCount;

    address public regulatoryAdmin;
    address public premiumCalculator;
    address public claimSettlement;

    bool private disbursementLocked;

    event OperatorRegistered(address indexed operator, string name);
    event OperatorAuthorizationChanged(address indexed operator, bool authorized);
    event PlantOnboarded(
        bytes32 indexed plantId,
        address indexed operator,
        string location,
        uint256 capacityMW
    );
    event PlantOperationalStateChanged(bytes32 indexed plantId, bool isActive);
    event IntegrationAddressChanged(bytes32 indexed component, address indexed componentAddress);
    event PoolCapitalDeposited(address indexed contributor, uint256 amount);
    event PremiumDeposited(bytes32 indexed plantId, uint256 amount);
    event ClaimDisbursed(
        bytes32 indexed claimId,
        address indexed victimFund,
        uint256 amount
    );

    error Unauthorized();
    error InvalidAddress();
    error InvalidPlant();
    error InsufficientPoolLiquidity();
    error TransferFailed();
    error ReentrantCall();

    modifier onlyAdmin() {
        if (msg.sender != regulatoryAdmin) revert Unauthorized();
        _;
    }

    modifier onlyPremiumCalculator() {
        if (msg.sender != premiumCalculator) revert Unauthorized();
        _;
    }

    modifier onlyClaimSettlement() {
        if (msg.sender != claimSettlement) revert Unauthorized();
        _;
    }

    modifier nonReentrantDisbursement() {
        if (disbursementLocked) revert ReentrantCall();
        disbursementLocked = true;
        _;
        disbursementLocked = false;
    }

    constructor() {
        regulatoryAdmin = msg.sender;
    }

    function setPremiumCalculator(address componentAddress) external onlyAdmin {
        if (componentAddress == address(0)) revert InvalidAddress();
        premiumCalculator = componentAddress;
        emit IntegrationAddressChanged(keccak256("PREMIUM_CALCULATOR"), componentAddress);
    }

    function setClaimSettlement(address componentAddress) external onlyAdmin {
        if (componentAddress == address(0)) revert InvalidAddress();
        claimSettlement = componentAddress;
        emit IntegrationAddressChanged(keccak256("CLAIM_SETTLEMENT"), componentAddress);
    }

    function registerOperator(address operatorAddress, string calldata name) external onlyAdmin {
        if (operatorAddress == address(0)) revert InvalidAddress();
        require(!operators[operatorAddress].isAuthorized, "Operator already authorized");
        require(bytes(name).length > 0, "Operator name cannot be empty");

        operators[operatorAddress] = Operator({
            name: name,
            isAuthorized: true,
            registeredPlants: 0
        });
        operatorCount += 1;
        emit OperatorRegistered(operatorAddress, name);
    }

    function setOperatorAuthorization(address operatorAddress, bool authorized) external onlyAdmin {
        require(bytes(operators[operatorAddress].name).length > 0, "Operator is not registered");
        operators[operatorAddress].isAuthorized = authorized;
        emit OperatorAuthorizationChanged(operatorAddress, authorized);
    }

    function onboardPlant(
        bytes32 plantId,
        address operatorAddress,
        string calldata location,
        uint256 capacityMW
    ) external onlyAdmin {
        if (plantId == bytes32(0)) revert InvalidPlant();
        require(operators[operatorAddress].isAuthorized, "Operator must be authorized");
        require(nuclearPlants[plantId].plantId == bytes32(0), "Plant already registered");
        require(bytes(location).length > 0, "Location cannot be empty");
        require(capacityMW > 0, "Capacity must be greater than zero");

        nuclearPlants[plantId] = NuclearPlant({
            plantId: plantId,
            operator: operatorAddress,
            location: location,
            capacityMW: capacityMW,
            isActive: true,
            registeredAt: block.timestamp
        });
        operators[operatorAddress].registeredPlants += 1;
        registeredPlantIds.push(plantId);
        plantCount += 1;
        emit PlantOnboarded(plantId, operatorAddress, location, capacityMW);
    }

    function setPlantOperationalState(bytes32 plantId, bool isActive) external onlyAdmin {
        if (!plantExists(plantId)) revert InvalidPlant();
        nuclearPlants[plantId].isActive = isActive;
        emit PlantOperationalStateChanged(plantId, isActive);
    }

    function plantExists(bytes32 plantId) public view returns (bool) {
        return plantId != bytes32(0) && nuclearPlants[plantId].plantId == plantId;
    }

    function isPlantActive(bytes32 plantId) external view returns (bool) {
        return plantExists(plantId) && nuclearPlants[plantId].isActive;
    }

    function operatorOf(bytes32 plantId) external view returns (address) {
        if (!plantExists(plantId)) revert InvalidPlant();
        return nuclearPlants[plantId].operator;
    }

    function getPlantIds() external view returns (bytes32[] memory) {
        return registeredPlantIds;
    }

    function depositPoolCapital() external payable {
        require(msg.value > 0, "Deposit must be greater than zero");
        poolContributions[msg.sender] += msg.value;
        totalPoolLiquidity += msg.value;
        emit PoolCapitalDeposited(msg.sender, msg.value);
    }

    function receivePremium(bytes32 plantId) external payable onlyPremiumCalculator {
        if (!plantExists(plantId)) revert InvalidPlant();
        require(msg.value > 0, "Premium must be greater than zero");
        plantPremiumContributions[plantId] += msg.value;
        totalPoolLiquidity += msg.value;
        emit PremiumDeposited(plantId, msg.value);
    }

    function disburseClaim(
        bytes32 claimId,
        address payable victimFund,
        uint256 amount
    ) external onlyClaimSettlement nonReentrantDisbursement {
        if (victimFund == address(0)) revert InvalidAddress();
        if (amount == 0 || amount > totalPoolLiquidity || amount > address(this).balance) {
            revert InsufficientPoolLiquidity();
        }

        totalPoolLiquidity -= amount;
        (bool sent, ) = victimFund.call{value: amount}("");
        if (!sent) revert TransferFailed();
        emit ClaimDisbursed(claimId, victimFund, amount);
    }

    receive() external payable {
        require(msg.value > 0, "Deposit must be greater than zero");
        poolContributions[msg.sender] += msg.value;
        totalPoolLiquidity += msg.value;
        emit PoolCapitalDeposited(msg.sender, msg.value);
    }
}
