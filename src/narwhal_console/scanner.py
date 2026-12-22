"""Simulated NEREID-class underwater LiDAR scanner.

Models the operational state machine and telemetry of the concept sensor while
emitting spec-conformant NWP1 datagrams. No physical hardware is represented;
every value marked simulated is synthetic.
"""
import math
import random
import socket
import threading
import time
from collections import deque

from .protocol import Point, Q_SIMULATED, Q_UNSYNCED, encode_stream

TICK_HZ = 20
MAX_RECENT_POINTS = 4000

PARAM_LIMITS = {
    "range_max_m": (5.0, 30.0),
    "range_min_m": (0.5, 10.0),
    "rep_rate_hz": (1000, 20000),
    "scan_rate_dps": (5.0, 120.0),
    "field_of_regard_deg": (10.0, 60.0),
    "tilt_deg": (-30.0, 30.0),
    "pulse_energy": (1, 10),
}

DEFAULT_PARAMS = {
    "range_max_m": 20.0,
    "range_min_m": 1.0,
    "rep_rate_hz": 5000,
    "scan_rate_dps": 30.0,
    "field_of_regard_deg": 30.0,
    "tilt_deg": 0.0,
    "pulse_energy": 5,
}


class ScannerError(ValueError):
    pass


class MockScanner:
    """Thread-safe simulated scanner. Commands are validated state transitions."""

    def __init__(self, udp_target=None, seed=532):
        self._lock = threading.Lock()
        self._rng = random.Random(seed)
        self._stop = threading.Event()
        self._thread = None
        self._udp = None
        self._udp_target = udp_target
        self._seq = 0
        self._mirror_angle = 0.0          # rad, triangle sweep across FoR
        self._mirror_dir = 1.0
        self._uptime_s = 0.0
        self._emit_phase = 0.0
        # Operational state
        self.state = "SAFE"               # SAFE -> ARMED -> SCANNING
        self.emitting = False
        self.recording = False
        self.params = dict(DEFAULT_PARAMS)
        self.link = {
            "mode": "SIMULATED",
            "scanner_id": "NEREID-532-SIM",
            "firmware": "sim-0.1.0",
            "uptime_s": 0.0,
            "die_temp_c": 12.5,
            "supply_v": 24.1,
            "mirror_temp_c": 11.8,
        }
        self.counters = {
            "packets_sent": 0, "points_emitted": 0, "points_dropped": 0,
            "scan_lines": 0, "commands_accepted": 0, "commands_rejected": 0,
        }
        self.recent = deque(maxlen=MAX_RECENT_POINTS)
        self.events = deque(maxlen=200)
        self._log("link", "simulated scanner online")

    # ---- lifecycle -----------------------------------------------------

    def start(self):
        if self._udp_target:
            host, port = self._udp_target
            self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        if self._udp:
            self._udp.close()

    # ---- commands ------------------------------------------------------

    def command(self, name, params=None):
        """Apply a named control command. Returns a result dict."""
        params = params or {}
        with self._lock:
            try:
                result = self._apply(name, params)
            except ScannerError as e:
                self.counters["commands_rejected"] += 1
                self._log("reject", f"{name}: {e}")
                raise
            self.counters["commands_accepted"] += 1
            self._log("command", f"{name} accepted")
            return result

    def _apply(self, name, params):
        if name == "arm":
            if self.state != "SAFE":
                raise ScannerError(f"cannot arm from {self.state}")
            self.state = "ARMED"
        elif name == "disarm":
            self.state = "SAFE"
            self.emitting = False
            self.recording = False
        elif name == "emit_on":
            if self.state != "ARMED":
                raise ScannerError("emission requires ARMED state")
            self.emitting = True
        elif name == "emit_off":
            self.emitting = False
        elif name == "start_scan":
            if self.state != "ARMED":
                raise ScannerError("scan requires ARMED state")
            self.state = "SCANNING"
            self.emitting = True
        elif name == "stop_scan":
            if self.state == "SCANNING":
                self.state = "ARMED"
            self.emitting = False
        elif name == "record_start":
            if self.state == "SAFE":
                raise ScannerError("recording requires armed scanner")
            self.recording = True
        elif name == "record_stop":
            self.recording = False
        elif name == "set_params":
            self._set_params(params)
        elif name == "park_mirror":
            self._mirror_angle = 0.0
            self._mirror_dir = 1.0
        else:
            raise ScannerError(f"unknown command '{name}'")
        return {"command": name, "state": self.state, "emitting": self.emitting}

    def _set_params(self, params):
        for key, value in params.items():
            if key not in PARAM_LIMITS:
                raise ScannerError(f"unknown parameter '{key}'")
            lo, hi = PARAM_LIMITS[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ScannerError(f"parameter '{key}' must be numeric")
            if not lo <= value <= hi:
                raise ScannerError(f"parameter '{key}' outside [{lo}, {hi}]")
            if key == "range_min_m" and value >= self.params["range_max_m"]:
                raise ScannerError("range_min_m must be below range_max_m")
            if key == "range_max_m" and value <= self.params["range_min_m"]:
                raise ScannerError("range_max_m must be above range_min_m")
            self.params[key] = value

    # ---- telemetry -----------------------------------------------------

    def status(self):
        with self._lock:
            return {
                "simulated": True,
                "state": self.state,
                "emitting": self.emitting,
                "recording": self.recording,
                "params": dict(self.params),
                "param_limits": {k: list(v) for k, v in PARAM_LIMITS.items()},
                "link": dict(self.link, uptime_s=round(self._uptime_s, 1)),
                "counters": dict(self.counters),
                "recent_points": len(self.recent),
            }

    def live(self):
        with self._lock:
            return {
                "state": self.state,
                "emitting": self.emitting,
                "recording": self.recording,
                "mirror_angle_deg": round(math.degrees(self._mirror_angle), 2),
                "points_per_s": self._instant_pps,
                "packets_per_s": self._instant_ppkt,
                "scan_lines": sum(self._lines_window) if self._lines_window else 0,
                "sequence": self._seq,
            }

    def events_tail(self, n=50):
        with self._lock:
            return list(self.events)[-n:]

    def _log(self, kind, message):
        self.events.append({"t": time.time(), "kind": kind, "message": message})

    # ---- simulation loop ------------------------------------------------

    _instant_pps = 0.0
    _instant_ppkt = 0.0
    _lines_window = None

    def _loop(self):
        self._lines_window = deque(maxlen=TICK_HZ * 5)
        last = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            dt = min(now - last, 0.25)
            last = now
            self._tick(dt)
            time.sleep(1.0 / TICK_HZ)

    def _tick(self, dt):
        with self._lock:
            self._uptime_s += dt
            self.link["uptime_s"] = self._uptime_s
            # Mirror sweeps a triangle wave across the field of regard.
            half = math.radians(self.params["field_of_regard_deg"]) / 2
            speed = math.radians(self.params["scan_rate_dps"])
            step = speed * dt * self._mirror_dir
            self._mirror_angle += step
            if self._mirror_angle >= half:
                self._mirror_angle, self._mirror_dir = half, -1.0
                self._lines_window.append(1)
                self.counters["scan_lines"] += 1
            elif self._mirror_angle <= -half:
                self._mirror_angle, self._mirror_dir = -half, 1.0
                self._lines_window.append(1)
                self.counters["scan_lines"] += 1

            emitting = self.emitting and self.state in ("ARMED", "SCANNING")
            # Die temperature model: warms under emission, cools otherwise.
            target = 34.0 if emitting else 12.5
            self.link["die_temp_c"] += (target - self.link["die_temp_c"]) * min(1.0, dt / 20.0)
            self.link["die_temp_c"] = round(self.link["die_temp_c"], 2)

            if not emitting:
                self._instant_pps *= 0.9
                self._instant_ppkt *= 0.9
                return

            # Generate returns for this tick at the configured rep rate.
            pps = self.params["rep_rate_hz"]
            count = max(1, int(round(pps * dt)))
            points = [self._make_point(i, pps) for i in range(count)]
            seq0 = self._seq
            packets = list(encode_stream(seq0, points))
            sent = 0
            for seq, datagram in packets:
                if self._udp is not None:
                    try:
                        self._udp.sendto(datagram, self._udp_target)
                        sent += 1
                    except OSError:
                        pass
            self._seq = (seq0 + len(packets)) & 0xFFFFFFFF
            self.counters["points_emitted"] += len(points)
            self.counters["packets_sent"] += sent if self._udp is not None else len(packets)
            self.recent.extend(points)
            self._instant_pps = self._instant_pps * 0.7 + pps * 0.3
            self._instant_ppkt = self._instant_ppkt * 0.7 + (pps / 32.0) * 0.3

    def _make_point(self, i, rep_rate_hz):
        p = self.params
        half = math.radians(p["field_of_regard_deg"]) / 2
        # Mirror angle at this return within the tick.
        frac = (i + 0.5) / max(1, int(rep_rate_hz / TICK_HZ))
        angle = self._mirror_angle + math.radians(p["scan_rate_dps"]) * frac * self._mirror_dir / TICK_HZ
        angle = max(-half, min(half, angle))
        # Synthetic seabed: gentle slope + ripple + noise, in sensor frame.
        seabed = (7.5
                  + 0.06 * math.degrees(angle)
                  + 0.35 * math.sin(math.degrees(angle) * 0.35)
                  + self._rng.uniform(-0.08, 0.08))
        r = seabed + self._rng.uniform(0.0, 0.4)
        r = max(p["range_min_m"], min(p["range_max_m"], r))
        # Sensor frame: +X starboard, +Y down, +Z forward. Tilt tips the fan.
        tilt = math.radians(p["tilt_deg"])
        x = r * math.sin(angle)
        z = r * math.cos(angle)
        y = -r * math.sin(tilt) * math.cos(angle) + self._rng.uniform(-0.02, 0.02)
        # Points beyond max range or in the near blind zone become flagged returns.
        quality = Q_SIMULATED
        if self._rng.random() < 0.002:
            quality |= Q_UNSYNCED
        intensity = int(max(0, min(65535, 12000 * p["pulse_energy"] / 5 * (1.0 - r / p["range_max_m"] * 0.5))))
        return Point(
            timestamp_ns=int(time.monotonic() * 1e9) & 0xFFFFFFFFFFFFFFFF,
            x=round(x, 4), y=round(y, 4), z=round(z, 4),
            range_tx_m=round(r, 4), angle_rad=round(angle, 6),
            intensity=intensity, quality=quality,
            line_id=self.counters["scan_lines"] & 0xFFFFFFFF,
        )
