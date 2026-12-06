"""Tests for rap/link.py: frame transport over a Reticulum link.

The receive/send logic is tested against a fake link (no Reticulum
needed); the end-to-end test runs examples/pingpong.py as a subprocess
and proves two real nodes exchange frames over a loopback link.
"""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import RNS

from rap.frame import FLAG_SIGNED, MSG_DATA, MSG_PING, MSG_PONG, Frame, pack, pack_signed, unpack
from rap.link import RapLink


class FakeLink:
    """Stand-in for RNS.Link: records callbacks, fakes the remote side."""

    def __init__(self, remote_identity=None, status=None):
        self.remote_identity = remote_identity
        self.status = status
        self.packet_callback = None
        self.torn_down = False

    def set_packet_callback(self, callback):
        self.packet_callback = callback

    def set_link_established_callback(self, callback):
        pass

    def set_link_closed_callback(self, callback):
        pass

    def get_remote_identity(self):
        return self.remote_identity

    def teardown(self):
        self.torn_down = True


class CapturingLink(RapLink):
    """RapLink that captures outgoing bytes instead of sending them."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sent = []

    def _send_bytes(self, data):
        self.sent.append(data)


class TestRapLinkSend(unittest.TestCase):
    def test_send_packs_frame(self):
        link = CapturingLink(FakeLink())
        link.send(MSG_PING, b"")
        frame = unpack(link.sent[0])
        self.assertEqual(frame.msg_type, MSG_PING)
        self.assertEqual(frame.body, b"")
        self.assertFalse(frame.signed)

    def test_send_frame_sends_as_is(self):
        link = CapturingLink(FakeLink())
        link.send_frame(Frame(1, MSG_DATA, 0, b"hi"))
        self.assertEqual(unpack(link.sent[0]).body, b"hi")

    def test_send_signs_when_identity_given(self):
        identity = RNS.Identity()
        link = CapturingLink(FakeLink(), identity)
        link.send(MSG_DATA, b"hello", sign=True)
        frame = unpack(link.sent[0])
        self.assertTrue(frame.signed)
        self.assertTrue(identity.validate(frame.signature, link.sent[0][:5 + len(frame.body)]))

    def test_send_sign_without_identity_raises(self):
        link = CapturingLink(FakeLink())
        with self.assertRaises(ValueError):
            link.send(MSG_DATA, b"hello", sign=True)

    def test_close_tears_link_down(self):
        fake = FakeLink()
        link = CapturingLink(fake)
        link.close()
        self.assertTrue(fake.torn_down)


class TestRapLinkReceive(unittest.TestCase):
    def _link_with(self, remote_identity=None):
        received = []
        link = RapLink(FakeLink(remote_identity))
        link.set_frame_callback(received.append)
        return link, received

    def test_valid_frame_delivered(self):
        link, received = self._link_with()
        link._on_packet(pack(MSG_PONG, b""), None)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].msg_type, MSG_PONG)

    def test_unknown_version_dropped(self):
        link, received = self._link_with()
        link._on_packet(pack(MSG_PING, b"", version=99), None)
        self.assertEqual(received, [])

    def test_truncated_frame_dropped(self):
        link, received = self._link_with()
        link._on_packet(b"\x01\x01", None)
        self.assertEqual(received, [])

    def test_trailing_bytes_dropped(self):
        link, received = self._link_with()
        link._on_packet(pack(MSG_PING, b"") + b"junk", None)
        self.assertEqual(received, [])

    def test_signed_frame_with_valid_signature_delivered(self):
        identity = RNS.Identity()
        link, received = self._link_with(remote_identity=identity)
        data = pack_signed(MSG_DATA, b"hello", identity.sign)
        link._on_packet(data, None)
        self.assertEqual(len(received), 1)
        self.assertTrue(received[0].signed)

    def test_signed_frame_with_wrong_signer_dropped(self):
        signer = RNS.Identity()
        other = RNS.Identity()
        link, received = self._link_with(remote_identity=other)
        data = pack_signed(MSG_DATA, b"hello", signer.sign)
        link._on_packet(data, None)
        self.assertEqual(received, [])

    def test_signed_frame_with_tampered_body_dropped(self):
        identity = RNS.Identity()
        link, received = self._link_with(remote_identity=identity)
        data = bytearray(pack_signed(MSG_DATA, b"hello", identity.sign))
        data[9] = ord("x")  # body "hello" -> "hellx", after signing
        link._on_packet(bytes(data), None)
        self.assertEqual(received, [])

    def test_signed_frame_with_no_remote_identity_dropped(self):
        identity = RNS.Identity()
        link, received = self._link_with(remote_identity=None)
        data = pack_signed(MSG_DATA, b"hello", identity.sign)
        link._on_packet(data, None)
        self.assertEqual(received, [])


class TestPingPongDemo(unittest.TestCase):
    def test_demo_exchanges_ping_pong(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        result = subprocess.run(
            [sys.executable, os.path.join(repo, "examples", "pingpong.py")],
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("got pong", result.stdout)


if __name__ == "__main__":
    unittest.main()
