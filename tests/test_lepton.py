import numpy as np

from pivoteye.node.hardware import assemble_lepton_frame


def pkt(line, seg_bits=0, value=30015, discard=False):
    """Packet with every pixel = value centi-K (30015 -> 27.0 C)."""
    b0 = (0x0F if discard else 0) | (seg_bits << 4)
    return bytes([b0, line, 0, 0]) + np.full(80, value, dtype=">u2").tobytes()


def segment(seg, value, number_at_20=None, skip_line=None):
    out = []
    for ln in range(60):
        if ln == skip_line:
            continue
        bits = (seg if number_at_20 is None else number_at_20) if ln == 20 else 0
        out.append(pkt(ln, bits, value))
    return out


def test_segment_number_arrives_at_line_20_and_all_rows_filled():
    packets = []
    for seg in (1, 2, 3, 4):
        packets += segment(seg, 29715 + seg * 100)  # 25, 26, 27, 28 C
    frame = assemble_lepton_frame(iter(packets))
    assert frame.shape == (120, 160)
    for seg in (1, 2, 3, 4):
        rows = frame[(seg - 1) * 30:seg * 30]
        assert np.allclose(rows, 24 + seg, atol=0.01)  # includes packets 0-19


def test_discarded_and_invalid_segments_are_dropped():
    packets = segment(1, 29815) + segment(2, 29815, number_at_20=0)  # invalid seg 0
    packets += [pkt(5, discard=True)] + segment(3, 29815) + segment(4, 29815)
    assert assemble_lepton_frame(iter(packets)) is None


def test_segment_with_missing_line_dropped_but_retry_completes():
    packets = segment(1, 29815) + segment(2, 29815, skip_line=33)
    packets += segment(2, 29815) + segment(3, 29815) + segment(4, 29815)
    assert assemble_lepton_frame(iter(packets)) is not None
