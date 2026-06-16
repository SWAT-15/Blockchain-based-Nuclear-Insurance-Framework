# Nuclear Insurance Integration

This repository now contains a local end-to-end prototype joining the PCTRAN
detector to four Solidity contracts.

## Architecture

1. `NuclearRegistry` is the source of truth for operators, plants, operating
   state, and pooled insurance liquidity.
2. `NuclearPremiumCalculator` accepts hashed ML-oracle reports, calculates the
   next premium, accepts renewals, and forwards premium payments to the registry
   pool.
3. `NuclearComplianceAuditor` compares the registry's live plant state with the
   policy's paid coverage expiry and emits a violation event.
4. `NuclearClaimSettlement` records the commission's IPFS award reference and
   instructs the registry to pay the victim fund from pooled liquidity.
5. `nuclear_insurance.api` runs model inference off-chain and signs transactions
   using role-specific local development accounts.

Only hashes, compact scores, policy state, and settlement records belong
on-chain. Raw operational telemetry stays off-chain.

## Important model boundary

The supplied trained model is an `ExtraTreesClassifier`, not XGBoost. It reports
calibrated confidence that a simulated accident transient is currently active.
The oracle currently maps that confidence to an integer score using
`round(probability * 100)`. This is a prototype pricing signal, not a validated
actuarial probability or a safety-control decision.

The API does not submit a score until the rolling sensor window is ready, and it
rejects automatic submission when the reading is outside the model's normal
envelope.

## Local setup

Install Python and contract dependencies:

```powershell
python -m pip install -r requirements.txt
Set-Location blockchain
cmd /c npm install
cmd /c npm run compile
cmd /c npm test
```

Start a local blockchain in terminal 1:

```powershell
Set-Location blockchain
cmd /c npm run node
```

Copy the role private keys printed by Hardhat into environment variables. Never
use these development keys on a public network.

Deploy in terminal 2:

```powershell
Set-Location blockchain
cmd /c npm run deploy:local
```

The deployment addresses are written to
`blockchain/deployments/localhost.json`.

Hardhat keeps its blockchain state only while the node is running. Whenever the
Hardhat node is restarted, deploy the contracts again and restart the API. The
API verifies contract bytecode and reports `503 Service Unavailable` if the
deployment file points to an empty chain.

Start the orchestration API in terminal 3:

```powershell
$env:ADMIN_PRIVATE_KEY="0x..."
$env:ORACLE_PRIVATE_KEY="0x..."
$env:COMMISSIONER_PRIVATE_KEY="0x..."
$env:OPERATOR_PRIVATE_KEY="0x..."
$env:INSURER_PRIVATE_KEY="0x..."
$env:NUCLEAR_API_KEY="local-secret"
python -m nuclear_insurance.api
```

Open `http://127.0.0.1:8080/docs` for the interactive API.

Run scheduled premium finalization and compliance heartbeats in terminal 4:

```powershell
python -m nuclear_insurance.worker
```

## End-to-end operating sequence

1. `POST /operators` authorizes an operator.
2. `POST /plants` registers a reactor unit.
3. `POST /policies` creates its pricing profile.
4. `POST /policies/{plant_id}/renew` pays the premium into the shared pool and
   activates 30 days of coverage.
5. Send sensor readings to `POST /telemetry`. After six readings, eligible
   assessments are signed by the oracle and logged on-chain.
6. After the enforced 30-day pricing period, the maintenance worker computes
   the next premium from the average logged score. The manual
   `POST /policies/{plant_id}/finalize` endpoint is also available.
7. The same worker audits all registered plants; expired or disabled insurance
   emits `ComplianceViolationAlert`.
8. Insurers add backing capital through `POST /pool/deposit`.
9. After the claims commission publishes its order to IPFS, `POST /claims`
   records the CID/document hash and transfers pooled funds to the victim fund.

## Production work still required

- Replace environment-held keys with HSM or managed-wallet signing.
- Put authentication, authorization, rate limits, and audit logging in front of
  the API.
- Use a permissioned network or an approved public-chain deployment strategy.
- Add an event indexer and durable database; the prototype reads current state
  directly from the chain.
- Validate IPFS document retrieval and commission signatures before settlement.
- Commission independent Solidity, ML, actuarial, privacy, and regulatory
  audits before using real plant data or funds.
