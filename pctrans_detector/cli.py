"""CLI commands for training, serving, and checking the detector."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from .api import serve
from .runtime import load_detector
from .training import TrainingConfig, train


def parse_exclusions(value: str) -> list[str]:
    return [sensor.strip() for sensor in value.split(",") if sensor.strip()]


def train_command(args: argparse.Namespace) -> None:
    config = TrainingConfig(
        history_points=args.history_points,
        synthetic_normal_windows=args.synthetic_normal_windows,
        random_seed=args.random_seed,
        binary_trees=args.binary_trees,
    )
    print("Discovering runs and building causal sensor windows...")
    artifact = train(
        operation_dir=Path(args.operation_dir),
        report_dir=Path(args.report_dir),
        output_path=Path(args.output),
        additional_normal_dir=Path(args.additional_normal_dir) if args.additional_normal_dir else None,
        excluded_sensors=parse_exclusions(args.exclude_sensors),
        config=config,
    )
    print(f"Saved model: {Path(args.output).resolve()}")
    print(json.dumps(artifact["metrics"], indent=2, sort_keys=True))


def serve_command(args: argparse.Namespace) -> None:
    serve(args.model, host=args.host, port=args.port)


def predict_csv_command(args: argparse.Namespace) -> None:
    detector = load_detector(args.model)
    frame = pd.read_csv(args.csv)
    predictions = []
    limit = args.limit if args.limit > 0 else len(frame)
    for _, row in frame.head(limit).iterrows():
        readings = {sensor: row[sensor] for sensor in detector.sensors}
        predictions.append(detector.predict(readings, timestamp=row.get("TIME"), stream_id=args.stream_id))
    print(json.dumps(predictions, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train and serve an onset-aware PCTRAN accident detector.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    training = subparsers.add_parser("train", help="Train and persist a detector artifact.")
    training.add_argument("--operation-dir", default="Operation_csv_data")
    training.add_argument("--report-dir", default="Transient_Report")
    training.add_argument("--output", default="artifacts/pctrans_detector.joblib")
    training.add_argument(
        "--additional-normal-dir",
        help="Directory containing new normal-operation CSVs. Extra columns are ignored.",
    )
    training.add_argument(
        "--exclude-sensors",
        default="",
        help="Comma-separated sensor names to exclude from training and inference.",
    )
    training.add_argument("--history-points", type=int, default=6)
    training.add_argument("--synthetic-normal-windows", type=int, default=1_000_000)
    training.add_argument("--random-seed", type=int, default=42)
    training.add_argument("--binary-trees", type=int, default=120)
    training.set_defaults(func=train_command)

    server = subparsers.add_parser("serve", help="Run the JSON HTTP prediction API.")
    server.add_argument("--model", default="artifacts/pctrans_detector.joblib")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    server.set_defaults(func=serve_command)

    prediction = subparsers.add_parser("predict-csv", help="Replay a CSV through the streaming detector.")
    prediction.add_argument("--model", default="artifacts/pctrans_detector.joblib")
    prediction.add_argument("--csv", required=True)
    prediction.add_argument("--limit", type=int, default=12)
    prediction.add_argument("--stream-id", default="csv-replay")
    prediction.set_defaults(func=predict_csv_command)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)