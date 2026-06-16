import numpy as np

from pctrans_detector.features import FEATURE_GROUPS, WindowFeatureExtractor


def test_feature_names_match_transformed_width() -> None:
    extractor = WindowFeatureExtractor(("pressure", "temperature"), history_points=3)
    windows = np.arange(12, dtype=np.float32).reshape(2, 3, 2)

    transformed = extractor.transform_windows(windows)

    assert len(FEATURE_GROUPS) == 7
    assert transformed.shape == (2, len(extractor.feature_names))
