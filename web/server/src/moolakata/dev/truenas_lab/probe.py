"""Run inside a container on the lab NAS, read from its standard input (`python - HOST PORT`):
whether a TCP connection to HOST:PORT opens within 5 seconds. Prints `connected` or what refused
it; used by check 3 (DEPLOY.md §9.3's rule). The standard library alone, as the images have it."""

import socket
import sys

host, port = sys.argv[1], int(sys.argv[2])
try:
    socket.create_connection((host, port), 5).close()
    print("connected")
except OSError as e:
    print(f"refused: {type(e).__name__}: {e}")
