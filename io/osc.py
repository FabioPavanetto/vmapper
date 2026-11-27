"""OSC 1.0 packet parsing/encoding (pure Python, no Qt).

Spec: https://opensoundcontrol.stanford.edu/spec-1_0.html
Supported type tags: i f s b T F N h d (others raise OscError).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any

BUNDLE_TAG = b"#bundle\x00"


class OscError(ValueError):
    """Malformed OSC packet."""


@dataclass(frozen=True)
class OscMessage:
    address: str
    args: tuple[Any, ...] = ()


def _pad4(n: int) -> int:
    return (n + 3) & ~3


def _read_string(data: bytes, pos: int) -> tuple[str, int]:
    end = data.find(b"\x00", pos)
    if end < 0:
        raise OscError("unterminated string")
    try:
        text = data[pos:end].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OscError("invalid utf-8") from exc
    nxt = pos + _pad4(end - pos + 1)
    if nxt > len(data):
        raise OscError("string padding past end")
    return text, nxt


def _take(data: bytes, pos: int, n: int) -> tuple[bytes, int]:
    if pos + n > len(data):
        raise OscError("truncated argument")
    return data[pos:pos + n], pos + n


def parse_message(data: bytes) -> OscMessage:
    address, pos = _read_string(data, 0)
    if not address.startswith("/"):
        raise OscError("address must start with '/'")
    if pos >= len(data):  # legacy: no type tag string
        return OscMessage(address)
    tags, pos = _read_string(data, pos)
    if not tags.startswith(","):
        raise OscError("missing type tag string")
    args: list[Any] = []
    for tag in tags[1:]:
        if tag == "i":
            raw, pos = _take(data, pos, 4)
            args.append(struct.unpack(">i", raw)[0])
        elif tag == "f":
            raw, pos = _take(data, pos, 4)
            args.append(struct.unpack(">f", raw)[0])
        elif tag == "h":
            raw, pos = _take(data, pos, 8)
            args.append(struct.unpack(">q", raw)[0])
        elif tag == "d":
            raw, pos = _take(data, pos, 8)
            args.append(struct.unpack(">d", raw)[0])
        elif tag == "s":
            text, pos = _read_string(data, pos)
            args.append(text)
        elif tag == "b":
            raw, pos = _take(data, pos, 4)
            size = struct.unpack(">I", raw)[0]
            blob, _ = _take(data, pos, size)
            pos += _pad4(size)
            if pos > len(data):
                raise OscError("blob padding past end")
            args.append(bytes(blob))
        elif tag == "T":
            args.append(True)
        elif tag == "F":
            args.append(False)
        elif tag == "N":
            args.append(None)
        else:
            raise OscError(f"unsupported type tag {tag!r}")
    return OscMessage(address, tuple(args))


def parse_packet(data: bytes, _depth: int = 0) -> list[OscMessage]:
    """Parse a message or (nested) bundle into a flat list of messages."""
    if _depth > 8:
        raise OscError("bundle nesting too deep")
    if data.startswith(BUNDLE_TAG):
        if len(data) < 16:
            raise OscError("bundle shorter than header")
        pos = 16  # tag + 64-bit timetag
        out: list[OscMessage] = []
        while pos < len(data):
            raw, pos = _take(data, pos, 4)
            size = struct.unpack(">I", raw)[0]
            if size % 4:
                raise OscError("bundle element size not multiple of 4")
            element, pos = _take(data, pos, size)
            out.extend(parse_packet(bytes(element), _depth + 1))
        return out
    return [parse_message(data)]


def _enc_string(text: str) -> bytes:
    raw = text.encode("utf-8") + b"\x00"
    return raw + b"\x00" * (_pad4(len(raw)) - len(raw))


def encode_message(address: str, *args: Any) -> bytes:
    tags = ","
    body = b""
    for a in args:
        if a is True:
            tags += "T"
        elif a is False:
            tags += "F"
        elif a is None:
            tags += "N"
        elif isinstance(a, int):
            if -2**31 <= a < 2**31:
                tags += "i"
                body += struct.pack(">i", a)
            else:
                tags += "h"
                body += struct.pack(">q", a)
        elif isinstance(a, float):
            tags += "f"
            body += struct.pack(">f", a)
        elif isinstance(a, str):
            tags += "s"
            body += _enc_string(a)
        elif isinstance(a, (bytes, bytearray)):
            tags += "b"
            body += struct.pack(">I", len(a)) + bytes(a) + b"\x00" * (_pad4(len(a)) - len(a))
        else:
            raise OscError(f"cannot encode {type(a).__name__}")
    return _enc_string(address) + _enc_string(tags) + body


def encode_bundle(messages: list[bytes], timetag: int = 1) -> bytes:
    out = BUNDLE_TAG + struct.pack(">Q", timetag)
    for m in messages:
        out += struct.pack(">I", len(m)) + m
    return out


# Typed accessors (mirror the original's int/bool/double conversion helpers).
def as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return None


def as_bool(value: Any) -> bool | None:
    f = as_float(value)
    return None if f is None else f > 0.5
