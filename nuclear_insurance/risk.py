"""Translate detector output into an auditable prototype oracle assessment."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from pctrans_detector.runtime import AccidentDetector


class RiskEngine:
    """Wrap the detector and produce deterministic hashes for on-chain logging."""

    def __init__(self, detector: AccidentDetector) -> None:
        self.detector = detector

    @property
    def model_version(self) -> str:
        return str(self.detector.artifact["model_version"])

    @staticmethod
    def _sha256_json(value: Mapping[str, Any]) -> str:
        encoded = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return "0x" + hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _sha256_text(value: str) -> str:
        return "0x" + hashlib.sha256(value.encode("utf-8")).hexdigest()

    def assess(
        self,
        plant_id: str,
        sensors: Mapping[str, Any],
        timestamp: float | None = None,
        stream_id: str | None = None,
    ) -> dict[str, Any]:
        stream_id = stream_id or plant_id
        prediction = self.detector.predict(
            sensors,
            timestamp=timestamp,
            stream_id=stream_id,
        )
        probability = float(prediction["accident_probability"])
        risk_score = min(100, max(0, round(probability * 100)))
        observation = {
            "plant_id": plant_id,
            "stream_id": stream_id,
            "timestamp": prediction["timestamp"],
            "sensors": dict(sensors),
            "model_version": self.model_version,
        }
        eligible = bool(
            prediction["window_ready"] and not prediction["out_of_distribution"]
        )
        reason = None
        if not prediction["window_ready"]:
            reason = "rolling sensor window is not ready"
        elif prediction["out_of_distribution"]:
            reason = "sensor values are outside the model's validated envelope"

        return {
            "plant_id": plant_id,
            "risk_score": risk_score,
            "risk_score_method": "rounded_active_accident_confidence_percent",
            "eligible_for_chain": eligible,
            "ineligible_reason": reason,
            "observation_hash": self._sha256_json(observation),
            "model_version": self.model_version,
            "model_version_hash": self._sha256_text(self.model_version),
            "prediction": prediction,
        }

    def reset(self, stream_id: str) -> dict[str, Any]:
        return self.detector.reset(stream_id)
