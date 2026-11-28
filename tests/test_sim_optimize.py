from gx_tonematcher.audio.clips import synthesize_di
from gx_tonematcher.audio.io import AudioSession
from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.optimize.orchestrator import OptimizeConfig, OptimizationOrchestrator
from gx_tonematcher.params.schema import ParameterSchema, default_schema_path


def test_simulated_optimizer_improves_loss():
    schema = ParameterSchema.load(default_schema_path())
    schema.slot_map = {
        "drive": None,
        "amp": 1,
        "peq1": None,
        "peq2": None,
        "geq": None,
    }
    for p in schema.parameters:
        p.enabled = p.slot_role == "amp"

    di = synthesize_di(48000, 1.0, seed=7)
    baker = AudioSession(
        sample_rate=48000,
        simulate=True,
        sim_gain_db=0.6,
        sim_bass_db=-0.6,
        sim_treble_db=0.8,
    )
    target = baker.play_record(di, latency_samples=0).wet[: len(di)]

    midi = GxMidiDevice(config=DeviceConfig(simulate=True))
    midi.open()
    audio = AudioSession(sample_rate=48000, simulate=True)
    starting = {p.id: float((p.raw_min + p.raw_max) / 2) for p in schema.parameters}
    orch = OptimizationOrchestrator(
        schema,
        midi,
        audio,
        dry=di,
        target=target,
        latency_samples=0,
        starting_values=starting,
        config=OptimizeConfig(
            stage1_evals=18,
            stage2_evals=0,
            patience=40,
            popsize=6,
            sigma0=0.35,
            seed=3,
        ),
    )
    result = orch.run()
    midi.close()
    assert result.history
    assert result.best_loss <= result.history[0].loss + 1e-9
    # Should make meaningful progress toward the baked target coloration
    assert result.best_loss < result.history[0].loss * 0.95
