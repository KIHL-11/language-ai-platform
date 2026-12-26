#!/usr/bin/env python3
"""Exit 0 only if TCP port N is listening and EVERY listener is bound to 127.0.0.1,
and a connection to a non-loopback address of this host is refused.
Reads /proc/net/tcp{,6} (no ss/netstat dependency)."""
import socket
import sys

port = int(sys.argv[1])
listeners = []
for name in ("/proc/net/tcp", "/proc/net/tcp6"):
    try:
        lines = open(name).read().splitlines()[1:]
    except OSError:
        continue
    for line in lines:
        local, state = line.split()[1], line.split()[3]
        address, port_hex = local.split(":")
        if state == "0A" and int(port_hex, 16) == port:  # 0A = LISTEN
            listeners.append(address)
if not listeners:
    sys.exit(f"nothing listens on {port}")
if any(a != "0100007F" for a in listeners):  # 127.0.0.1 in /proc's little-endian hex
    sys.exit(f"port {port} has a non-loopback listener: {listeners}")
probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    probe.connect(("192.0.2.1", 9))  # no packet is sent; selects the outbound address
    external = probe.getsockname()[0]
finally:
    probe.close()
if external and not external.startswith("127."):
    try:
        socket.create_connection((external, port), timeout=3).close()
        sys.exit(f"port {port} is reachable on {external}")
    except OSError:
        pass
print(f"port {port}: loopback-only listener; refused on {external}")
