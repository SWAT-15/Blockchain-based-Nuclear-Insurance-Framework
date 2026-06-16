const { expect } = require("chai");
const { ethers } = require("hardhat");
const { time } = require("@nomicfoundation/hardhat-network-helpers");
const { anyValue } = require("@nomicfoundation/hardhat-chai-matchers/withArgs");

describe("Nuclear insurance integration", function () {
  async function deployFixture() {
    const [admin, oracle, commissioner, operator, insurer, victim] =
      await ethers.getSigners();

    const Registry = await ethers.getContractFactory("NuclearRegistry");
    const registry = await Registry.deploy();

    const Premium = await ethers.getContractFactory(
      "NuclearPremiumCalculator"
    );
    const premium = await Premium.deploy(
      await registry.getAddress(),
      oracle.address
    );

    const Auditor = await ethers.getContractFactory(
      "NuclearComplianceAuditor"
    );
    const auditor = await Auditor.deploy(
      await registry.getAddress(),
      await premium.getAddress()
    );

    const Claims = await ethers.getContractFactory(
      "NuclearClaimSettlement"
    );
    const claims = await Claims.deploy(
      await registry.getAddress(),
      commissioner.address
    );

    await registry.setPremiumCalculator(await premium.getAddress());
    await registry.setClaimSettlement(await claims.getAddress());

    return {
      admin,
      oracle,
      commissioner,
      operator,
      insurer,
      victim,
      registry,
      premium,
      auditor,
      claims,
    };
  }

  it("connects registration, risk pricing, compliance, pool funding, and claims", async function () {
    const {
      oracle,
      commissioner,
      operator,
      insurer,
      victim,
      registry,
      premium,
      auditor,
      claims,
    } = await deployFixture();

    const plantId = ethers.keccak256(ethers.toUtf8Bytes("KKNPP-UNIT-1"));
    const claimId = ethers.keccak256(ethers.toUtf8Bytes("CLAIM-2026-001"));
    const observationHash = ethers.keccak256(
      ethers.toUtf8Bytes("telemetry-observation")
    );
    const modelHash = ethers.keccak256(ethers.toUtf8Bytes("model-v1"));
    const awardHash = ethers.keccak256(ethers.toUtf8Bytes("award-document"));
    const basePremium = ethers.parseEther("1");

    await registry.registerOperator(operator.address, "Nuclear Operator");
    await registry.onboardPlant(
      plantId,
      operator.address,
      "Tamil Nadu",
      1000
    );
    await premium.initializePolicy(plantId, basePremium);

    let compliance = await auditor.evaluateCompliance(plantId);
    expect(compliance[0]).to.equal(false);

    await premium.connect(operator).renewPolicy(plantId, {
      value: basePremium,
    });
    expect(await registry.totalPoolLiquidity()).to.equal(basePremium);
    compliance = await auditor.evaluateCompliance(plantId);
    expect(compliance[0]).to.equal(true);

    await premium
      .connect(oracle)
      .logOperationalRisk(plantId, 80, observationHash, modelHash);
    await premium
      .connect(oracle)
      .logOperationalRisk(plantId, 60, observationHash, modelHash);
    await time.increase(30 * 24 * 60 * 60 + 1);
    await premium.connect(oracle).finalizeMonthlyPremium(plantId);

    const profile = await premium.premiumProfiles(plantId);
    expect(profile.currentPremium).to.equal(ethers.parseEther("2.4"));
    expect(profile.reportCount).to.equal(0);

    compliance = await auditor.evaluateCompliance(plantId);
    expect(compliance[0]).to.equal(false);
    await expect(auditor.checkComplianceHeartbeat(plantId))
      .to.emit(auditor, "ComplianceViolationAlert")
      .withArgs(plantId, anyValue, await compliance[2]);

    await registry.connect(insurer).depositPoolCapital({
      value: ethers.parseEther("2"),
    });
    const liquidityBefore = await registry.totalPoolLiquidity();
    const payout = ethers.parseEther("0.25");

    await expect(
      claims
        .connect(commissioner)
        .settleNuclearClaim(
          claimId,
          plantId,
          "bafybeigdyrzt-award",
          awardHash,
          victim.address,
          payout
        )
    ).to.changeEtherBalance(victim, payout);

    expect(await registry.totalPoolLiquidity()).to.equal(
      liquidityBefore - payout
    );
    const claim = await claims.claimRegistry(claimId);
    expect(claim.isSettled).to.equal(true);
    expect(claim.payoutAmount).to.equal(payout);
  });
});
