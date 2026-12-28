"""MoolaKata Courier's side on the server (requirements S19, docs/courier-protocol.md): the
pairing, the signed calls to Courier, the store key handed over at every unlock, the minute's
status check and the credentials sealed for Courier. The server calls Courier and never takes a
call from it (S19.3.3)."""

PROTOCOL = 1
SUPPORTED = (1,)
# The compose files' name for Courier, which Settings › Courier's address is when empty.
DEFAULT_ADDRESS = "https://courier:37376"
