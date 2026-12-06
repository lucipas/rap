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

## Transport: rap/link.py

`RapLink` wraps one `RNS.Link` and speaks frames on it — send with
`link.send(MSG_DATA, b"hello")`, receive with
`link.set_frame_callback(on_frame)`. Incoming bytes that are not a
valid frame are dropped, including unknown protocol versions, and a
signed frame is verified against the link's remote identity before it
reaches your callback.

```python
from rap import RapLink, make_destination, MSG_DATA
import RNS

identity = RNS.Identity()
destination = make_destination(identity, RNS.Destination.IN, "rap", "pingpong")

def on_link(raw_link):
    link = RapLink(raw_link, identity)
    link.set_frame_callback(lambda frame: print(frame))
    link.send(MSG_DATA, b"hello", sign=True)  # needs the identity

destination.set_link_established_callback(on_link)
destination.announce()
```

## Try it: ping/pong over a real Reticulum link

```sh
source .venv/bin/activate
python examples/pingpong.py
```

Spawns two Reticulum nodes on localhost (TCP interface), the server
answers one RAP ping frame with a pong, and prints the round-trip time
— about 2 ms on loopback, one 5-byte header + empty body each way.

Run the nodes by hand instead with `--role server` / `--role client`
(see `python examples/pingpong.py --help`). The demo uses cheap
announce stamps (`[stamps]` in the generated configs) because
Reticulum's default stamp costs 2^25 hashes — minutes to generate on
a small machine. On a real network, leave those at their defaults.

## Develop

```sh
source .venv/bin/activate
python -m unittest discover -s tests -v
```
