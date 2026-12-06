"""Tests for rap.frame."""

import unittest

from rap.frame import (
    FLAG_ENCRYPTED,
    FLAG_SIGNED,
    MAX_BODY_LEN,
    MSG_DATA,
    MSG_PING,
    FrameError,
    pack,
    pack_signed,
    unpack,
)


class TestPackUnpack(unittest.TestCase):
    def test_round_trip_empty_body(self):
        frame = unpack(pack(MSG_PING, b""))
        self.assertEqual(frame.version, 1)
        self.assertEqual(frame.msg_type, MSG_PING)
        self.assertEqual(frame.body, b"")
        self.assertFalse(frame.signed)
        self.assertFalse(frame.encrypted)

    def test_round_trip_data(self):
        body = b"hello rap"
        frame = unpack(pack(MSG_DATA, body, flags=FLAG_ENCRYPTED))
        self.assertEqual(frame.body, body)
        self.assertTrue(frame.encrypted)

    def test_round_trip_signed(self):
        sig = bytes(range(64))
        raw = pack(MSG_DATA, b"payload", flags=FLAG_SIGNED, signature=sig)
        frame = unpack(raw)
        self.assertTrue(frame.signed)
        self.assertEqual(frame.signature, sig)
        self.assertEqual(frame.body, b"payload")

    def test_pack_signed_signs_transmitted_header(self):
        seen = []
        raw = pack_signed(MSG_DATA, b"payload", lambda data: seen.append(data) or bytes(64))
        frame = unpack(raw)
        self.assertTrue(frame.signed)
        # The signer saw the header as transmitted (FLAG_SIGNED set) + body.
        self.assertEqual(seen[0], raw[:5 + len(frame.body)])
        self.assertEqual(seen[0][2] & FLAG_SIGNED, FLAG_SIGNED)

    def test_pack_signed_rejects_short_signature(self):
        with self.assertRaises(FrameError):
            pack_signed(MSG_DATA, b"payload", lambda data: b"short")

    def test_truncated_header(self):
        with self.assertRaises(FrameError):
            unpack(b"\x01\x01")

    def test_truncated_body(self):
        with self.assertRaises(FrameError):
            unpack(pack(MSG_DATA, b"12345")[:-2])

    def test_truncated_signature(self):
        raw = pack(MSG_DATA, b"abc", flags=FLAG_SIGNED, signature=bytes(64))
        with self.assertRaises(FrameError):
            unpack(raw[:-10])

    def test_bad_version(self):
        raw = bytearray(pack(MSG_PING, b""))
        raw[0] = 2
        with self.assertRaises(FrameError):
            unpack(bytes(raw))

    def test_trailing_bytes(self):
        with self.assertRaises(FrameError):
            unpack(pack(MSG_PING, b"") + b"junk")

    def test_reserved_type(self):
        with self.assertRaises(FrameError):
            pack(0x00, b"")

    def test_signed_flag_without_signature(self):
        with self.assertRaises(FrameError):
            pack(MSG_DATA, b"abc", flags=FLAG_SIGNED)

    def test_body_too_large(self):
        with self.assertRaises(FrameError):
            pack(MSG_DATA, bytes(MAX_BODY_LEN + 1))


if __name__ == "__main__":
    unittest.main()
