# Narwhal Console

**A control console for underwater LiDAR scanners — with a built-in simulator.**

Narwhal Console is the operator interface for NEREID-class subsea LiDAR sensors. It provides scanner arming, emission and beam-steering controls, mission record markers, live telemetry and a point-return display, all behind a loopback web GUI. The bundled backend is a **simulated scanner**: it enforces real operational interlocks, generates spec-conformant [NWP1](https://github.com/jeremedotxyz/narwhal-two-plus/blob/main/docs/protocol.md) datagrams, and can stream them to any NWP1 receiver — including [Narwhal Topo](https://github.com/jeremedotxyz/narwhal-topo).

**Status: v0.1.0 engineering reference. Simulated backend only — no physical hardware is driven or represented.**

## Run it

Python 3.10+, no third-party dependencies.

```bash
git clone https://github.com/jeremedotxyz/narwhal-console.git
cd narwhal-console
PYTHONPATH=src python3 -m narwhal_console serve --port 8770
```

Open **http://127.0.0.1:8770/**.

### Stream simulated scans into Narwhal Topo

```bash
# Terminal 1: topo receiver
cd narwhal-topo && PYTHONPATH=src python3 -m narwhal_topo serve --port 8766 --udp-port 53200

# Terminal 2: console driving the simulated scanner
cd narwhal-console && PYTHONPATH=src python3 -m narwhal_console serve --port 8770 --udp-target 127.0.0.1:53200
```

Arm → Start scan in the console, then **Capture buffered points** in the Topo workbench to reconstruct the simulated seabed returns.

## What is implemented

| Capability | Behavior |
|---|---|
| Operational state machine | SAFE → ARMED → SCANNING with enforced interlocks (no emission while safed, no re-arm while active) |
| Emission controls | Start/stop scan, record markers; rep rate, range gates and pulse energy within calibrated limits |
| Beam steering | Scan rate, field of regard and tilt; mirror angle telemetry |
| Simulated sensor | Synthetic seabed returns at up to 20 kHz rep rate, triangle mirror sweep, die-temperature model |
| NWP1 output | Spec-conformant datagrams (header, 40-byte records, CRC-32) streamable over UDP |
| Telemetry | Points/s, packet rate, scan lines, sequence, uptime, temperatures, supply voltage |
| Event log | Timestamped command accepts/rejects and link events |
| Live display | Fan view, plan view and rate history of buffered returns |

## API

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/status` | GET | Full scanner state, params, link telemetry, counters, recent events |
| `/api/live` | GET | High-rate snapshot: emission state, mirror angle, instantaneous rates |
| `/api/points?n=` | GET | Recent buffered returns (x, y, z, intensity, quality) |
| `/api/command` | POST | `{command, params}` — see below |

Commands: `arm`, `disarm`, `emit_on`, `emit_off`, `start_scan`, `stop_scan`, `record_start`, `record_stop`, `set_params`, `park_mirror`. Parameter limits are declared by the scanner and returned in `/api/status.param_limits`; the simulator rejects out-of-range or cross-invalid values (`range_min_m` < `range_max_m`).

## Boundaries

- The scanner is **simulated**. Command acceptance proves interlock logic, not hardware behavior.
- NWP1 is a data protocol with **no command channel**; real-sensor command transport (and safety certification) is future work documented in the [narwhal-two-plus roadmap](https://github.com/jeremedotxyz/narwhal-two-plus/blob/main/docs/roadmap.md).
- All processing is loopback-only. The GUI cannot open sockets; the browser talks to the local Python service exclusively.

## Development

```bash
PYTHONPATH=src python3 -m pytest
```

Tests cover the NWP1 encoder layout/CRC, the scanner state machine and interlocks, parameter validation, emission output, and the HTTP API.
