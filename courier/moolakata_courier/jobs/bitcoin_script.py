"""Bitcoin's encodings, as the bitcoin job reads them (requirements S1.6.2.3, S19.7.2): a mainnet
address and its output script, both ways (base58check, bech32 and bech32m); a raw
transaction's inputs and outputs, as an Electrum server sends it; and a descriptor's checksum,
for the `addr()` descriptors a node is given. Courier imports nothing from MoolaKata (S19.1.2),
so these are its own. Every reader here takes untrusted bytes: what does not parse raises
`ValueError`, which the job answers as the source's failure."""

import hashlib
import io

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BECH32M = 0x2BC830A3


def _sha256d(b: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def b58check_decode(s: str) -> bytes | None:
    n = 0
    for ch in s:
        i = B58.find(ch)
        if i < 0:
            return None
        n = n * 58 + i
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\0" * (len(s) - len(s.lstrip("1"))) + raw
    if len(raw) < 5 or _sha256d(raw[:-4])[:4] != raw[-4:]:
        return None
    return raw[:-4]


def b58check_encode(b: bytes) -> str:
    raw = b + _sha256d(b)[:4]
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def _polymod(values) -> int:
    gen = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if (top >> i) & 1 else 0
    return chk


def _hrp(hrp: str) -> list[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convert(data, frm: int, to: int, pad: bool) -> list[int] | None:
    acc = bits = 0
    out = []
    maxv = (1 << to) - 1
    for v in data:
        acc = acc << frm | v
        bits += frm
        while bits >= to:
            bits -= to
            out.append(acc >> bits & maxv)
    if pad and bits:
        out.append(acc << (to - bits) & maxv)
    elif not pad and (bits >= frm or acc << (to - bits) & maxv):
        return None
    return out


def segwit_encode(version: int, program: bytes) -> str:
    data = [version, *_convert(program, 8, 5, True)]
    const = 1 if version == 0 else BECH32M
    pm = _polymod(_hrp("bc") + data + [0] * 6) ^ const
    check = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return "bc1" + "".join(BECH32[d] for d in data + check)


def segwit_decode(addr: str) -> tuple[int, bytes] | None:
    if addr.lower() != addr and addr.upper() != addr:
        return None
    addr = addr.lower()
    pos = addr.rfind("1")
    if addr[:pos] != "bc" or pos + 7 > len(addr) or len(addr) > 90:
        return None
    try:
        data = [BECH32.index(c) for c in addr[pos + 1 :]]
    except ValueError:
        return None
    const = _polymod(_hrp("bc") + data)
    if const not in (1, BECH32M):
        return None
    version = data[0]
    prog = _convert(data[1:-6], 5, 8, False)
    if prog is None or version > 16 or not 2 <= len(prog) <= 40:
        return None
    if (version == 0) != (const == 1):
        return None
    if version == 0 and len(prog) not in (20, 32):
        return None
    return version, bytes(prog)


def script_of(address: str) -> bytes:
    """A mainnet address's output script, what an Electrum server indexes it by; ValueError
    for anything that is not one."""
    seg = segwit_decode(address)
    if seg is not None:
        version, prog = seg
        return bytes([0x50 + version if version else 0, len(prog)]) + prog
    raw = b58check_decode(address)
    if raw is None or len(raw) != 21 or raw[0] not in (0, 5):
        raise ValueError("not a mainnet address")
    if raw[0] == 0:
        return b"\x76\xa9\x14" + raw[1:] + b"\x88\xac"
    return b"\xa9\x14" + raw[1:] + b"\x87"


def address_of_script(script: bytes) -> str | None:
    """The address an output script pays, or None for one with none (OP_RETURN, bare
    multisig)."""
    if len(script) == 25 and script[:3] == b"\x76\xa9\x14" and script[23:] == b"\x88\xac":
        return b58check_encode(b"\x00" + script[3:23])
    if len(script) == 23 and script[:2] == b"\xa9\x14" and script[22:] == b"\x87":
        return b58check_encode(b"\x05" + script[2:22])
    if (
        4 <= len(script) <= 42
        and (script[0] == 0 or 0x51 <= script[0] <= 0x60)
        and script[1] == len(script) - 2
    ):
        version = script[0] - 0x50 if script[0] else 0
        if version == 0 and len(script) - 2 not in (20, 32):
            return None
        return segwit_encode(version, script[2:])
    return None


def is_address(text: str) -> bool:
    try:
        script_of(text)
    except ValueError:
        return False
    return True


def _read(f: io.BytesIO, n: int) -> bytes:
    b = f.read(n)
    if len(b) != n:
        raise ValueError("the transaction ends early")
    return b


def _varint(f: io.BytesIO) -> int:
    n = _read(f, 1)[0]
    if n < 0xFD:
        return n
    return int.from_bytes(_read(f, {0xFD: 2, 0xFE: 4, 0xFF: 8}[n]), "little")


# A transaction holds at most 4 MB, so a count past this is no transaction's.
MAX_COUNT = 100_000


def parse_tx(raw: bytes) -> tuple[list[tuple[str, int]], list[tuple[bytes, int]]]:
    """A raw transaction's inputs (the previous output's txid and index) and outputs (script,
    sats); ValueError for bytes that are not one."""
    f = io.BytesIO(raw)
    _read(f, 4)
    segwit = raw[4:6] == b"\x00\x01"
    if segwit:
        _read(f, 2)
    count = _varint(f)
    if count > MAX_COUNT:
        raise ValueError("too many inputs")
    ins = []
    for _ in range(count):
        txid = _read(f, 32)[::-1].hex()
        idx = int.from_bytes(_read(f, 4), "little")
        _read(f, _varint(f))
        _read(f, 4)
        ins.append((txid, idx))
    count = _varint(f)
    if count > MAX_COUNT:
        raise ValueError("too many outputs")
    outs = []
    for _ in range(count):
        value = int.from_bytes(_read(f, 8), "little")
        outs.append((_read(f, _varint(f)), value))
    return ins, outs


def txid_of(raw: bytes) -> str:
    """A transaction's id: the double SHA-256 of its bytes without the witness."""
    parse_tx(raw)  # bytes that are no transaction fail here
    if raw[4:6] != b"\x00\x01":
        return _sha256d(raw)[::-1].hex()
    # Without the marker, flag and witness: version, inputs, outputs and the lock time.
    f = io.BytesIO(raw)
    _read(f, 6)
    start = f.tell()
    count = _varint(f)
    for _ in range(count):
        _read(f, 36)
        _read(f, _varint(f))
        _read(f, 4)
    for _ in range(_varint(f)):
        _read(f, 8)
        _read(f, _varint(f))
    body = raw[start : f.tell()]
    return _sha256d(raw[:4] + body + raw[-4:])[::-1].hex()


INPUT_CHARSET = (
    "0123456789()[],'/*abcdefgh@:$%{}"
    "IJKLMNOPQRSTUVWXYZ&+-.;<=>?!^_|~"
    'ijklmnopqrstuvwxyzABCDEFGH`#"\\ '
)
GENERATORS = (0xF5DEE51989, 0xA9FDCA3312, 0x1BAB10E32D, 0x3706B1677A, 0x644D626FFD)


def _desc_polymod(c: int, val: int) -> int:
    c0 = c >> 35
    c = ((c & 0x7FFFFFFFF) << 5) ^ val
    for i, g in enumerate(GENERATORS):
        if c0 & (1 << i):
            c ^= g
    return c


def descriptor(address: str) -> str:
    """`addr(<address>)` with its checksum, as a node imports it (S1.6.2.3)."""
    desc = f"addr({address})"
    return desc + "#" + checksum(desc)


def checksum(desc: str) -> str:
    """A descriptor's 8-character checksum (BIP 380)."""
    c, cls, count = 1, 0, 0
    for ch in desc:
        pos = INPUT_CHARSET.find(ch)
        if pos < 0:
            raise ValueError("a character no descriptor holds")
        c = _desc_polymod(c, pos & 31)
        cls = cls * 3 + (pos >> 5)
        count += 1
        if count == 3:
            c, cls, count = _desc_polymod(c, cls), 0, 0
    if count:
        c = _desc_polymod(c, cls)
    for _ in range(8):
        c = _desc_polymod(c, 0)
    c ^= 1
    return "".join(BECH32[(c >> (5 * (7 - i))) & 31] for i in range(8))
