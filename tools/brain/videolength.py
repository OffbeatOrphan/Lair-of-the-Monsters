"""A video's length from its first bytes (#611): what a press of Best already read, so a check asks for nothing more.

`seconds(data)` reads a Matroska file's Info (Duration) and an MP4's `mvhd`. None when the bytes do not hold it: an MP4
with its `moov` at the end, a file written to a pipe, or another container. An AVI is not read: past 1 GB its header can
count only its first part.
"""
import struct

SEGMENT, INFO, SCALE, DURATION, CLUSTER = 0x18538067, 0x1549A966, 0x2AD7B1, 0x4489, 0x1F43B675
EBML = b'\x1a\x45\xdf\xa3'


def _vint(data, at, marker):
    """(value, next position) of an EBML number: an id keeps its length marker, a size does not. A size of all ones is
    None (not known)."""
    first = data[at]
    length = 9 - first.bit_length()  # 0 gives 9: no valid number
    if length > 8 or at + length > len(data):
        raise IndexError(at)
    value = int.from_bytes(data[at:at + length], 'big')
    if marker:
        return value, at + length
    value &= (1 << 7 * length) - 1
    return (None if value == (1 << 7 * length) - 1 else value), at + length


def _matroska(data):
    at, scale, duration = 0, 1_000_000, None
    while at < len(data):
        name, at = _vint(data, at, True)
        size, at = _vint(data, at, False)
        if name == SEGMENT:  # its children follow
            continue
        if name == CLUSTER or size is None:  # the video itself: no Info before it
            return None
        if name != INFO:
            at += size
            continue
        end = at + size
        if end > len(data):
            return None
        while at < end:
            name, at = _vint(data, at, True)
            size, at = _vint(data, at, False)
            value = data[at:at + size]
            if name == SCALE:
                scale = int.from_bytes(value, 'big')
            elif name == DURATION:
                duration = struct.unpack('>f' if size == 4 else '>d', value)[0]
            at += size
        return duration and duration * scale / 1e9
    return None


def _boxes(data, at, end):
    """(name, start of its content, its end) of each MP4 box from `at`; a box may end past the data."""
    while at + 8 <= min(end, len(data)):
        size, name, head = int.from_bytes(data[at:at + 4], 'big'), data[at + 4:at + 8], 8
        if size == 1:
            size, head = int.from_bytes(data[at + 8:at + 16], 'big'), 16
        if size < head:  # 0: to the end of the file
            return
        yield name, at + head, at + size
        at += size


def _mp4(data):
    for name, start, end in _boxes(data, 0, len(data)):
        if name != b'moov':
            continue
        length = None
        for child, at, _ in _boxes(data, start, end):
            if child == b'mvex':  # in fragments: mvhd does not give the whole length
                return None
            if child == b'mvhd':
                scale, ticks = struct.unpack_from('>IQ', data, at + 20) if data[at] else struct.unpack_from('>II', data, at + 12)
                length = ticks / scale
        return length
    return None


def seconds(data):
    """The video's length in seconds, or None when its first bytes (`data`) do not give it."""
    try:
        length = _matroska(data) if data[:4] == EBML else _mp4(data) if data[4:8] == b'ftyp' else None
    except (IndexError, TypeError, ValueError, ZeroDivisionError, struct.error):  # cut short, or no such file
        return None
    return round(length, 1) if length and 0 < length < float('inf') else None
