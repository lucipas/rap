"""Send and receive RAP frames over a Reticulum link.

A RapLink wraps one ``RNS.Link`` and speaks RAP frames on it:

- outgoing frames are packed with :mod:`rap.frame` and sent as link
  packets (encrypted by the link itself, per Reticulum);
- incoming packets are unpacked, and anything that is not a valid
  frame is dropped, never delivered to the app — that includes frames
  with an unknown protocol version (``rap.frame.unpack`` rejects them)
  and truncated or malformed bytes;
- when a frame carries FLAG_SIGNED, its signature is verified against
  the link's remote identity *before* the frame reaches the app, and
  unverifiable frames are dropped. The signature covers header + body,
  per the spec in FRAMING.md.

Signing outgoing frames needs the local identity: pass it in, and use
``send(..., sign=True)``. A link's remote identity is the peer's, so
the app never has to manage keys for verification itself.
"""

from __future__ import annotations

import threading

import RNS

from .frame import (
    FLAG_SIGNED,
    HEADER_LEN,
    Frame,
    FrameError,
    pack,
    pack_signed,
    unpack,
)


def make_destination(identity, direction, app_name, *aspects):
    """Create an RNS.Destination for a RAP app.

    ``direction`` is ``RNS.Destination.IN`` (listen) or
    ``RNS.Destination.OUT`` (connect); ``aspects`` name the app's
    service, e.g. ``make_destination(id, RNS.Destination.IN, "rap",
    "pingpong")``.
    """
    return RNS.Destination(identity, direction, RNS.Destination.SINGLE, app_name, *aspects)


class RapLink:
    """One Reticulum link carrying RAP frames.

    ``link`` is an ``RNS.Link``. ``identity`` is the local
    ``RNS.Identity`` used to sign outgoing frames when ``send`` is
    called with ``sign=True``; it may be omitted when the app never
    signs. ``established_callback`` / ``closed_callback`` are called
    with this RapLink when the link is established / torn down.
    """

    def __init__(self, link, identity=None, established_callback=None, closed_callback=None):
        self.link = link
        self.identity = identity
        self._frame_callback = None
        self._established = threading.Event()
        self._established_callback = established_callback
        self._closed_callback = closed_callback
        link.set_packet_callback(self._on_packet)
        link.set_link_established_callback(self._on_established)
        link.set_link_closed_callback(self._on_closed)
        if getattr(link, "status", None) == RNS.Link.ACTIVE:
            self._established.set()

    @property
    def remote_identity(self):
        """The peer's RNS.Identity, once the link is established."""
        return self.link.get_remote_identity()

    def set_frame_callback(self, callback):
        """Register ``callback(frame)`` for verified incoming frames."""
        self._frame_callback = callback

    def wait_established(self, timeout=None):
        """Wait for the link to be established. Returns True if it is."""
        return self._established.wait(timeout)

    def send(self, msg_type, body=b"", *, flags=0, sign=False):
        """Send one frame of ``msg_type`` with ``body`` over the link."""
        if sign:
            if self.identity is None:
                raise ValueError("signing requires an identity")
            data = pack_signed(msg_type, body, self.identity.sign, flags=flags)
        else:
            data = pack(msg_type, body, flags=flags)
        self._send_bytes(data)

    def send_frame(self, frame):
        """Send an already-built :class:`rap.frame.Frame` as-is."""
        self._send_bytes(
            pack(frame.msg_type, frame.body, version=frame.version,
                 flags=frame.flags, signature=frame.signature)
        )

    def close(self):
        """Tear the link down."""
        self.link.teardown()

    def _send_bytes(self, data):
        RNS.Packet(self.link, data).send()

    def _on_established(self, link):
        self._established.set()
        if self._established_callback is not None:
            self._established_callback(self)

    def _on_closed(self, link):
        if self._closed_callback is not None:
            self._closed_callback(self)

    def _on_packet(self, data, packet):
        try:
            frame = unpack(data)
        except FrameError:
            return  # not a valid RAP frame: drop, never deliver
        if frame.signed and not self._signature_valid(frame, data):
            return  # unverifiable signature: drop before parsing the body
        if self._frame_callback is not None:
            self._frame_callback(frame)

    def _signature_valid(self, frame, data):
        remote = self.link.get_remote_identity()
        if remote is None:
            return False
        signed_bytes = data[:HEADER_LEN + len(frame.body)]
        try:
            return bool(remote.validate(frame.signature, signed_bytes))
        except Exception:
            return False
