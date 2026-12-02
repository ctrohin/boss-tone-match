from gx_tonematcher.audio.di_palette import (
    EIGHT_STRING_OPEN_HZ,
    PALETTE_FRETS,
    STRING_NAMES,
    build_eight_string_di_palette,
    palette_entries,
    palette_frequencies_hz,
)


def test_palette_has_thirty_two_tones():
    freqs = palette_frequencies_hz()
    assert len(freqs) == len(STRING_NAMES) * len(PALETTE_FRETS)
    assert len(palette_entries()) == 32

    idx = 0
    for open_hz in EIGHT_STRING_OPEN_HZ:
        for fret in PALETTE_FRETS:
            expected = open_hz * (2.0 ** (fret / 12.0))
            assert abs(freqs[idx] - expected) < 0.05
            idx += 1


def test_palette_audio_nonempty():
    di = build_eight_string_di_palette(44100)
    assert len(di) > 44100 * 3
    assert float(di.max()) <= 1.0