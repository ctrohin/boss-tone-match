# GX ToneMatcher

Desktop app that automates closed-loop guitar tone matching on a **Boss GX-10** or **Boss GX-100** over USB audio and USB MIDI SysEx.

Given a **target tone** reference and a **ballpark starting patch**, the app plays a dry guitar DI into the hardware, captures the processed output, scores spectral similarity, and iteratively tunes patch parameters in temporary RAM via Roland `DT1` messages.

## Features (v0.1)

- Auto-detect / manual select GX USB audio + MIDI
- Round-trip latency calibration (click + cross-correlation)
- Target tone load/trim and bundled or custom dry DI
- Bounded continuous-parameter tuning (amp voicing → post-EQ) with **CMA-ES**
- Live loss curve, pause/stop, A/B audition, JSON export
- **Simulate mode** for UI/optimizer development without hardware

## Requirements

- Windows / macOS / Linux
- Python 3.11+
- Boss GX-10 or GX-100 (optional if using Simulate)
- USB audio + USB MIDI drivers from Boss/Roland

## Install

```bash
cd boss-tone-match
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

## Run

```bash
python -m gx_tonematcher
```

### First-run workflow

1. **Setup & Calibration** — pick MIDI/audio devices (or enable Simulate), run **Calibrate Latency**.
2. **Tone & Patch** — load target WAV (or use synthetic), confirm DI, click **Detect from GX Patch** (or map slots manually) for OD/Distortion · AIRD Preamp · PEQ×2 · GEQ, unlock groups.
3. Put your ballpark patch on the GX **temporary** memory; mute the physical guitar input.
4. **Optimize** — Start. Watch loss / best loss. Pause or Stop anytime (best-so-far is kept).
5. **Review & Export** — A/B audition, apply best to temp RAM, export JSON report.

## Architecture

| Module | Role |
|--------|------|
| `midi/` | Port enum, identity, paced `DT1` writes, Roland checksum |
| `params/` | Schema registry (OD/Dist · amp · 2×PEQ · GEQ → SysEx addresses) |
| `audio/` | Device I/O, latency calibration, DI/target loading |
| `dsp/` | Loudness-aligned multi-resolution STFT loss |
| `optimize/` | Two-stage CMA-ES orchestrator + checkpointing |
| `ui/` | PySide6 setup → tone → optimize → review flow |

### SysEx notes

- Model ID: `00 00 00 00 0B`
- Temporary patch base: `10 00 00 00`
- FX slot *n* (1-based): `10 00 11 00 + (n-1)·00 00 02 00`
- FX continuous params: `INTEGER4x4` nibbles with offset `32768`
- Checksum: `(128 - (Σ address+data mod 128)) mod 128`
- Writes target **temporary** memory only (no flash wear during search)

Default tunable set lives in `assets/schemas/default_params.json`:

| Role | Effect family | Stage | Defaults (slot) |
|------|---------------|-------|-----------------|
| `drive` | Overdrive / Distortion (`drive`, `tone`, `bottom`, `level`) | 1 | 1 |
| `amp` | AIRD Preamp (gain + tone stack) | 1 | 2 |
| `peq1` / `peq2` | Parametric EQ bands | 2 | 3 / 4 |
| `geq` | Graphic EQ 10-band gains | 2 | 5 |

Map slot indices in the UI to match your ballpark chain. OD/Distortion share the same continuous-parameter offsets.

## Tests

```bash
pytest -q
```

## Non-goals (v1)

- Blind discrete amp-model / cab / FX chain search
- Kemper / Neural / Helix profile conversion
- Zero-latency live play inside the optimizer loop

## License

MIT
