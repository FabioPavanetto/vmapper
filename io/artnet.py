"""Art-Net ArtDMX parsing (pure Python, no Qt).

Layout (Art-Net 4 spec, ArtDMX):
  0-7  "Art-Net\\0"      8-9 OpCode (LE, 0x5000)   10-11 ProtVer (BE, >=14)
  12 Sequence           13 Physical               14 SubUni (hi nibble=subnet, lo=universe)
  15 Net (7 bit)        16-17 Length (BE, even)   18.. DMX data (<=512)

The reference application ignores datagrams shorter than 530 bytes; that
behaviour is kept as the default (`min_size=530`).
"""
from __future__ import annotations

import ipaddress
import struct
from dataclasses import dataclass

ARTNET_ID = b"Art-Net\x00"
OP_DMX = 0x5000
ARTNET_PORT = 6454
HEADER_SIZE = 18
FULL_PACKET_SIZE = HEADER_SIZE + 512


@dataclass(frozen=True)
class ArtDmx:
    sequence: int
    physical: int
    net: int
    subnet: int
    universe: int      # low nibble
    length: int
    data: bytes        # always padded/truncated to `length` bytes

    @property
    def port_address(self) -> int:
        """15-bit port address: net<<8 | subnet<<4 | universe."""
        return (self.net << 8) | (self.subnet << 4) | self.universe


def parse_artdmx(data: bytes, min_size: int = FULL_PACKET_SIZE) -> ArtDmx | None:
    """Return ArtDmx or None if the datagram is not an acceptable ArtDMX packet."""
    if len(data) < max(min_size, HEADER_SIZE):
        return None
    if data[:8] != ARTNET_ID:
        return None
    if struct.unpack_from("<H", data, 8)[0] != OP_DMX:
        return None
    if struct.unpack_from(">H", data, 10)[0] < 14:
        return None
    length = struct.unpack_from(">H", data, 16)[0]
    length = min(length, 512, len(data) - HEADER_SIZE)
    sub_uni = data[14]
    return ArtDmx(
        sequence=data[12],
        physical=data[13],
        net=data[15] & 0x7F,
        subnet=sub_uni >> 4,
        universe=sub_uni & 0x0F,
        length=length,
        data=bytes(data[HEADER_SIZE:HEADER_SIZE + length]),
    )


def encode_artdmx(port_address: int, dmx: bytes, sequence: int = 0, physical: int = 0) -> bytes:
    if not 0 <= port_address < 0x8000:
        raise ValueError("port address out of range")
    if len(dmx) > 512:
        raise ValueError("DMX payload > 512")
    payload = bytes(dmx) + b"\x00" * ((-len(dmx)) % 2)
    return (
        ARTNET_ID
        + struct.pack("<H", OP_DMX)
        + struct.pack(">H", 14)
        + bytes([sequence & 0xFF, physical & 0xFF, port_address & 0xFF, (port_address >> 8) & 0x7F])
        + struct.pack(">H", len(payload))
        + payload
    )


def in_subnet(sender: str, network: str) -> bool:
    """True if `sender` IPv4 lies in `network` ("a.b.c.d/n" or a single host).

    An empty `network` accepts everything.
    """
    if not network:
        return True
    try:
        ip = ipaddress.ip_address(sender)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip in ipaddress.ip_network(network, strict=False)
    except ValueError:
        return False
