"""NWP1 wire-format encoder for simulated scanner output.

Mirrors the host reference specification in narwhal-two-plus docs/protocol.md:
little-endian header + 40-byte point records + CRC-32 trailer. This module only
*produces* datagrams; decoding lives in narwhal-topo.
"""
import math
import struct
import zlib
from dataclasses import dataclass

MAGIC = b"NWP1"
VERSION = 1
MAX_POINTS_PER_PACKET = 32

HEADER = struct.Struct("<4sIHH")
RECORD = struct.Struct("<QfffffHHIHH")

# Quality flag bits (subset relevant to emission).
Q_NO_RETURN = 0x0001
Q_OUT_OF_RANGE = 0x0002
Q_SATURATED = 0x0004
Q_INVALID_DELAY = 0x0008
Q_UNSYNCED = 0x0010
Q_SIMULATED = 0x0020


@dataclass(frozen=True)
class Point:
    timestamp_ns: int
    x: float
    y: float
    z: float
    range_tx_m: float
    angle_rad: float
    intensity: int
    quality: int
    line_id: int
    status: int = 0


def encode_packet(sequence: int, points: list[Point]) -> bytes:
    """Encode 1-32 point records into one NWP1 datagram."""
    if not 1 <= len(points) <= MAX_POINTS_PER_PACKET:
        raise ValueError("NWP1 packet requires 1-32 points")
    body = bytearray()
    body += HEADER.pack(MAGIC, sequence & 0xFFFFFFFF, len(points), VERSION)
    for p in points:
        body += RECORD.pack(
            p.timestamp_ns & 0xFFFFFFFFFFFFFFFF,
            p.x, p.y, p.z, p.range_tx_m, p.angle_rad,
            int(p.intensity) & 0xFFFF, p.quality & 0xFFFF,
            p.line_id & 0xFFFFFFFF, p.status & 0xFFFF, 0,
        )
    crc = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    return bytes(body) + struct.pack("<I", crc)


def encode_stream(sequence_start: int, points: list[Point], per_packet: int = MAX_POINTS_PER_PACKET):
    """Yield (sequence, datagram) pairs chunking points into NWP1 packets."""
    if not 1 <= per_packet <= MAX_POINTS_PER_PACKET:
        raise ValueError("per_packet out of range")
    seq = sequence_start
    for i in range(0, len(points), per_packet):
        chunk = points[i:i + per_packet]
        if chunk:
            yield seq, encode_packet(seq, chunk)
            seq = (seq + 1) & 0xFFFFFFFF
    return seq
