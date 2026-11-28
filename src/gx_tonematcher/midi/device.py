"""MIDI device enumeration, pacing, and DT1 writes for GX hardware."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

import mido

from gx_tonematcher.midi import sysex as sx

log = logging.getLogger(__name__)

GX_PORT_HINT = re.compile(r"GX[- ]?(10|100)", re.IGNORECASE)


@dataclass
class MidiPortInfo:
    name: str
    is_gx: bool


@dataclass
class DeviceConfig:
    inter_message_delay_s: float = 0.010
    settle_delay_s: float = 0.035
    identity_timeout_s: float = 1.5
    read_timeout_s: float = 2.0
    simulate: bool = False


@dataclass
class GxMidiDevice:
    """USB MIDI bridge with Roland SysEx pacing."""

    port_name: str | None = None
    device_id: int = sx.DEFAULT_DEVICE_ID
    config: DeviceConfig = field(default_factory=DeviceConfig)
    _out: mido.ports.BaseOutput | None = field(default=None, repr=False)
    _in: mido.ports.BaseInput | None = field(default=None, repr=False)
    _last_send: float = field(default=0.0, repr=False)
    _simulated_memory: dict[int, int] = field(default_factory=dict, repr=False)

    @staticmethod
    def list_ports() -> tuple[list[MidiPortInfo], list[MidiPortInfo]]:
        inputs = [
            MidiPortInfo(name=n, is_gx=bool(GX_PORT_HINT.search(n)))
            for n in mido.get_input_names()
        ]
        outputs = [
            MidiPortInfo(name=n, is_gx=bool(GX_PORT_HINT.search(n)))
            for n in mido.get_output_names()
        ]
        return inputs, outputs

    @classmethod
    def auto_detect_port(cls) -> str | None:
        _, outputs = cls.list_ports()
        for p in outputs:
            if p.is_gx:
                return p.name
        return outputs[0].name if outputs else None

    def open(self, port_name: str | None = None) -> None:
        if self.config.simulate:
            self.port_name = port_name or "SIMULATED GX-100"
            log.info("MIDI simulate mode — no hardware port opened")
            return
        name = port_name or self.port_name or self.auto_detect_port()
        if not name:
            raise RuntimeError("No MIDI output ports available")
        self.close()
        self._out = mido.open_output(name)
        inputs = mido.get_input_names()
        in_name = name if name in inputs else next(
            (n for n in inputs if GX_PORT_HINT.search(n)), None
        )
        if in_name:
            self._in = mido.open_input(in_name)
        self.port_name = name
        log.info("Opened MIDI out=%s in=%s", name, in_name)

    def close(self) -> None:
        if self._out is not None:
            try:
                self._out.close()
            except Exception:  # noqa: BLE001
                pass
            self._out = None
        if self._in is not None:
            try:
                self._in.close()
            except Exception:  # noqa: BLE001
                pass
            self._in = None

    def __enter__(self) -> GxMidiDevice:
        if self.port_name or self.config.simulate:
            self.open(self.port_name)
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.set_editor_mode(False)
        except Exception:  # noqa: BLE001
            pass
        self.close()

    def _pace(self) -> None:
        elapsed = time.perf_counter() - self._last_send
        wait = self.config.inter_message_delay_s - elapsed
        if wait > 0:
            time.sleep(wait)

    def send_raw(self, message: list[int]) -> None:
        self._pace()
        if self.config.simulate:
            self._last_send = time.perf_counter()
            return
        if self._out is None:
            raise RuntimeError("MIDI output not open")
        self._out.send(mido.Message("sysex", data=message[1:-1]))
        self._last_send = time.perf_counter()

    def send_dt1(
        self,
        address: tuple[int, int, int, int] | list[int],
        data: list[int] | bytes,
        *,
        settle: bool = False,
    ) -> None:
        if self.config.simulate:
            base = sx.addr_to_linear(tuple(int(x) & 0x7F for x in address))
            for i, b in enumerate(data):
                self._simulated_memory[base + i] = int(b) & 0x7F
            self._last_send = time.perf_counter()
            if settle:
                time.sleep(self.config.settle_delay_s)
            return
        msg = sx.build_dt1(address, data, device_id=self.device_id)
        self.send_raw(msg)
        if settle:
            time.sleep(self.config.settle_delay_s)

    def identify(self) -> sx.IdentityReply | None:
        if self.config.simulate:
            return sx.IdentityReply(
                device_id=self.device_id,
                family=(0x0B, 0x04),
                software_rev=(1, 0, 0, 0),
            )
        if self._in is None:
            return None
        self._drain_input()
        self.send_raw(sx.identity_request())
        deadline = time.perf_counter() + self.config.identity_timeout_s
        while time.perf_counter() < deadline:
            msg = self._in.poll()
            if msg is not None and msg.type == "sysex":
                full = [0xF0, *msg.data, 0xF7]
                reply = sx.parse_identity_reply(full)
                if reply is not None:
                    self.device_id = reply.device_id
                    return reply
            time.sleep(0.01)
        return None

    def set_editor_mode(self, enabled: bool) -> None:
        self.send_dt1(sx.ADDR_EDITOR_COMM_MODE, [1 if enabled else 0])

    def write_parameter_bytes(
        self,
        address: tuple[int, int, int, int],
        data: list[int],
        *,
        settle: bool = False,
    ) -> None:
        self.send_dt1(address, data, settle=settle)

    def write_many(
        self,
        updates: list[tuple[tuple[int, int, int, int], list[int]]],
        *,
        settle: bool = True,
    ) -> None:
        for i, (addr, data) in enumerate(updates):
            last = i == len(updates) - 1
            self.send_dt1(addr, data, settle=last and settle)

    def _drain_input(self) -> None:
        if self._in is None:
            return
        while self._in.poll() is not None:
            pass

    def _recv_dt1s(
        self,
        *,
        timeout_s: float,
        idle_s: float = 0.12,
        expected_addr: tuple[int, int, int, int] | None = None,
    ) -> list[sx.Dt1Reply]:
        """Collect DT1 replies until idle gap after the first reply (or timeout)."""
        if self._in is None:
            return []
        replies: list[sx.Dt1Reply] = []
        deadline = time.perf_counter() + timeout_s
        last_rx = None
        while time.perf_counter() < deadline:
            msg = self._in.poll()
            if msg is not None and msg.type == "sysex":
                full = [0xF0, *msg.data, 0xF7]
                reply = sx.parse_dt1_reply(full)
                if reply is None:
                    continue
                if expected_addr is not None and reply.address != tuple(expected_addr):
                    # Ignore unsolicited / unrelated DT1s (editor pushes, etc.)
                    continue
                replies.append(reply)
                last_rx = time.perf_counter()
                if expected_addr is not None:
                    # Exact single-record read — done
                    break
                continue
            if last_rx is not None and (time.perf_counter() - last_rx) >= idle_s:
                break
            time.sleep(0.005)
        return replies

    def rq1_records(
        self,
        address: tuple[int, int, int, int] | list[int],
        size: int,
        *,
        timeout_s: float | None = None,
    ) -> list[sx.Dt1Reply]:
        """Send RQ1 and return all address-tagged DT1 records the device emits."""
        addr_t = tuple(int(x) & 0x7F for x in address)
        addr_t = (addr_t[0], addr_t[1], addr_t[2], addr_t[3])
        if self.config.simulate:
            base = sx.addr_to_linear(addr_t)
            data = [self._simulated_memory.get(base + i, 0) for i in range(size)]
            return [sx.Dt1Reply(address=addr_t, data=data)]

        if self._in is None:
            raise RuntimeError("MIDI input not open — cannot RQ1 read")
        self._drain_input()
        time.sleep(0.02)
        self.send_raw(sx.build_rq1(addr_t, size, device_id=self.device_id))
        return self._recv_dt1s(
            timeout_s=timeout_s or self.config.read_timeout_s,
            expected_addr=None,  # multi-record responses use various addresses
        )

    def read_memory(
        self,
        address: tuple[int, int, int, int] | list[int],
        size: int,
        *,
        chunk_size: int = 16,
        allow_partial: bool = False,
    ) -> list[int]:
        """RQ1 read preferring an exact-address DT1 at ``address``."""
        del chunk_size  # kept for call-site compat
        addr_t = tuple(int(x) & 0x7F for x in address)
        addr_t = (addr_t[0], addr_t[1], addr_t[2], addr_t[3])
        if self.config.simulate:
            base = sx.addr_to_linear(addr_t)
            return [self._simulated_memory.get(base + i, 0) for i in range(size)]

        if self._in is None:
            raise RuntimeError("MIDI input not open — cannot RQ1 read")

        self._drain_input()
        time.sleep(0.02)
        self.send_raw(sx.build_rq1(addr_t, size, device_id=self.device_id))
        # Prefer exact address match; never accept unrelated DT1s as data
        exact = self._recv_dt1s(
            timeout_s=self.config.read_timeout_s,
            expected_addr=addr_t,
        )
        if exact:
            data = list(exact[0].data)
            if len(data) < size:
                data = data + [0] * (size - len(data))
            return data[:size]

        # Multi-record fallback: take the record whose address matches
        self._drain_input()
        time.sleep(0.03)
        self.send_raw(sx.build_rq1(addr_t, max(size, 0x100), device_id=self.device_id))
        records = self._recv_dt1s(timeout_s=self.config.read_timeout_s)
        for rec in records:
            if rec.address == addr_t:
                data = list(rec.data)
                if len(data) < size:
                    data = data + [0] * (size - len(data))
                return data[:size]

        if allow_partial:
            return []
        raise TimeoutError(
            f"No DT1 reply for RQ1 at {[hex(x) for x in addr_t]} size={size}"
        )
