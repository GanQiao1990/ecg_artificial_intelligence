"""Regression tests for artifact-aware quality gating and unit propagation."""

import numpy as np
import pytest

from ecg_receiver.core.ecg_demo import fill_demo_buffer
from ecg_receiver.core.ecg_signal import compute_ecg_metrics, preprocess_for_llm
from ecg_receiver.core.llm_diagnosis import LLMDiagnosisClient


def _clean_demo() -> np.ndarray:
    np.random.seed(123)
    return np.asarray(fill_demo_buffer(12.0, bpm=72.0, sample_rate=500.0))


def _with_extreme_spike() -> np.ndarray:
    signal = _clean_demo()
    start = int(5.0 * 500.0)
    signal[start : start + 10] += 5000.0
    return signal


def _with_baseline_drift() -> np.ndarray:
    signal = _clean_demo()
    t = np.arange(signal.size) / 500.0
    return signal + 600.0 * np.sin(2.0 * np.pi * 0.3 * t + 0.2)


def _with_local_noise_burst() -> np.ndarray:
    signal = _clean_demo()
    start = int(4.0 * 500.0)
    rng = np.random.default_rng(9)
    signal[start : start + 500] += rng.normal(0.0, 250.0, 500)
    return signal


def test_clean_demo_remains_excellent_and_qrst_assessable():
    metrics = compute_ecg_metrics(_clean_demo(), 500.0)

    assert metrics["signal_quality_label"] == "Excellent"
    assert metrics["quality_flags"] == []
    assert metrics["qrst_status"] == "normal"


def test_short_clean_window_does_not_assess_qrst():
    np.random.seed(321)
    signal = np.asarray(fill_demo_buffer(4.0, bpm=72.0, sample_rate=500.0))
    metrics = compute_ecg_metrics(signal, 500.0)

    assert metrics["heart_rate_method"] == "qrs_peaks"
    assert metrics["qrst_status"] == "unavailable"
    assert metrics["qrst_reason"] == "insufficient_duration"


def test_extreme_spike_caps_quality_and_blocks_qrst():
    metrics = compute_ecg_metrics(_with_extreme_spike(), 500.0)

    assert metrics["signal_quality_label"] in {"Fair", "Poor"}
    assert "extreme_amplitude" in metrics["quality_flags"]
    assert metrics["qrst_status"] == "unavailable"
    assert metrics["qrst_scope"] == "unavailable"


def test_baseline_drift_caps_quality_and_blocks_qrst():
    metrics = compute_ecg_metrics(_with_baseline_drift(), 500.0)

    assert metrics["signal_quality_label"] in {"Fair", "Poor"}
    assert "baseline_drift" in metrics["quality_flags"]
    assert metrics["qrst_status"] == "unavailable"


def test_local_noise_burst_caps_quality_and_blocks_qrst():
    metrics = compute_ecg_metrics(_with_local_noise_burst(), 500.0)

    assert metrics["signal_quality_label"] in {"Fair", "Poor"}
    assert "local_noise" in metrics["quality_flags"]
    assert metrics["qrst_status"] == "unavailable"


def test_short_periodic_artifact_window_blocks_qrst():
    np.random.seed(7)
    signal = _clean_demo()[:1000] * 0.02
    rng = np.random.default_rng(7)
    times = np.arange(0.0, 2.0, 1.0 / 3.85)
    indices = np.round(times * 500.0).astype(int)
    signal[indices] += 170.0
    signal += rng.normal(0.0, 3.0, signal.size)

    metrics = compute_ecg_metrics(signal, 500.0)

    assert metrics["signal_quality_label"] in {"Fair", "Poor"}
    assert "periodic_artifact" in metrics["quality_flags"]
    assert metrics["heart_rate_method"] == "artifact_unresolved"
    assert metrics["heart_rate_bpm"] is None
    assert metrics["rhythm_label"] == "Undetermined"
    assert metrics["qrst_status"] == "unavailable"


def test_preprocess_uses_the_same_physical_units_as_live_metrics():
    signal_uv = _with_extreme_spike()
    counts = signal_uv / 12.2
    live = compute_ecg_metrics(counts, 500.0, uv_per_count=12.2)
    processed = preprocess_for_llm(counts, 500.0, uv_per_count=12.2)

    assert processed["signal_quality"] == live["signal_quality_label"]
    assert processed["peak_to_peak"] == pytest.approx(live["peak_to_peak"], abs=0.01)
    assert processed["qrst_status"] == live["qrst_status"]
    assert processed["quality_flags"] == live["quality_flags"]


def test_llm_client_forwards_uv_per_count():
    counts = _with_extreme_spike() / 12.2
    client = LLMDiagnosisClient(api_key="test-only", model_id="test-only")
    processed = client.preprocess_ecg_data(
        counts.tolist(), sample_rate=500.0, uv_per_count=12.2
    )

    assert processed["signal_quality"] in {"Fair", "Poor"}
    assert processed["peak_to_peak"] > 1000.0
    assert "extreme_amplitude" in processed["quality_flags"]
