"""Causal sensor-window feature extraction shared by training and inference."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


FEATURE_GROUPS = ("current", "delta", "slope", "mean", "std", "minimum", "maximum")


@dataclass(frozen=True)
class WindowFeatureExtractor:
    """Convert recent sensor histories into fixed-size causal feature vectors."""

    sensors: tuple[str, ...]
    history_points: int = 6
    sample_period_seconds: float = 10.0

    def __post_init__(self) -> None:
        if not self.sensors:
            raise ValueError("At least one sensor is required.")
        if self.history_points < 2:
            raise ValueError("history_points must be at least 2.")
        if self.sample_period_seconds <= 0:
            raise ValueError("sample_period_seconds must be positive.")

    @property
    def feature_names(self) -> list[str]:
        return [f"{group}__{sensor}" for group in FEATURE_GROUPS for sensor in self.sensors]

    def make_windows(self, values: np.ndarray, endpoints: np.ndarray) -> np.ndarray:
        """Build padded causal windows ending at the supplied row indexes."""
        values = np.asarray(values, dtype=np.float32)
        endpoints = np.asarray(endpoints, dtype=np.int64)
        if values.ndim != 2 or values.shape[1] != len(self.sensors):
            raise ValueError("values must have shape (rows, sensors).")
        if endpoints.ndim != 1:
            raise ValueError("endpoints must be one-dimensional.")
        if len(endpoints) == 0:
            return np.empty((0, self.history_points, len(self.sensors)), dtype=np.float32)
        if endpoints.min() < 0 or endpoints.max() >= len(values):
            raise ValueError("Window endpoint is outside the available rows.")

        offsets = np.arange(self.history_points - 1, -1, -1, dtype=np.int64)
        indexes = endpoints[:, None] - offsets[None, :]
        indexes = np.maximum(indexes, 0)
        return values[indexes]

    def transform_windows(self, windows: np.ndarray) -> np.ndarray:
        windows = np.asarray(windows, dtype=np.float32)
        if windows.ndim != 3:
            raise ValueError("windows must have shape (rows, history, sensors).")
        if windows.shape[1:] != (self.history_points, len(self.sensors)):
            raise ValueError("windows do not match the configured extractor.")

        current = windows[:, -1, :]
        delta = current - windows[:, 0, :]
        slope = delta / ((self.history_points - 1) * self.sample_period_seconds)
        mean = windows.mean(axis=1)
        std = windows.std(axis=1)
        minimum = windows.min(axis=1)
        maximum = windows.max(axis=1)
        return np.concatenate((current, delta, slope, mean, std, minimum, maximum), axis=1)

    def transform_history(self, values: np.ndarray) -> np.ndarray:
        """Transform one recent history, padding early calls with the first reading."""
        values = np.asarray(values, dtype=np.float32)
        if values.ndim != 2 or values.shape[1] != len(self.sensors):
            raise ValueError("values must have shape (rows, sensors).")
        if len(values) == 0:
            raise ValueError("At least one reading is required.")
        values = values[-self.history_points :]
        if len(values) < self.history_points:
            padding = np.repeat(values[:1], self.history_points - len(values), axis=0)
            values = np.concatenate((padding, values), axis=0)
        return self.transform_windows(values[None, :, :])
