"""Runtime interface for streaming accident-transient predictions."""

from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path
from threading import Lock
from typing import Any, Mapping

import joblib
import numpy as np

from .features import WindowFeatureExtractor


class AccidentDetector:
    """Stateful detector with an independent rolling history per sensor stream."""

    def __init__(self, artifact: Mapping[str, Any]) -> None:
        self.artifact = dict(artifact)
        self.sensors = tuple(self.artifact["sensors"])
        self.sensor_index = {sensor: index for index, sensor in enumerate(self.sensors)}
        config = self.artifact["config"]
        self.extractor = WindowFeatureExtractor(
            sensors=self.sensors,
            history_points=int(config["history_points"]),
            sample_period_seconds=float(config["sample_period_seconds"]),
        )
        expected_feature_count = len(self.extractor.feature_names)
        model_feature_count = int(self.artifact["binary_model"].n_features_in_)
        if model_feature_count != expected_feature_count:
            raise ValueError(
                "Model artifact is incompatible with the runtime feature extractor: "
                f"model expects {model_feature_count}, extractor emits {expected_feature_count}."
            )
        self.artifact["feature_names"] = self.extractor.feature_names
        self.histories: dict[str, deque[np.ndarray]] = defaultdict(
            lambda: deque(maxlen=self.extractor.history_points)
        )
        self.timestamps: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=self.extractor.history_points)
        )
        self.lock = Lock()

    def reset(self, stream_id: str = "default") -> dict[str, Any]:
        with self.lock:
            removed = stream_id in self.histories
            self.histories.pop(stream_id, None)
            self.timestamps.pop(stream_id, None)
        return {"stream_id": stream_id, "reset": removed}

    def _vector_from_reading(
        self,
        stream_id: str,
        reading: Mapping[str, Any],
    ) -> tuple[np.ndarray, list[str]]:
        previous = self.histories[stream_id][-1] if self.histories[stream_id] else None
        vector = np.empty(len(self.sensors), dtype=np.float32)
        imputed: list[str] = []
        missing: list[str] = []
        for index, sensor in enumerate(self.sensors):
            raw_value = reading.get(sensor)
            if raw_value is None:
                if previous is None:
                    missing.append(sensor)
                    continue
                vector[index] = previous[index]
                imputed.append(sensor)
                continue
            try:
                value = float(raw_value)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Sensor {sensor} must be numeric.") from error
            if not np.isfinite(value):
                raise ValueError(f"Sensor {sensor} must be finite.")
            vector[index] = value
        if missing:
            raise ValueError(
                "The first reading for a stream must provide every required sensor. "
                f"Missing: {', '.join(missing)}"
            )
        return vector, imputed

    def predict(
        self,
        reading: Mapping[str, Any],
        timestamp: float | None = None,
        stream_id: str = "default",
    ) -> dict[str, Any]:
        with self.lock:
            vector, imputed = self._vector_from_reading(stream_id, reading)
            if timestamp is None:
                previous_timestamp = self.timestamps[stream_id][-1] if self.timestamps[stream_id] else None
                timestamp = (
                    previous_timestamp + self.extractor.sample_period_seconds
                    if previous_timestamp is not None
                    else 0.0
                )
            timestamp = float(timestamp)
            self.histories[stream_id].append(vector)
            self.timestamps[stream_id].append(timestamp)
            history = np.stack(self.histories[stream_id], axis=0)

        features = self.extractor.transform_history(history)
        raw_probability = self.artifact["binary_model"].predict_proba(features)[:, 1]
        accident_probability = float(self.artifact["calibrator"].transform(raw_probability)[0])
        alarm = accident_probability >= float(self.artifact["alarm_threshold"])

        lower = np.asarray(self.artifact["normal_lower"], dtype=np.float32)
        upper = np.asarray(self.artifact["normal_upper"], dtype=np.float32)
        outside_indexes = np.flatnonzero((vector < lower) | (vector > upper))
        outside = [self.sensors[index] for index in outside_indexes]
        outside_fraction = len(outside) / len(self.sensors)

        result: dict[str, Any] = {
            "stream_id": stream_id,
            "timestamp": timestamp,
            "accident_probability": accident_probability,
            "alarm": bool(alarm),
            "out_of_distribution": outside_fraction > 0.05,
            "out_of_distribution_sensors": outside,
            "imputed_sensors": imputed,
            "window_ready": len(history) >= self.extractor.history_points,
        }
        return result

    def predict_many(
        self,
        readings: list[Mapping[str, Any]],
        stream_id: str = "default",
    ) -> list[dict[str, Any]]:
        predictions: list[dict[str, Any]] = []
        for item in readings:
            sensors = item.get("sensors", item.get("reading", item))
            timestamp = item.get("timestamp") if isinstance(item, Mapping) else None
            predictions.append(self.predict(sensors, timestamp=timestamp, stream_id=stream_id))
        return predictions


def load_detector(model_path: str | Path) -> AccidentDetector:
    artifact = joblib.load(Path(model_path))
    return AccidentDetector(artifact)
