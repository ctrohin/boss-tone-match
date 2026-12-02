"""Shared tone-wizard block definitions."""

from __future__ import annotations

# (slot_role, form label, unlock checkbox label, default_checked)
BLOCK_DEFS: list[tuple[str, str, str, bool]] = [
    (
        "drive",
        "Overdrive / Distortion slot",
        "Stage 1 — OD/Distortion (drive / tone / bottom / level)",
        True,
    ),
    ("amp", "AIRD Preamp slot", "Stage 1 — AIRD Preamp (gain / tone stack)", True),
    ("peq1", "Parametric EQ 1 slot", "Stage 2 — Parametric EQ 1", True),
    ("peq2", "Parametric EQ 2 slot", "Stage 2 — Parametric EQ 2", True),
    ("geq", "Graphic EQ slot", "Stage 2 — Graphic EQ (10-band)", True),
]