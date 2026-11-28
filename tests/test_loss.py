import numpy as np

from gx_tonematcher.dsp.loss import compute_loss


def test_identical_signals_near_zero_loss():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.2, size=48000).astype(np.float32)
    breakdown = compute_loss(x, x, sample_rate=48000)
    assert breakdown.total < 1e-6


def test_different_signals_higher_loss():
    rng = np.random.default_rng(1)
    a = rng.normal(0, 0.2, size=24000).astype(np.float32)
    b = rng.normal(0, 0.2, size=24000).astype(np.float32)
    same = compute_loss(a, a, sample_rate=48000).total
    diff = compute_loss(a, b, sample_rate=48000).total
    assert diff > same
