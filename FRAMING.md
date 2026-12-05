# RAP framing

Every RAP message is one frame: a fixed 5-byte header, then a body, then an
optional signature trailer.

```
 0        1        2        3        4        5 ...
+--------+--------+--------+--------+--------+------------------+----------+
| version|  type  | flags  | body length (uint16, BE) | body ... | sig? ... |
+--------+--------+--------+--------+--------+------------------+----------+
```

| Field | Size | Notes |
|---|---|---|
| version | 1 byte | Protocol version, currently `1`. A peer that sees a version it does not understand MUST drop the frame, not guess. |
| type | 1 byte | Message type. `0x00` reserved, `0xF0`–`0xFF` reserved for experiments. |
| flags | 1 byte | Bit 0 (`0x01`): body is encrypted. Bit 1 (`0x02`): frame is signed. |
| body length | 2 bytes, big-endian | Length of the body only — excludes the header and any signature. Max 65535. |
| body | variable | Payload. Format depends on `type`. |
| signature | 64 bytes, only when signed | Ed25519 signature over header + body. NOT counted in body length. |

## Message types

| Type | Value | Body |
|---|---|---|
| `MSG_PING` | `0x01` | Empty. |
| `MSG_PONG` | `0x02` | Empty. |
| `MSG_DATA` | `0x03` | Application payload. |

New types get new values. Never reuse a type value for a different meaning.

## Rules

- **Single encoding.** `pack`/`unpack` in `rap/frame.py` are the only
  encoder/decoder. Whatever gets signed is exactly the bytes `pack`
  produces — no re-serialization anywhere else.
- **Sign header + body.** The signature covers the header and the body
  together, so a tampered type byte invalidates it. Verify the signature
  before parsing the body.
- **Encrypted bodies are opaque.** When the encrypted flag is set, framing
  does not interpret the body at all.
- **MTU.** A Reticulum packet carries ~500 bytes by default. A frame sent
  as a single packet must stay under that; larger bodies go over
  `RNS.Resource`, or the app chunks them itself.
- **Evolution.** Add new message types with new values, add new flag bits,
  bump `version` for any incompatible change. Old peers drop unknown
  versions instead of misparsing them.

## Reference implementation

`rap/frame.py` — `pack(msg_type, body, flags=..., signature=...)` and
`unpack(data) -> Frame`. Pure stdlib, no Reticulum dependency, so the
framing can be tested without a radio or a network.
