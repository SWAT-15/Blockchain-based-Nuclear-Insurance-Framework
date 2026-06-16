# PCTRAN Detector and Nuclear Insurance Prototype

The detector is now connected to an integrated four-contract insurance
prototype through the `nuclear_insurance` oracle/API service. See
[`INTEGRATION.md`](INTEGRATION.md) for architecture, deployment, API flow, and
security boundaries.

This project trains a reusable research model from the supplied PCTRAN CSV files and transient reports.
It detects an active simulated accident transient from recent sensor readings. It does not predict a
future accident before onset and is not validated for safety-control use.

## Model output

The streaming API returns:

- `accident_probability`: calibrated simulated active-transient confidence.
- `alarm`: whether the confidence crosses the persisted threshold.
- `out_of_distribution`: whether more than 5% of sensors fall outside the known normal envelope.
- `out_of_distribution_sensors`: sensors outside the learned normal envelope.
- `imputed_sensors`: omitted values carried forward from the preceding reading.
- `window_ready`: whether the API has collected the configured rolling history.

The probability is a simulator-domain confidence score, not an absolute real-plant accident probability.

## Train

```powershell
python prepare.py train
```

The default artifact is written to `artifacts/pctrans_detector.joblib`. The matching
`artifacts/pctrans_detector.metrics.json` file records preliminary held-out metrics and the supplied-data
limitation.

The supplied dataset has only one normal trajectory. Training therefore uses conservative optional
normal-window augmentation. Disable it for the paper's non-augmentation baseline:

```powershell
python prepare.py train --synthetic-normal-windows 0 --output artifacts/no_augmentation.joblib
```

## Retrain with new normal data

Place additional normal-operation CSV files in any directory. They must contain `TIME` and the common
sensor columns. Extra columns are ignored.

```powershell
python prepare.py train `
  --additional-normal-dir C:\path\to\new_normal_csvs `
  --output artifacts\pctrans_detector_retrained.joblib
```

This rebuilds preprocessing, model fitting, probability calibration, normal-envelope bounds, and the
alarm threshold. When at least three normal CSV files are available, the pipeline assigns complete
normal files to train, validation, and test splits. Diverse normal runs should dominate final validation
and testing.

## Run the API

```powershell
python prepare.py serve
```

Check the model and retrieve its required sensor list:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Send one reading every sampling interval:

```powershell
$body = @{
  stream_id = "unit-1"
  timestamp = 10
  sensors = @{
    P = 155.4
    # Include every sensor listed by GET /health on the first request.
  }
} | ConvertTo-Json -Depth 4

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/predict `
  -ContentType "application/json" `
  -Body $body
```

The first request for a stream must include every required sensor. Later requests may omit sensors;
the API carries their previous value forward and reports them under `imputed_sensors`.

For a simple local replay:

```powershell
python prepare.py predict-csv --csv Operation_csv_data\LOCA\99.csv --limit 15
```

## Publication notes

Use complete simulation runs for data splits. Report false alarms per operating hour, detection delay,
class-wise recall, low-severity behavior, PR-AUC, and probability calibration. Synthetic normal samples
belong in training only. Keep untouched real or simulator-generated normal runs for validation and test.

python prepare.py predict-csv --csv "Operation_csv_data\LOCA\99.csv" --limit 15

python prepare.py train --synthetic-normal-windows 28000 --additional-normal-dir "additional_normal_data" --exclude-sensors "RRCA,RRCB,RRCO,WFLB"
