"""Parameter schema models and registry loading."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gx_tonematcher.midi import sysex as sx


@dataclass
class ParameterDef:
    id: str
    label: str
    unique_name: str
    slot_role: str
    address_offset: int
    encoding: str
    ofs: int
    raw_min: int
    raw_max: int
    default_bounds: tuple[int, int]
    stage: int
    enabled: bool = True
    fx_type: str = ""
    fx_type_id: int | None = None
    init: Any = None

    def clamp(self, value: float) -> int:
        lo, hi = self.default_bounds
        return int(max(lo, min(hi, round(value))))

    def encode(self, display_value: float) -> list[int]:
        v = self.clamp(display_value)
        if self.encoding == "INTEGER4x4":
            return sx.encode_integer4x4(v, self.ofs)
        if self.encoding == "INTEGER1x7":
            return sx.encode_integer1x7(v, self.ofs)
        raise ValueError(f"Unsupported encoding: {self.encoding}")

    def resolve_address(self, slot_1based: int) -> tuple[int, int, int, int]:
        return sx.addr_add(sx.fx_slot_base(slot_1based), self.address_offset)


@dataclass
class ParameterSchema:
    version: int
    parameters: list[ParameterDef]
    default_slot_map: dict[str, int | None] = field(default_factory=dict)
    slot_map: dict[str, int | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.slot_map:
            self.slot_map = dict(self.default_slot_map)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParameterSchema:
        params = [
            ParameterDef(
                id=p["id"],
                label=p["label"],
                unique_name=p.get("unique_name", p["id"]),
                slot_role=p["slot_role"],
                address_offset=int(p["address_offset"]),
                encoding=p.get("encoding", "INTEGER4x4"),
                ofs=int(p.get("ofs", 32768)),
                raw_min=int(p["raw_min"]),
                raw_max=int(p["raw_max"]),
                default_bounds=tuple(p.get("default_bounds", [p["raw_min"], p["raw_max"]])),
                stage=int(p.get("stage", 1)),
                enabled=bool(p.get("enabled", True)),
                fx_type=p.get("fx_type", ""),
                fx_type_id=p.get("fx_type_id"),
                init=p.get("init"),
            )
            for p in data["parameters"]
        ]
        return cls(
            version=int(data.get("version", 1)),
            parameters=params,
            default_slot_map=dict(data.get("default_slot_map", {})),
        )

    @classmethod
    def load(cls, path: Path | str) -> ParameterSchema:
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    def enabled_for_stage(self, stage: int) -> list[ParameterDef]:
        return [
            p
            for p in self.parameters
            if p.enabled and p.stage == stage and self.slot_map.get(p.slot_role)
        ]

    def by_id(self, param_id: str) -> ParameterDef:
        for p in self.parameters:
            if p.id == param_id:
                return p
        raise KeyError(param_id)

    def build_dt1_updates(
        self, values: dict[str, float]
    ) -> list[tuple[tuple[int, int, int, int], list[int]]]:
        updates: list[tuple[tuple[int, int, int, int], list[int]]] = []
        for pid, value in values.items():
            param = self.by_id(pid)
            slot = self.slot_map.get(param.slot_role)
            if not slot:
                continue
            addr = param.resolve_address(int(slot))
            updates.append((addr, param.encode(value)))
        return updates


def default_schema_path() -> Path:
    # Prefer repo assets when running from source; fall back beside package.
    repo = Path(__file__).resolve().parents[3] / "assets" / "schemas" / "default_params.json"
    if repo.exists():
        return repo
    return Path(__file__).resolve().parents[1] / "data" / "default_params.json"
