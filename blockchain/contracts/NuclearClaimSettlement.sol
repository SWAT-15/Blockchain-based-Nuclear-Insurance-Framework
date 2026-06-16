// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface INuclearRegistryForClaims {
    function plantExists(bytes32 plantId) external view returns (bool);
    function disburseClaim(
        bytes32 claimId,
        address payable victimFund,
        uint256 amount
    ) external;
}

contract NuclearClaimSettlement {
    struct ClaimAward {
        bytes32 plantId;
        string ipfsAwardCID;
        bytes32 awardDocumentHash;
        address payable victimFundAccount;
        uint256 payoutAmount;
        uint256 settledAt;
        bool isSettled;
    }

    mapping(bytes32 => ClaimAward) public claimRegistry;

    address public claimsCommissioner;
    INuclearRegistryForClaims public immutable registry;
    uint256 public totalClaimsDisbursed;

    event ClaimPaid(
        bytes32 indexed claimId,
        bytes32 indexed plantId,
        address indexed victimFund,
        uint256 amount,
        string ipfsCID,
        bytes32 awardDocumentHash
    );
    event ClaimsCommissionerChanged(address indexed commissioner);

    error Unauthorized();
    error AlreadySettled();
    error InvalidClaim();

    modifier onlyCommissioner() {
        if (msg.sender != claimsCommissioner) revert Unauthorized();
        _;
    }

    constructor(address registryAddress, address commissionerAddress) {
        require(registryAddress != address(0), "Registry address is required");
        require(commissionerAddress != address(0), "Commissioner address is required");
        registry = INuclearRegistryForClaims(registryAddress);
        claimsCommissioner = commissionerAddress;
    }

    function setClaimsCommissioner(address commissionerAddress) external onlyCommissioner {
        require(commissionerAddress != address(0), "Commissioner address is required");
        claimsCommissioner = commissionerAddress;
        emit ClaimsCommissionerChanged(commissionerAddress);
    }

    function settleNuclearClaim(
        bytes32 claimId,
        bytes32 plantId,
        string calldata ipfsAwardCID,
        bytes32 awardDocumentHash,
        address payable victimFundAccount,
        uint256 payoutAmount
    ) external onlyCommissioner {
        if (claimRegistry[claimId].isSettled) revert AlreadySettled();
        if (
            claimId == bytes32(0) ||
            !registry.plantExists(plantId) ||
            bytes(ipfsAwardCID).length == 0 ||
            awardDocumentHash == bytes32(0) ||
            victimFundAccount == address(0) ||
            payoutAmount == 0
        ) revert InvalidClaim();

        claimRegistry[claimId] = ClaimAward({
            plantId: plantId,
            ipfsAwardCID: ipfsAwardCID,
            awardDocumentHash: awardDocumentHash,
            victimFundAccount: victimFundAccount,
            payoutAmount: payoutAmount,
            settledAt: block.timestamp,
            isSettled: true
        });
        totalClaimsDisbursed += payoutAmount;

        registry.disburseClaim(claimId, victimFundAccount, payoutAmount);
        emit ClaimPaid(
            claimId,
            plantId,
            victimFundAccount,
            payoutAmount,
            ipfsAwardCID,
            awardDocumentHash
        );
    }
}
