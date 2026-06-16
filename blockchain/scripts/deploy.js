const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");

async function main() {
  const signers = await ethers.getSigners();
  if (signers.length < 3) {
    throw new Error("Deployment requires admin, oracle, and commissioner accounts.");
  }

  const admin = signers[0];
  const oracleAddress = process.env.ORACLE_ADDRESS || signers[1].address;
  const commissionerAddress =
    process.env.CLAIMS_COMMISSIONER_ADDRESS || signers[2].address;

  const Registry = await ethers.getContractFactory("NuclearRegistry", admin);
  const registry = await Registry.deploy();
  await registry.waitForDeployment();

  const Premium = await ethers.getContractFactory(
    "NuclearPremiumCalculator",
    admin
  );
  const premium = await Premium.deploy(
    await registry.getAddress(),
    oracleAddress
  );
  await premium.waitForDeployment();

  const Auditor = await ethers.getContractFactory(
    "NuclearComplianceAuditor",
    admin
  );
  const auditor = await Auditor.deploy(
    await registry.getAddress(),
    await premium.getAddress()
  );
  await auditor.waitForDeployment();

  const Claims = await ethers.getContractFactory(
    "NuclearClaimSettlement",
    admin
  );
  const claims = await Claims.deploy(
    await registry.getAddress(),
    commissionerAddress
  );
  await claims.waitForDeployment();

  await (
    await registry.setPremiumCalculator(await premium.getAddress())
  ).wait();
  await (
    await registry.setClaimSettlement(await claims.getAddress())
  ).wait();

  const network = await ethers.provider.getNetwork();
  const deployment = {
    chainId: Number(network.chainId),
    deployedAt: new Date().toISOString(),
    roles: {
      regulatoryAdmin: admin.address,
      oracleNode: oracleAddress,
      claimsCommissioner: commissionerAddress,
    },
    contracts: {
      NuclearRegistry: {
        address: await registry.getAddress(),
      },
      NuclearPremiumCalculator: {
        address: await premium.getAddress(),
      },
      NuclearComplianceAuditor: {
        address: await auditor.getAddress(),
      },
      NuclearClaimSettlement: {
        address: await claims.getAddress(),
      },
    },
  };

  const outputDirectory = path.join(__dirname, "..", "deployments");
  fs.mkdirSync(outputDirectory, { recursive: true });
  const outputPath = path.join(outputDirectory, "localhost.json");
  fs.writeFileSync(outputPath, JSON.stringify(deployment, null, 2));
  console.log(`Deployment written to ${outputPath}`);
  console.log(JSON.stringify(deployment, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
