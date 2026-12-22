import math
import struct
import zlib

from narwhal_console.protocol import (
    HEADER, MAGIC, RECORD, VERSION, Point, Q_SIMULATED, encode_packet, encode_stream,
)


def make_point(i=0, **kw):
    base = dict(
        timestamp_ns=1234 + i, x=1.0, y=-0.5, z=7.0, range_tx_m=7.1,
        angle_rad=0.1, intensity=4000, quality=Q_SIMULATED, line_id=3,
    )
    base.update(kw)
    return Point(**base)


def test_packet_roundtrip_layout():
    data = encode_packet(7, [make_point(0), make_point(1, x=2.0)])
    magic, seq, count, version = struct.unpack_from("<4sIHH", data)
    assert magic == MAGIC and seq == 7 and count == 2 and version == VERSION
    assert len(data) == 12 + 2 * 40 + 4
    assert zlib.crc32(data[:-4]) & 0xFFFFFFFF == struct.unpack("<I", data[-4:])[0]
    t, x, y, z, r, a, inten, q, lid, status, res = RECORD.unpack_from(data, 12)
    import pytest
    assert t == 1234 and inten == 4000 and q == Q_SIMULATED and lid == 3
    assert status == 0 and res == 0
    for got, want in ((x, 1.0), (y, -0.5), (z, 7.0), (r, 7.1), (a, 0.1)):
        assert got == pytest.approx(want, abs=1e-6)


def test_count_bounds():
    for n in (0, 33):
        try:
            encode_packet(0, [make_point() for _ in range(n)])
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted {n} points")


def test_stream_chunks_and_sequences():
    points = [make_point(i) for i in range(70)]
    packets = list(encode_stream(100, points, per_packet=32))
    sizes = []
    seqs = []
    for seq, datagram in packets:
        seqs.append(seq)
        sizes.append(struct.unpack_from("<H", datagram, 8)[0])
    assert sizes == [32, 32, 6]
    assert seqs == [100, 101, 102]


def test_reserved_and_nan_fields_encode():
    nan_point = make_point(x=math.nan, y=math.nan, z=math.nan, range_tx_m=math.nan,
                           quality=0x0001)
    data = encode_packet(0, [nan_point])
    assert len(data) == 12 + 40 + 4
