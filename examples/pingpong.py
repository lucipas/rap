"""RAP ping/pong over a real Reticulum link.

Two Reticulum nodes on this machine talk through a TCP interface on
localhost: the server listens and answers every RAP ping frame with a
pong frame; the client links to the server's destination, sends one
ping frame, and waits for the pong.

Usage — demo (spawns both nodes, runs one exchange, cleans up):

    python examples/pingpong.py

Usage — by hand (two terminals):

    python examples/pingpong.py --role server --configdir /tmp/rap-server --port 4242
    # note the DESTINATION <hex> line it prints, then:
    python examples/pingpong.py --role client --configdir /tmp/rap-client \\
        --port 4242 --destination <hex>

The frames on the wire are the RAP frames from rap/frame.py, sent and
received through rap/link.py (RapLink): a 5-byte header, an empty body
for ping/pong, no signature. Keep frames under ~500 bytes and they fit
in a single Reticulum packet.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import RNS  # noqa: E402

from rap.frame import MSG_PING, MSG_PONG  # noqa: E402
from rap.link import RapLink, make_destination  # noqa: E402

APP_NAME = "rap"
ASPECTS = ("pingpong",)
DEFAULT_PORT = 4242
# Reticulum holds the first announce from an unknown destination on a new
# interface for ~15s (ingress control, IC_BURST_HOLD), and announce
# propagation timing varies run to run, so allow plenty of time.
ANNOUNCE_WAIT_S = 90
LINK_WAIT_S = 15
PONG_WAIT_S = 10

SERVER_CONFIG = """[reticulum]
  enable_transport = yes
  share_instance = no

# Loopback demo only: Reticulum's default announce stamp costs 2^25
# hashes, which takes minutes to generate on a small VM. A cost of 10
# keeps the stamps (and their validation) while making the demo fast.
# On a real network, leave these at their defaults.
[stamps]
  destination_value = 10
  destination_cost = 10

[interfaces]
  [[TCP Server Interface]]
    type = TCPServerInterface
    enabled = yes
    listen_ip = 127.0.0.1
    listen_port = {port}
"""

CLIENT_CONFIG = """[reticulum]
  enable_transport = yes
  share_instance = no

[stamps]
  destination_value = 10
  destination_cost = 10

[interfaces]
  [[TCP Client Interface]]
    type = TCPClientInterface
    enabled = yes
    target_host = 127.0.0.1
    target_port = {port}
"""


def write_config(configdir: str, template: str, port: int) -> None:
    os.makedirs(configdir, exist_ok=True)
    with open(os.path.join(configdir, "config"), "w") as f:
        f.write(template.format(port=port))


def start_reticulum(configdir: str) -> None:
    RNS.Reticulum(configdir, loglevel=RNS.LOG_ERROR)


def run_server(configdir: str, port: int) -> int:
    write_config(configdir, SERVER_CONFIG, port)
    start_reticulum(configdir)
    identity = RNS.Identity()
    destination = make_destination(identity, RNS.Destination.IN, APP_NAME, *ASPECTS)

    linked = threading.Event()

    def on_link(raw_link):
        rap_link = RapLink(raw_link, identity)

        def on_frame(frame):
            if frame.msg_type == MSG_PING:
                print("got ping, sending pong", flush=True)
                rap_link.send(MSG_PONG, b"")
            else:
                print(f"ignoring frame type 0x{frame.msg_type:02x}", flush=True)

        rap_link.set_frame_callback(on_frame)
        linked.set()

    destination.set_link_established_callback(on_link)
    destination.announce()
    print(f"DESTINATION {destination.hash.hex()}", flush=True)
    print("listening for RAP ping frames (Ctrl-C to stop)", flush=True)
    # Re-announce until a peer links: a client that connects after the
    # first announce would otherwise never learn this destination exists.
    # Kept to one every 10s — Reticulum rate-limits frequent announces
    # from one destination, and frequent path requests, so spamming either
    # only slows discovery down.
    try:
        while not linked.wait(10):
            destination.announce()
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    return 0


def run_client(configdir: str, port: int, destination_hex: str) -> int:
    write_config(configdir, CLIENT_CONFIG, port)
    start_reticulum(configdir)
    dest_hash = bytes.fromhex(destination_hex)

    deadline = time.time() + ANNOUNCE_WAIT_S
    identity = None
    print("waiting for the server destination to appear "
          "(Reticulum holds a first announce ~15s on a new interface) ...", flush=True)
    while time.time() < deadline:
        identity = RNS.Identity.recall(dest_hash)
        if identity is not None:
            break
        RNS.Transport.request_path(dest_hash)
        time.sleep(2)
    if identity is None:
        print(f"could not find destination {destination_hex} after {ANNOUNCE_WAIT_S}s", flush=True)
        return 1

    destination = make_destination(identity, RNS.Destination.OUT, APP_NAME, *ASPECTS)
    got_pong = threading.Event()
    started_at = None

    def on_frame(frame):
        if frame.msg_type == MSG_PONG:
            print(f"got pong ({(time.time() - started_at) * 1000:.0f} ms round-trip)", flush=True)
            got_pong.set()

    rap_link = RapLink(RNS.Link(destination))
    rap_link.set_frame_callback(on_frame)
    if not rap_link.wait_established(LINK_WAIT_S):
        print(f"link not established after {LINK_WAIT_S}s", flush=True)
        return 1

    started_at = time.time()
    print("link established, sending ping", flush=True)
    rap_link.send(MSG_PING, b"")
    if not got_pong.wait(PONG_WAIT_S):
        print(f"no pong after {PONG_WAIT_S}s", flush=True)
        return 1
    return 0


def run_demo() -> int:
    """Spawn a server and a client node and run one ping/pong exchange."""
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    tmpdir = tempfile.mkdtemp(prefix="rap-pingpong-")
    server_dir = os.path.join(tmpdir, "server")
    client_dir = os.path.join(tmpdir, "client")
    script = os.path.abspath(__file__)
    server = subprocess.Popen(
        [sys.executable, script, "--role", "server", "--configdir", server_dir, "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
    )
    dest_hex = None
    try:
        for line in server.stdout:
            print(f"[server] {line}", end="")
            if line.startswith("DESTINATION "):
                dest_hex = line.split()[1].strip()
                break
        if dest_hex is None:
            print("server did not report a destination", flush=True)
            return 1
        client = subprocess.run(
            [sys.executable, script, "--role", "client", "--configdir", client_dir,
             "--port", str(port), "--destination", dest_hex],
            capture_output=True, text=True, timeout=150,
        )
        print(client.stdout, end="")
        if client.stderr:
            print(client.stderr, end="", file=sys.stderr)
        return client.returncode
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("server", "client"), default=None,
                        help="run one node; omit to run the full demo")
    parser.add_argument("--configdir", default=None)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--destination", default=None,
                        help="server destination hash (hex) for the client")
    args = parser.parse_args(argv)

    if args.role is None:
        return run_demo()
    if args.configdir is None:
        parser.error("--configdir is required with --role")
    if args.role == "server":
        return run_server(args.configdir, args.port)
    if args.destination is None:
        parser.error("--destination is required for the client role")
    return run_client(args.configdir, args.port, args.destination)


if __name__ == "__main__":
    sys.exit(main())
