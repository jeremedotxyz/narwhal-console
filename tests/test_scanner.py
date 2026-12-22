import math
import time

import pytest

from narwhal_console.scanner import DEFAULT_PARAMS, MockScanner, ScannerError


@pytest.fixture
def scanner():
    s = MockScanner(seed=1)
    s.start()
    yield s
    s.close()


def test_initial_state_safe(scanner):
    st = scanner.status()
    assert st["state"] == "SAFE" and not st["emitting"] and st["simulated"]
    assert st["params"] == DEFAULT_PARAMS


def test_interlock_ordering(scanner):
    with pytest.raises(ScannerError):
        scanner.command("start_scan")
    with pytest.raises(ScannerError):
        scanner.command("emit_on")
    scanner.command("arm")
    with pytest.raises(ScannerError):
        scanner.command("arm")  # already armed
    scanner.command("start_scan")
    assert scanner.status()["state"] == "SCANNING"
    assert scanner.status()["emitting"]
    scanner.command("disarm")
    st = scanner.status()
    assert st["state"] == "SAFE" and not st["emitting"]


def test_param_validation(scanner):
    scanner.command("arm")
    with pytest.raises(ScannerError):
        scanner.command("set_params", {"range_max_m": 100})
    with pytest.raises(ScannerError):
        scanner.command("set_params", {"bogus": 1})
    with pytest.raises(ScannerError):
        scanner.command("set_params", {"range_min_m": 25})  # above max
    scanner.command("set_params", {"tilt_deg": -12.5, "pulse_energy": 8})
    p = scanner.status()["params"]
    assert p["tilt_deg"] == -12.5 and p["pulse_energy"] == 8


def test_emission_produces_points(scanner):
    scanner.command("arm")
    scanner.command("set_params", {"rep_rate_hz": 20000})
    scanner.command("start_scan")
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and scanner.status()["counters"]["points_emitted"] < 100:
        time.sleep(0.05)
    st = scanner.status()
    assert st["counters"]["points_emitted"] >= 100
    assert st["counters"]["packets_sent"] >= 1
    pt = scanner.recent[-1]
    assert math.isfinite(pt.x) and math.isfinite(pt.z)
    assert pt.quality & 0x20  # SIMULATED flag
    live = scanner.live()
    assert live["points_per_s"] > 1000


def test_no_emission_when_safe(scanner):
    time.sleep(0.3)
    assert scanner.status()["counters"]["points_emitted"] == 0
