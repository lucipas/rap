"""Framing for RAP (the Reticulum App Protocol).

Every RAP message is one frame: a fixed 5-byte header followed by a body.

    0        1        2        3        4        5 ...
    +--------+--------+--------+--------+--------+------------------+
    | version|  type  | flags  | body length (uint16, BE) | body ... |
    +--------+--------+--------+--------+--------+------------------+

    version: protocol version, currently 1. A peer that sees a version
        it does not understand MUST drop the frame, not guess.
    type: message type (see MSG_*). 0x00 is reserved.
    flags: bit 0 (0x01) body is encrypted, bit 1 (0x02) frame is signed.
    body length: length of the body in bytes, excluding the header and
        excluding a signature trailer. Max 65535.
    body: message payload, format depends on `type`.

Signed frames: when FLAG_SIGNED is set, a 64-byte Ed25519 signature is
appended after the body. It is NOT counted in body length. The signature
covers header + body. Verify it before parsing the body.

Encrypted frames: when FLAG_ENCRYPTED is set, the body is opaque bytes;
framing does not interpret it.

Size: a Reticulum packet carries ~500 bytes by default, so a frame sent
as a single packet must stay under that. Larger bodies go over
RNS.Resource, or the app chunks them itself.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

VERSION = 1
HEADER_LEN = 5
HEADER_STRUCT = struct.Struct(">BBBH")  # version, type, flags, body length
MAX_BODY_LEN = 0xFFFF
SIGNATURE_LEN = 64
# Conservative single-packet ceiling: Reticulum's default MTU is ~500 bytes.
SINGLE_PACKET_MAX = 500

FLAG_ENCRYPTED = 0x01
FLAG_SIGNED = 0x02

# Message types. 0x00 reserved; 0xF0-0xFF reserved for experiments.
MSG_PING = 0x01
MSG_PONG = 0x02
MSG_DATA = 0x03


class FrameError(ValueError):
    """Raised when bytes do not form a valid RAP frame."""


@dataclass(frozen=True)
class Frame:
    version: int
    msg_type: int
    flags: int
    body: bytes
    signature: bytes = b""

    @property
    def encrypted(self) -> bool:
        return bool(self.flags & FLAG_ENCRYPTED)

    @property
    def signed(self) -> bool:
        return bool(self.flags & FLAG_SIGNED)


def pack(msg_type, body, *, version=VERSION, flags=0, signature=b""):
    """Encode a frame. `signature` must be 64 bytes iff FLAG_SIGNED is set."""
    if msg_type == 0x00:
        raise FrameError("message type 0x00 is reserved")
    if not 0 <= msg_type <= 0xFF:
        raise FrameError("message type out of range")
    if len(body) > MAX_BODY_LEN:
        raise FrameError(f"body too large: {len(body)} > {MAX_BODY_LEN}")
    if bool(flags & FLAG_SIGNED) != bool(signature):
        raise FrameError("signed flag and signature must go together")
    if len(signature) not in (0, SIGNATURE_LEN):
        raise FrameError("signature must be 64 bytes")
    header = HEADER_STRUCT.pack(version, msg_type, flags, len(body))
    return header + body + signature


def pack_signed(msg_type, body, signer, *, flags=0):
    """Encode a signed frame. `signer` is called with header + body and
    must return a 64-byte Ed25519 signature over exactly those bytes —
    the signature covers the header as transmitted (with FLAG_SIGNED
    set), not the unsigned header."""
    if msg_type == 0x00:
        raise FrameError("message type 0x00 is reserved")
    if not 0 <= msg_type <= 0xFF:
        raise FrameError("message type out of range")
    if len(body) > MAX_BODY_LEN:
        raise FrameError(f"body too large: {len(body)} > {MAX_BODY_LEN}")
    header_body = HEADER_STRUCT.pack(VERSION, msg_type, flags | FLAG_SIGNED, len(body)) + body
    signature = signer(header_body)
    if len(signature) != SIGNATURE_LEN:
        raise FrameError("signature must be 64 bytes")
    return header_body + signature


def unpack(data):
    """Decode one frame from bytes. Raises FrameError on anything invalid."""
    if len(data) < HEADER_LEN:
        raise FrameError(f"truncated header: {len(data)} < {HEADER_LEN}")
    version, msg_type, flags, body_len = HEADER_STRUCT.unpack(data[:HEADER_LEN])
    if version != VERSION:
        raise FrameError(f"unsupported version: {version}")
    if msg_type == 0x00:
        raise FrameError("message type 0x00 is reserved")
    end = HEADER_LEN + body_len
    if len(data) < end:
        raise FrameError(f"truncated body: need {end} bytes, got {len(data)}")
    signature = b""
    if flags & FLAG_SIGNED:
        if len(data) < end + SIGNATURE_LEN:
            raise FrameError("truncated signature")
        signature = data[end:end + SIGNATURE_LEN]
        end += SIGNATURE_LEN
    if len(data) != end:
        raise FrameError(f"trailing bytes: {len(data) - end} extra")
    return Frame(version, msg_type, flags, data[HEADER_LEN:HEADER_LEN + body_len], signature)
