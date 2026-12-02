from gx_tonematcher.audio.di_palette import (
    EIGHT_STRING_OPEN_HZ,
    build_eight_string_di_palette,
    palette_frequencies_hz,
)


def test_palette_has_sixteen_tones():
    freqs = palette_frequencies_hz()
    assert len(freqs) == 16
    for o, t in zip(EIGHT_STRING_OPEN_HZ, freqs[:8], strict=True):
        assert abs(o - t) < 0.02
    for o, t in zip(EIGHT_STRING_OPEN_HZ, freqs[8:], strict=True):
        assert abs(2 * o - t) < 0.05


def test_palette_audio_nonempty():
    di = build_eight_string_di_palette(44100)
    assert len(di) > 44100 * 2
    assert float(di.max()) <= 1.0