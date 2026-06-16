from types import SimpleNamespace

from nuclear_insurance.risk import RiskEngine


class FakeDetector:
    def __init__(self, prediction: dict) -> None:
        self.prediction = prediction
        self.artifact = {"model_version": "test-model"}

    def predict(self, sensors, timestamp=None, stream_id="default"):
        return {**self.prediction, "stream_id": stream_id, "timestamp": timestamp or 0}

    def reset(self, stream_id):
        return {"stream_id": stream_id, "reset": True}


def test_assessment_is_deterministic_and_chain_eligible() -> None:
    detector = FakeDetector(
        {
            "accident_probability": 0.746,
            "window_ready": True,
            "out_of_distribution": False,
        }
    )
    engine = RiskEngine(detector)

    first = engine.assess("plant-1", {"P": 155.5}, timestamp=10)
    second = engine.assess("plant-1", {"P": 155.5}, timestamp=10)

    assert first["risk_score"] == 75
    assert first["eligible_for_chain"] is True
    assert first["observation_hash"] == second["observation_hash"]


def test_unready_window_is_not_chain_eligible() -> None:
    detector = FakeDetector(
        {
            "accident_probability": 0.9,
            "window_ready": False,
            "out_of_distribution": False,
        }
    )
    assessment = RiskEngine(detector).assess("plant-1", {"P": 155.5})

    assert assessment["eligible_for_chain"] is False
    assert "window" in assessment["ineligible_reason"]
