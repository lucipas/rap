# RAP — the Reticulum App Protocol

A header/body framing for apps built on the
[Reticulum Network Stack](https://reticulum.network/).

## Layout

```
| version (1) | type (1) | flags (1) | body length (2, BE) | body ... | sig? (64) |
```

See [FRAMING.md](FRAMING.md) for the full spec: field meanings, the
signing rule (signature covers header + body), and the evolution rules.

## Use

```python
from rap import pack, unpack, MSG_DATA, FLAG_SIGNED

raw = pack(MSG_DATA, b"hello", flags=FLAG_SIGNED, signature=sig_bytes)
frame = unpack(raw)  # raises FrameError on anything invalid
```

## Develop

```sh
source .venv/bin/activate
python -m unittest discover -s tests -v
```
