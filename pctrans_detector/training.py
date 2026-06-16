"""Training pipeline for the onset-aware PCTRAN accident detector."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable, Sequence

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from .features import WindowFeatureExtractor


NORMAL_CLASS = "NORMAL"
TIME_COLUMN = "TIME"
ONSET_PATTERN = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*sec,\s*Malfunction\s*#", re.I)


@dataclass(frozen=True)
class TrainingConfig:
    history_points: int = 6
    sample_period_seconds: float = 10.0
    near_onset_seconds: float = 300.0
    late_samples_per_run: int = 6
    synthetic_normal_windows: int = 1_000_000  # Maximized augmentation size
    augmentation_noise_scale: float = 0.025
    augmentation_drift_scale: float = 0.04
    alarm_threshold_floor: float = 0.80
    random_seed: int = 42
    binary_trees: int = 120


@dataclass(frozen=True)
class RunRecord:
    accident_type: str
    csv_path: Path
    onset_seconds: float | None


class PlattCalibrator:
    """Small explicit probability calibration layer persisted with the model."""

    def __init__(self) -> None:
        self.model = LogisticRegression(C=10.0, max_iter=500, random_state=0)

    @staticmethod
    def _logits(raw_probabilities: np.ndarray) -> np.ndarray:
        probabilities = np.clip(np.asarray(raw_probabilities, dtype=np.float64), 1e-6, 1 - 1e-6)
        return np.log(probabilities / (1 - probabilities)).reshape(-1, 1)

    def fit(
        self,
        raw_probabilities: np.ndarray,
        labels: np.ndarray,
        sample_weight: np.ndarray | None = None,
    ) -> "PlattCalibrator":
        self.model.fit(self._logits(raw_probabilities), labels, sample_weight=sample_weight)
        return self

    def transform(self, raw_probabilities: np.ndarray) -> np.ndarray:
        return self.model.predict_proba(self._logits(raw_probabilities))[:, 1]


def parse_onset(report_path: Path) -> float:
    text = report_path.read_text(encoding="utf-8-sig", errors="replace")
    match = ONSET_PATTERN.search(text)
    if not match:
        raise ValueError(f"No malfunction onset found in {report_path}")
    return float(match.group(1))


def read_header(csv_path: Path) -> list[str]:
    return list(pd.read_csv(csv_path, nrows=0).columns)


def find_common_sensors(operation_dir: Path, excluded_sensors: set[str]) -> tuple[str, ...]:
    csv_paths = sorted(operation_dir.glob("*/*.csv"))
    if not csv_paths:
        raise ValueError(f"No CSV files found below {operation_dir}")
    common = set(read_header(csv_paths[0]))
    for csv_path in csv_paths[1:]:
        common.intersection_update(read_header(csv_path))
    sensors = [column for column in read_header(csv_paths[0]) if column in common]
    sensors = [column for column in sensors if column != TIME_COLUMN and column not in excluded_sensors]
    if not sensors:
        raise ValueError("No common sensors remain after exclusions.")
    return tuple(sensors)


def discover_accident_runs(operation_dir: Path, report_dir: Path) -> list[RunRecord]:
    records: list[RunRecord] = []
    for class_dir in sorted(path for path in operation_dir.iterdir() if path.is_dir()):
        if class_dir.name.upper() == NORMAL_CLASS:
            continue
        for csv_path in sorted(class_dir.glob("*.csv")):
            report_path = report_dir / class_dir.name / f"{csv_path.stem}Transient Report.txt"
            if not report_path.exists():
                raise FileNotFoundError(f"Missing report for {csv_path}: {report_path}")
            records.append(
                RunRecord(
                    accident_type=class_dir.name,
                    csv_path=csv_path,
                    onset_seconds=parse_onset(report_path),
                )
            )
    if not records:
        raise ValueError(f"No accident CSV files found below {operation_dir}")
    return records


def discover_normal_paths(operation_dir: Path, additional_normal_dir: Path | None) -> list[Path]:
    paths = sorted((operation_dir / NORMAL_CLASS).glob("*.csv"))
    if additional_normal_dir:
        paths.extend(sorted(additional_normal_dir.rglob("*.csv")))
    unique_paths = list(dict.fromkeys(path.resolve() for path in paths))
    if not unique_paths:
        raise ValueError("At least one normal-operation CSV is required.")
    return unique_paths


def split_accident_runs(records: Sequence[RunRecord], random_seed: int) -> dict[str, list[RunRecord]]:
    rng = np.random.default_rng(random_seed)
    result: dict[str, list[RunRecord]] = {"train": [], "validation": [], "test": []}
    classes = sorted({record.accident_type for record in records})
    for accident_type in classes:
        class_records = [record for record in records if record.accident_type == accident_type]
        indexes = rng.permutation(len(class_records))
        shuffled = [class_records[index] for index in indexes]
        if len(shuffled) < 3:
            result["train"].extend(shuffled)
            continue
        validation_count = max(1, round(len(shuffled) * 0.15))
        test_count = max(1, round(len(shuffled) * 0.15))
        result["validation"].extend(shuffled[:validation_count])
        result["test"].extend(shuffled[validation_count : validation_count + test_count])
        result["train"].extend(shuffled[validation_count + test_count :])
    return result


def load_values(csv_path: Path, sensors: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    columns = [TIME_COLUMN, *sensors]
    frame = pd.read_csv(csv_path, usecols=columns)
    if frame[columns].isnull().any().any():
        raise ValueError(f"Missing or non-numeric sensor values in {csv_path}")
    times = frame[TIME_COLUMN].to_numpy(dtype=np.float32)
    values = frame[list(sensors)].to_numpy(dtype=np.float32)
    if not np.isfinite(values).all() or not np.isfinite(times).all():
        raise ValueError(f"Non-finite values in {csv_path}")
    return times, values


def positive_endpoints(times: np.ndarray, onset_seconds: float, config: TrainingConfig) -> np.ndarray:
    post_onset = np.flatnonzero(times >= onset_seconds)
    if len(post_onset) == 0:
        return post_onset
    near = post_onset[times[post_onset] <= onset_seconds + config.near_onset_seconds]
    late = post_onset[times[post_onset] > onset_seconds + config.near_onset_seconds]
    if len(late) > config.late_samples_per_run:
        choices = np.linspace(0, len(late) - 1, config.late_samples_per_run, dtype=np.int64)
        late = late[choices]
    return np.unique(np.concatenate((near, late)))


def negative_endpoints(times: np.ndarray, onset_seconds: float) -> np.ndarray:
    return np.flatnonzero(times < onset_seconds)


def stack_or_empty(parts: list[np.ndarray], feature_count: int) -> np.ndarray:
    if not parts:
        return np.empty((0, feature_count), dtype=np.float32)
    return np.concatenate(parts, axis=0).astype(np.float32, copy=False)


def collect_accident_examples(
    records: Sequence[RunRecord],
    extractor: WindowFeatureExtractor,
    config: TrainingConfig,
) -> tuple[np.ndarray, np.ndarray]:
    positive_features: list[np.ndarray] = []
    negative_features: list[np.ndarray] = []
    for record in records:
        times, values = load_values(record.csv_path, extractor.sensors)
        onset_seconds = float(record.onset_seconds or 0.0)
        positive_indexes = positive_endpoints(times, onset_seconds, config)
        negative_indexes = negative_endpoints(times, onset_seconds)
        positive = extractor.transform_windows(extractor.make_windows(values, positive_indexes))
        negative = extractor.transform_windows(extractor.make_windows(values, negative_indexes))
        positive_features.append(positive)
        negative_features.append(negative)
    feature_count = len(extractor.feature_names)
    return (
        stack_or_empty(positive_features, feature_count),
        stack_or_empty(negative_features, feature_count),
    )


def split_normal_endpoints(row_count: int) -> dict[str, np.ndarray]:
    if row_count < 12:
        raise ValueError("Normal CSV needs at least 12 sensor rows.")
    train_end = max(1, int(row_count * 0.70))
    validation_end = max(train_end + 1, int(row_count * 0.85))
    return {
        "train": np.arange(0, train_end, dtype=np.int64),
        "validation": np.arange(train_end, validation_end, dtype=np.int64),
        "test": np.arange(validation_end, row_count, dtype=np.int64),
    }


def collect_normal_examples(
    paths: Sequence[Path],
    extractor: WindowFeatureExtractor,
    random_seed: int,
) -> tuple[dict[str, np.ndarray], list[tuple[np.ndarray, np.ndarray]], str]:
    parts: dict[str, list[np.ndarray]] = {"train": [], "validation": [], "test": []}
    augmentation_sources: list[tuple[np.ndarray, np.ndarray]] = []
    if len(paths) >= 3:
        rng = np.random.default_rng(random_seed)
        shuffled = [paths[index] for index in rng.permutation(len(paths))]
        validation_count = max(1, round(len(paths) * 0.15))
        test_count = max(1, round(len(paths) * 0.15))
        file_splits = {
            "validation": shuffled[:validation_count],
            "test": shuffled[validation_count : validation_count + test_count],
            "train": shuffled[validation_count + test_count :],
        }
        for split_name, split_paths in file_splits.items():
            for path in split_paths:
                _, values = load_values(path, extractor.sensors)
                indexes = np.arange(len(values), dtype=np.int64)
                windows = extractor.make_windows(values, indexes)
                parts[split_name].append(extractor.transform_windows(windows))
                if split_name == "train":
                    augmentation_sources.append((values, indexes))
        strategy = "file_level"
    else:
        strategy = "temporal_fallback_fewer_than_three_normal_csvs"
    for path in paths if len(paths) < 3 else []:
        _, values = load_values(path, extractor.sensors)
        endpoints = split_normal_endpoints(len(values))
        for split_name, indexes in endpoints.items():
            windows = extractor.make_windows(values, indexes)
            parts[split_name].append(extractor.transform_windows(windows))
        augmentation_sources.append((values, endpoints["train"]))
    feature_count = len(extractor.feature_names)
    return (
        {name: stack_or_empty(split_parts, feature_count) for name, split_parts in parts.items()},
        augmentation_sources,
        strategy,
    )


def augment_normal_examples(
    sources: Sequence[tuple[np.ndarray, np.ndarray]],
    extractor: WindowFeatureExtractor,
    config: TrainingConfig,
) -> np.ndarray:
    """Conservative baseline-preserving augmentation for scarce normal data."""
    count = config.synthetic_normal_windows
    if count <= 0:
        return np.empty((0, len(extractor.feature_names)), dtype=np.float32)
    rng = np.random.default_rng(config.random_seed)
    all_values = np.concatenate([values[indexes] for values, indexes in sources], axis=0)
    sensor_min = all_values.min(axis=0)
    sensor_max = all_values.max(axis=0)
    sensor_std = all_values.std(axis=0)
    numeric_floor = np.maximum(np.abs(all_values).mean(axis=0) * 1e-5, 1e-6)
    scale = np.maximum(sensor_std, numeric_floor)
    lower = sensor_min - np.maximum(sensor_std * 0.20, numeric_floor)
    upper = sensor_max + np.maximum(sensor_std * 0.20, numeric_floor)

    source_choices = rng.integers(0, len(sources), size=count)
    windows = np.empty((count, extractor.history_points, len(extractor.sensors)), dtype=np.float32)
    ramp = np.linspace(-1.0, 1.0, extractor.history_points, dtype=np.float32)[:, None]
    for source_index in range(len(sources)):
        destination = np.flatnonzero(source_choices == source_index)
        if len(destination) == 0:
            continue
        values, endpoints = sources[source_index]
        chosen_endpoints = rng.choice(endpoints, size=len(destination), replace=True)
        base = extractor.make_windows(values, chosen_endpoints)
        noise = rng.normal(
            0.0,
            config.augmentation_noise_scale,
            size=base.shape,
        ).astype(np.float32)
        drift = rng.normal(
            0.0,
            config.augmentation_drift_scale,
            size=(len(destination), 1, len(extractor.sensors)),
        ).astype(np.float32)
        synthetic = base + noise * scale[None, None, :] + drift * ramp[None, :, :] * scale[None, None, :]
        windows[destination] = np.clip(synthetic, lower[None, None, :], upper[None, None, :])
    return extractor.transform_windows(windows)


def balanced_sample_weights(labels: np.ndarray) -> np.ndarray:
    labels = np.asarray(labels)
    classes, counts = np.unique(labels, return_counts=True)
    weights = {label: len(labels) / (len(classes) * count) for label, count in zip(classes, counts)}
    return np.asarray([weights[label] for label in labels], dtype=np.float64)


def fit_models(
    train_positive: np.ndarray,
    train_negative: np.ndarray,
    validation_positive: np.ndarray,
    validation_negative: np.ndarray,
    config: TrainingConfig,
) -> tuple[ExtraTreesClassifier, PlattCalibrator, float]:
    x_binary = np.concatenate((train_negative, train_positive), axis=0)
    y_binary = np.concatenate((np.zeros(len(train_negative)), np.ones(len(train_positive)))).astype(np.int8)
    binary_model = ExtraTreesClassifier(
        n_estimators=config.binary_trees,
        min_samples_leaf=2,
        max_features="sqrt",
        class_weight="balanced",
        n_jobs=-1,
        random_state=config.random_seed,
    )
    binary_model.fit(x_binary, y_binary)

    x_validation = np.concatenate((validation_negative, validation_positive), axis=0)
    y_validation = np.concatenate(
        (np.zeros(len(validation_negative)), np.ones(len(validation_positive)))
    ).astype(np.int8)
    raw_validation = binary_model.predict_proba(x_validation)[:, 1]
    calibrator = PlattCalibrator().fit(
        raw_validation,
        y_validation,
        sample_weight=balanced_sample_weights(y_validation),
    )
    calibrated_negative = calibrator.transform(binary_model.predict_proba(validation_negative)[:, 1])
    negative_ceiling = float(np.quantile(calibrated_negative, 0.995)) if len(calibrated_negative) else 0.0
    threshold = min(0.999, max(config.alarm_threshold_floor, negative_ceiling))

    return binary_model, calibrator, threshold


def probability_metrics(labels: np.ndarray, probabilities: np.ndarray, threshold: float) -> dict[str, float]:
    predictions = probabilities >= threshold
    return {
        "average_precision": float(average_precision_score(labels, probabilities)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "precision": float(precision_score(labels, predictions, zero_division=0)),
        "recall": float(recall_score(labels, predictions, zero_division=0)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
    }


def calculate_normal_bounds(normal_paths: Sequence[Path], sensors: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    values = np.concatenate([load_values(path, sensors)[1] for path in normal_paths], axis=0)
    sensor_min = values.min(axis=0)
    sensor_max = values.max(axis=0)
    sensor_std = values.std(axis=0)
    center = np.maximum(np.abs(values).mean(axis=0), 1e-6)
    margin = np.maximum.reduce((sensor_std * 3.0, (sensor_max - sensor_min) * 0.10, center * 0.005))
    return (sensor_min - margin).astype(np.float32), (sensor_max + margin).astype(np.float32)


def evaluate_models(
    binary_model: ExtraTreesClassifier,
    calibrator: PlattCalibrator,
    threshold: float,
    test_positive: np.ndarray,
    test_negative: np.ndarray,
    normal_test_features: np.ndarray,
    test_records: Sequence[RunRecord],
    extractor: WindowFeatureExtractor,
    config: TrainingConfig,
) -> dict[str, object]:
    x_test = np.concatenate((test_negative, test_positive), axis=0)
    y_test = np.concatenate((np.zeros(len(test_negative)), np.ones(len(test_positive)))).astype(np.int8)
    probabilities = calibrator.transform(binary_model.predict_proba(x_test)[:, 1])
    normal_probabilities = calibrator.transform(binary_model.predict_proba(normal_test_features)[:, 1])
    normal_hours = len(normal_test_features) * config.sample_period_seconds / 3600.0
    metrics: dict[str, object] = {
        "binary_test": probability_metrics(y_test, probabilities, threshold),
        "test_example_counts": {
            "positive": int(len(test_positive)),
            "negative": int(len(test_negative)),
        },
        "false_alarms_on_held_out_normal_rows": int((normal_probabilities >= threshold).sum()),
        "held_out_normal_hours": float(normal_hours),
        "false_alarms_per_held_out_normal_hour": (
            float((normal_probabilities >= threshold).sum() / normal_hours) if normal_hours else None
        ),
        "caution": (
            "Metrics are preliminary because the supplied dataset contains only one normal trajectory. "
            "Use diverse real or simulator-generated normal runs for credible external validation."
        ),
        "event_detection": evaluate_detection_delays(
            binary_model,
            calibrator,
            threshold,
            test_records,
            extractor,
        ),
    }
    return metrics


def evaluate_detection_delays(
    binary_model: ExtraTreesClassifier,
    calibrator: PlattCalibrator,
    threshold: float,
    records: Sequence[RunRecord],
    extractor: WindowFeatureExtractor,
) -> dict[str, object]:
    delays: list[float] = []
    by_type: dict[str, dict[str, object]] = {}
    for record in records:
        times, values = load_values(record.csv_path, extractor.sensors)
        onset_seconds = float(record.onset_seconds or 0.0)
        indexes = np.flatnonzero(times >= onset_seconds)
        windows = extractor.make_windows(values, indexes)
        features = extractor.transform_windows(windows)
        probabilities = calibrator.transform(binary_model.predict_proba(features)[:, 1])
        alarm_indexes = np.flatnonzero(probabilities >= threshold)
        summary = by_type.setdefault(
            record.accident_type,
            {"runs": 0, "detected_runs": 0, "detection_delays_seconds": []},
        )
        summary["runs"] = int(summary["runs"]) + 1
        if len(alarm_indexes):
            delay = float(times[indexes[alarm_indexes[0]]] - onset_seconds)
            delays.append(delay)
            summary["detected_runs"] = int(summary["detected_runs"]) + 1
            cast_delays = summary["detection_delays_seconds"]
            assert isinstance(cast_delays, list)
            cast_delays.append(delay)
    for summary in by_type.values():
        type_delays = summary.pop("detection_delays_seconds")
        assert isinstance(type_delays, list)
        summary["recall"] = float(int(summary["detected_runs"]) / int(summary["runs"]))
        summary["median_detection_delay_seconds"] = (
            float(np.median(type_delays)) if type_delays else None
        )
    return {
        "test_runs": len(records),
        "detected_runs": len(delays),
        "recall": float(len(delays) / len(records)) if records else None,
        "median_detection_delay_seconds": float(np.median(delays)) if delays else None,
        "p95_detection_delay_seconds": float(np.quantile(delays, 0.95)) if delays else None,
        "by_accident_type": by_type,
    }


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def train(
    operation_dir: Path,
    report_dir: Path,
    output_path: Path,
    additional_normal_dir: Path | None = None,
    excluded_sensors: Iterable[str] = (),
    config: TrainingConfig | None = None,
) -> dict[str, object]:
    config = config or TrainingConfig()
    operation_dir = operation_dir.resolve()
    report_dir = report_dir.resolve()
    output_path = output_path.resolve()
    additional_normal_dir = additional_normal_dir.resolve() if additional_normal_dir else None
    sensors = find_common_sensors(operation_dir, set(excluded_sensors))
    extractor = WindowFeatureExtractor(
        sensors=sensors,
        history_points=config.history_points,
        sample_period_seconds=config.sample_period_seconds,
    )
    accident_runs = discover_accident_runs(operation_dir, report_dir)
    accident_splits = split_accident_runs(accident_runs, config.random_seed)
    normal_paths = discover_normal_paths(operation_dir, additional_normal_dir)
    normal_examples, augmentation_sources, normal_split_strategy = collect_normal_examples(
        normal_paths,
        extractor,
        config.random_seed,
    )
    synthetic_normal = augment_normal_examples(augmentation_sources, extractor, config)

    examples: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for split_name, records in accident_splits.items():
        examples[split_name] = collect_accident_examples(records, extractor, config)
    train_positive, train_accident_negative = examples["train"]
    validation_positive, validation_accident_negative = examples["validation"]
    test_positive, test_accident_negative = examples["test"]
    train_negative = np.concatenate(
        (normal_examples["train"], train_accident_negative, synthetic_normal), axis=0
    )
    validation_negative = np.concatenate(
        (normal_examples["validation"], validation_accident_negative), axis=0
    )
    test_negative = np.concatenate((normal_examples["test"], test_accident_negative), axis=0)

    binary_model, calibrator, threshold = fit_models(
        train_positive,
        train_negative,
        validation_positive,
        validation_negative,
        config,
    )
    normal_lower, normal_upper = calculate_normal_bounds(normal_paths, sensors)
    metrics = evaluate_models(
        binary_model,
        calibrator,
        threshold,
        test_positive,
        test_negative,
        normal_examples["test"],
        accident_splits["test"],
        extractor,
        config=config,
    )
    metrics["training_example_counts"] = {
        "positive": int(len(train_positive)),
        "negative_real_normal": int(len(normal_examples["train"])),
        "negative_accident_prefix": int(len(train_accident_negative)),
        "negative_synthetic_normal": int(len(synthetic_normal)),
    }
    metrics["run_counts"] = {name: len(records) for name, records in accident_splits.items()}
    metrics["normal_csv_count"] = len(normal_paths)
    metrics["normal_split_strategy"] = normal_split_strategy
    metrics["sensor_count"] = len(sensors)
    metrics["feature_count"] = len(extractor.feature_names)
    metrics["alarm_threshold"] = threshold

    artifact = {
        "artifact_format": 1,
        "model_version": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        "probability_scope": "simulated_active_accident_transient_confidence",
        "config": asdict(config),
        "sensors": sensors,
        "feature_names": extractor.feature_names,
        "binary_model": binary_model,
        "calibrator": calibrator,
        "alarm_threshold": threshold,
        "normal_lower": normal_lower,
        "normal_upper": normal_upper,
        "metrics": metrics,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, output_path, compress=3)
    write_json(output_path.with_suffix(".metrics.json"), metrics)
    return artifact