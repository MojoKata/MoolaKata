"""Public bitcoin data read and checked (requirements S1.6.1, S1.6.3): every address and key that
isn't one refused with its code and words, every secret recognized, the encodings both ways, and
the curve's edge cases."""

import hashlib
import hmac

import pytest

from moolakata.bitcoin import descriptor as dsc
from moolakata.bitcoin import keys as bk

ZPUB = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868Rv"
    "UUkgDKf31mGDtKsAYz2oz2AGutZYs"
)
FIRST = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"  # BIP 84's receive 0
P2PKH = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"
P2SH = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"


def _with(raw_key: str, version: str | None = None, at: int | None = None, byte: int = 0) -> str:
    """An extended key with another version, or one byte of it changed."""
    raw = bytearray(bk.b58check_decode(raw_key))
    if version:
        raw[:4] = bytes.fromhex(version)
    if at is not None:
        raw[at] = byte
    return bk.b58check_encode(bytes(raw))


def _bech32(version: int, groups: list[int], const: int) -> str:
    """A bech32 string with a correct checksum over whatever it holds."""
    data = [version, *groups]
    pm = bk._polymod(bk._hrp("bc") + data + [0] * 6) ^ const
    check = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return "bc1" + "".join(bk.BECH32[d] for d in data + check)


def _groups(program: bytes) -> list[int]:
    return bk._convert(program, 8, 5, True)


def _off_curve(x: int = 1) -> bytes:
    """The first x from `x` on that has no point on the curve, as a compressed key."""
    while True:
        y2 = (x**3 + 7) % bk.P
        if pow(y2, (bk.P - 1) // 2, bk.P) != 1:
            return b"\x02" + x.to_bytes(32, "big")
        x += 1


NOT_SEGWIT = {
    "a character bech32 has no place for": "bc1qb" + "q" * 38,
    "its checksum wrong": FIRST[:-1] + ("q" if FIRST[-1] != "q" else "p"),
    "its padding not zeros": _bech32(0, [0] * 33, 1),
    "a version past 16": _bech32(17, _groups(bytes(20)), bk.BECH32M),
    "version 0 in bech32m": _bech32(0, _groups(bytes(20)), bk.BECH32M),
    "version 1 in bech32": _bech32(1, _groups(bytes(32)), 1),
    "version 0 of 25 bytes": _bech32(0, _groups(bytes(25)), 1),
    "a program of 1 byte": _bech32(1, _groups(bytes(1)), bk.BECH32M),
    "a program of 41 bytes": _bech32(1, _groups(bytes(41)), bk.BECH32M),
    "its case mixed": FIRST[:4] + FIRST[4:].upper(),
    "another prefix over bc's checksum": "bx" + FIRST[2:],
    "its padding bits not zeros": _bech32(1, [*_groups(bytes(32))[:-1], 1], bk.BECH32M),
}


@pytest.mark.parametrize("what", NOT_SEGWIT)
def test_what_isnt_a_segwit_address_is_refused_as_no_address(what):
    text = NOT_SEGWIT[what]
    assert bk.segwit_decode(text) is None
    with pytest.raises(bk.Refused) as e:
        bk.address_script(text)
    assert (e.value.code, e.value.values) == (
        "bitcoin-address-invalid",
        {},
    )


@pytest.mark.parametrize(
    ("version", "length"),
    [(2, 20), (2, 32), (1, 20)],
    ids=["version 2", "version 2 of 32 bytes", "version 1 of 20 bytes"],
)
def test_a_segwit_version_not_read_is_refused_saying_so(version, length):
    """Taproot is version 1 of 32 bytes: neither the version nor the length alone makes one."""
    with pytest.raises(bk.Refused) as e:
        bk.address_script(bk.segwit_encode(version, bytes(length)))
    assert (e.value.code, e.value.values) == (
        "address-version-unsupported",
        {},
    )


KEYS = {
    "a key not copied whole": (ZPUB[:-1], "wallet-key-unread",
                               {}),
    "a testnet key": (_with(ZPUB, "043587cf"), "keys-not-mainnet",
                      {"what": "keys"}),
    "a multisig Zpub": (_with(ZPUB, "02aa7ed3"), "wallet-key-not-public", {}),
    "a key not compressed": (_with(ZPUB, at=45, byte=4), "wallet-key-invalid",
                             {}),
    "a key off the curve": (bk.b58check_encode(bk.b58check_decode(ZPUB)[:45] + _off_curve()),
                            "wallet-key-invalid", {}),
    # A large x, whose cube a float would round to a multiple of the field's size.
    "a key off the curve, x past 2^255": (
        bk.b58check_encode(bk.b58check_decode(ZPUB)[:45] + _off_curve(2**255)),
        "wallet-key-invalid", {}),
}  # fmt: skip


@pytest.mark.parametrize("what", KEYS)
def test_an_extended_key_that_isnt_a_mainnet_public_one_is_refused(what):
    text, code, words = KEYS[what]
    with pytest.raises(bk.Refused) as e:
        bk.parse(text)
    assert (e.value.code, e.value.values) == (code, words)


def test_an_extended_private_key_is_refused_even_past_the_secret_check():
    """parse() and the descriptor's key refuse one first; extended() refuses it too."""
    xprv = _with(ZPUB, "0488ade4")
    with pytest.raises(bk.Refused) as e:
        bk.extended(xprv)
    assert (e.value.code, e.value.values) == (
        "keys-not-public",
        {"where": "key"},
    )


def test_a_secret_in_a_wallets_text_is_refused_naming_its_kind():
    with pytest.raises(bk.Refused) as e:
        bk.parse("abandon " * 11 + "about")
    assert (e.value.code, e.value.values) == ("secret-refused", {"what": "seed-phrase"})


@pytest.mark.parametrize(
    ("what", "words"),
    [
        ("seed-phrase", "a seed phrase"),
        ("extended-private-key", "an extended private key"),
        ("private-key-hex", "a private key (64 hex digits)"),
        ("private-key-wif", "a private key (WIF)"),
    ],
)
def test_each_kind_of_secret_is_worded_by_the_table(what, words):
    """The words are the point: each kind the refusal names by its code reads as itself, its
    article its own (S17.3.11)."""
    from moolakata import words as table

    assert f"that looks like {words}, and" in table.text("secret-refused", {"what": what})


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (" ".join(["abandon"] * 5 + ["abandonn"] + ["abandon"] * 6), "seed-phrase"),
        ("xprv1234", "extended-private-key"),
        ("5" * 51, None),  # a WIF's length and first character, but no WIF
        (" ".join(["abandon"] * 11), None),
        (" ".join(["abandon"] * 5 + ["abandonn"] + ["abandon"] * 5), None),
        # A word not on the list before the twelve doesn't use up their one mistyped word.
        (" ".join(["xyzzy"] + ["abandon"] * 5 + ["abandonn"] + ["abandon"] * 6), "seed-phrase"),
    ],
    ids=[
        "one word mistyped",
        "a short xprv",
        "WIF-shaped",
        "eleven words",
        "eleven with one mistyped",
        "twelve after a word not on the list",
    ],
)
def test_secrets_are_recognized_at_their_edges(text, kind):
    assert bk.secret_kind(text) == kind


def test_a_seed_phrase_whose_first_word_is_mistyped_is_one():
    """Twelve words in a row, one of them perhaps mistyped (S1.6.3): the first as any other,
    and twelve that start right after a second mistyped word (#709)."""
    assert bk.secret_kind(" ".join(["abandonn"] + ["abandon"] * 10 + ["about"])) == "seed-phrase"
    after_two = ["abandon"] * 3 + ["abandonn", "abandon", "abandonx"] + ["abandon"] * 10 + ["about"]
    assert bk.secret_kind(" ".join(after_two)) == "seed-phrase"
    assert bk.secret_kind(" ".join(["abandonn", "abandonx"] + ["abandon"] * 10)) is None


_KEY = bytes(range(1, 33))
PRIVATE_KEYS = {
    "WIF, mainnet": (bk.b58check_encode(b"\x80" + _KEY), "5", "private-key-wif"),
    "WIF, mainnet compressed": (
        bk.b58check_encode(b"\x80" + _KEY + b"\x01"), "K", "private-key-wif"),
    "WIF, testnet": (bk.b58check_encode(b"\xef" + _KEY), "9", "private-key-wif"),
    "WIF, testnet compressed": (
        bk.b58check_encode(b"\xef" + _KEY + b"\x01"), "c", "private-key-wif"),
    "hex": (_KEY.hex(), "0", "private-key-hex"),
    "hex in capitals": (_KEY.hex().upper(), "0", "private-key-hex"),
}  # fmt: skip


@pytest.mark.parametrize("what", PRIVATE_KEYS)
def test_a_private_key_in_each_form_and_network_is_a_secret(what):
    """S1.6.3: a WIF of either network, compressed or not, and 64 hex digits in either case."""
    text, first, kind = PRIVATE_KEYS[what]
    assert (text[0], bk.secret_kind(text)) == (first, kind)


@pytest.mark.parametrize("prefix", ["xprv", "yprv", "zprv", "tprv", "uprv", "vprv"])
def test_an_extended_private_key_cut_short_is_a_secret_by_its_prefix(prefix):
    """A part of one is still refused (S1.6.3): too short for the pattern of a whole key."""
    assert bk.secret_kind(prefix + "9s21ZrQH143K") == "extended-private-key"


def test_an_extended_private_key_run_into_other_text_is_a_secret():
    """Found inside a word, not only as a word of its own (S1.6.3)."""
    xprv = _with(ZPUB, "0488ade4")
    assert bk.secret_kind(f"mykey{xprv}") == "extended-private-key"


def test_64_characters_not_all_hex_digits_are_no_private_key():
    assert bk.secret_kind("f" * 63 + "X") is None


def test_a_wallets_text_holds_descriptors_keys_and_addresses_each_once():
    x = bk.b58check_encode(bytes.fromhex("0488b21e") + bk.b58check_decode(ZPUB)[4:])
    d = dsc.parse(f"wpkh({x}/<0;1>/*)").text()
    got = bk.parse(f"{d}\n{d}\n{ZPUB}, {P2PKH} {P2PKH} {P2SH}")
    assert [(e.kind, e.value, e.script) for e in got] == [
        ("descriptor", d, "p2wpkh"),
        ("xpub", ZPUB, "p2wpkh"),
        ("address", P2PKH, "p2pkh"),
        ("address", P2SH, "p2sh"),  # read on past a repeat
    ]


@pytest.mark.parametrize(
    ("length", "code", "words"),
    [
        (101, "wallet-key-unread", {}),
        (100, "bitcoin-address-invalid", {}),
    ],
)
def test_text_with_pub_in_its_place_is_a_key_past_100_characters(length, code, words):
    """A key is 111 characters and an address at most 90 (BIP 173): what has `pub` after its
    first character is read as a key from 101 characters, and refused in a key's words."""
    with pytest.raises(bk.Refused) as e:
        bk.parse(ZPUB[:length])
    assert (e.value.code, e.value.values) == (code, words)


P2WSH = "bc1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qccfmv3"  # BIP 173's


@pytest.mark.parametrize(
    ("address", "script"),
    [
        (P2PKH, "p2pkh"),
        (P2SH, "p2sh"),
        (FIRST, "p2wpkh"),
        (P2WSH, "p2wsh"),
        (bk.segwit_encode(1, bytes(32)), "p2tr"),
    ],
)
def test_each_kind_of_mainnet_address_reads_as_its_script(address, script):
    assert bk.address_script(address) == script


TESTNET_WORDS = {"what": "addresses"}
OTHER_NETWORKS = {
    "testnet P2PKH, m": (
        bk.b58check_encode(b"\x6f" + bytes(20)),
        "keys-not-mainnet",
        TESTNET_WORDS,
    ),
    "testnet P2PKH, n": (
        bk.b58check_encode(b"\x6f" + b"\xff" * 20),
        "keys-not-mainnet",
        TESTNET_WORDS,
    ),
    "testnet P2SH, 2": (bk.b58check_encode(b"\xc4" + bytes(20)), "keys-not-mainnet", TESTNET_WORDS),
    "testnet segwit, tb1": (
        bk.segwit_encode(0, bytes(20), "tb"),
        "keys-not-mainnet",
        TESTNET_WORDS,
    ),
    "regtest segwit, bcrt1": (
        bk.segwit_encode(0, bytes(20), "bcrt"),
        "keys-not-mainnet",
        TESTNET_WORDS,
    ),
    "regtest in capitals": (
        bk.segwit_encode(0, bytes(20), "bcrt").upper(),
        "keys-not-mainnet",
        TESTNET_WORDS,
    ),
    # Another coin's Base58Check: a Dash address starts with X.
    "another coin's": (bk.b58check_encode(b"\x4c" + bytes(20)), "bitcoin-address-invalid", {}),
}


@pytest.mark.parametrize("what", OTHER_NETWORKS)
def test_an_address_of_another_network_is_refused_saying_which(what):
    text, code, words = OTHER_NETWORKS[what]
    with pytest.raises(bk.Refused) as e:
        bk.parse(text)
    assert (e.value.code, e.value.values) == (code, words)


# Each kind, and the highest segwit version with the shortest program: 4 bytes of script.
@pytest.mark.parametrize(
    "address", [FIRST, P2PKH, P2SH, bk.segwit_encode(1, bytes(32)), "bc1sw50qgdz25j"]
)
def test_an_addresss_script_reads_back_as_the_address(address):
    assert bk.address_of_script(bk.script_of(address)) == address


@pytest.mark.parametrize(
    "script",
    [
        b"\x6a\x04abcd",
        b"\x6a\x17" + bytes(21) + b"\x88\xac",  # P2PKH's length and ending
        b"\x6a\x15" + bytes(20) + b"\x87",  # P2SH's length and ending
        b"\x61\x02\x75\x1e",  # a segwit version past 16
    ],
    ids=["OP_RETURN", "as long as P2PKH", "as long as P2SH", "version 17"],
)
def test_a_script_of_no_address_kind_has_none(script):
    """Only a whole P2PKH, P2SH or segwit script has an address: an OP_RETURN of their length
    and ending has none."""
    assert bk.address_of_script(script) is None


def test_an_address_no_script_has():
    with pytest.raises(bk.Refused) as e:
        bk.script_of("not an address")
    assert e.value.code == "bitcoin-address-invalid"


@pytest.mark.parametrize(
    ("message", "digest"),
    [  # the published test vectors
        (b"", "9c1185a5c5e9fc54612808977ee8f548b2258d31"),
        (b"abc", "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc"),
        (b"message digest", "5d0689ef49d2fae572b881b123a85ffa21595f36"),
        (b"1234567890" * 8, "9b752e45573d4b39f4dbd3323cab82bf63326bfb"),
        (
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "12a053384a9c0c88e405a06c27dcf49ada62eb2b",
        ),
    ],
    ids=["empty", "abc", "message digest", "80 digits", "56 letters"],
)
def test_ripemd160_in_python_gives_the_published_digests(message, digest):
    assert bk.ripemd160(message).hex() == digest
    assert bk.ripemd160(message) == hashlib.new("ripemd160", message).digest()


def test_hash160_is_the_same_without_openssls_legacy_digests(monkeypatch):
    """A crash before: the fallback asked cryptography for a RIPEMD-160 it doesn't have."""
    want = bk.hash160(b"moolakata")

    def no_legacy(name, *args):
        raise ValueError(f"unsupported hash type {name}")

    monkeypatch.setattr(bk.hashlib, "new", no_legacy)
    assert bk.hash160(b"moolakata") == want


def test_points_add_as_the_curve_does():
    g = bk.G
    assert bk._add(None, g) == g and bk._add(g, None) == g
    assert bk._add(g, (g[0], bk.P - g[1])) is None, "a point and its negation"


def test_a_public_key_never_derives_a_hardened_or_invalid_child(monkeypatch):
    key = bk.extended(ZPUB)
    with pytest.raises(ValueError, match="hardened"):
        key.child(2**31)
    # Each has a chance of about 2^-128: the order lowered, or the tweak made the key's
    # negation, to reach them.
    monkeypatch.setattr(bk, "N", 1)
    with pytest.raises(ValueError, match="invalid child"):
        key.child(0)
    # BIP 32: a tweak of n or more is no key, so one exactly on the order is none either.
    h = hmac.new(key.chain, key.key + bytes(4), hashlib.sha512).digest()
    monkeypatch.setattr(bk, "N", int.from_bytes(h[:32], "big"))
    with pytest.raises(ValueError, match="invalid child"):
        key.child(0)
    monkeypatch.undo()
    x, y = bk._point(key.key)
    monkeypatch.setattr(bk, "_mul", lambda k, pt=bk.G: (x, bk.P - y))
    with pytest.raises(ValueError, match="invalid child"):
        key.child(0)


@pytest.mark.parametrize(
    ("version", "program", "address"),
    [  # BIP 350's vectors: a program whose bits don't fill its last character, and one that do;
        # the highest version with the shortest program, in capitals; the longest program; and
        # BIP 173's P2WSH, version 0's other length
        (2, "751e76e8199196d454941c45d1b3a323", "bc1zw508d6qejxtdg4y5r3zarvaryvaxxpcs"),
        (
            0,
            "751e76e8199196d454941c45d1b3a323f1433bd6",
            "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4",
        ),
        (16, "751e", "BC1SW50QGDZ25J"),
        (
            1,
            "751e76e8199196d454941c45d1b3a323f1433bd6751e76e8199196d454941c45d1b3a323f1433bd6",
            "bc1pw508d6qejxtdg4y5r3zarvary0c5xw7kw508d6qejxtdg4y5r3zarvary0c5xw7kt5nd6y",
        ),
        (
            0,
            "1863143c14c5166804bd19203356da136c985678cd4d27a1b8c6329604903262",
            "bc1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qccfmv3",
        ),
    ],
    ids=["padded", "whole", "version 16 in capitals", "40 bytes", "version 0 of 32 bytes"],
)
def test_a_segwit_program_is_written_and_read_as_bip_350s(version, program, address):
    assert bk.segwit_encode(version, bytes.fromhex(program)) == address.lower()
    assert bk.segwit_decode(address) == (version, bytes.fromhex(program))


def test_the_shortest_base58check_holds_one_byte_and_none_holds_nothing():
    """Base58Check is a payload and its 4-byte checksum: one byte reads back, four bytes of
    checksum alone are no string."""
    assert bk.b58check_decode(bk.b58check_encode(b"\x05")) == b"\x05"
    assert bk.b58check_decode(bk.b58check_encode(b"")) is None


def test_a_bech32_string_splits_at_its_last_1_and_holds_at_most_90_characters():
    """BIP 173: a prefix may hold a 1, so the separator is the last one, and the whole string,
    whatever its prefix, is at most 90 characters. Only a prefix other than bc's can show
    either: no address of bc's reaches 90 characters with a program of 40 bytes at most."""
    assert bk.segwit_decode(bk.segwit_encode(0, bytes(20), "a1"), "a1") == (0, bytes(20))
    at_most, past = (bk.segwit_encode(0, bytes(20), "a" * n) for n in (50, 51))
    assert (len(at_most), len(past)) == (90, 91)
    assert bk.segwit_decode(at_most, "a" * 50) == (0, bytes(20))
    assert bk.segwit_decode(past, "a" * 51) is None


def test_a_child_key_writes_its_parents_script():
    """BIP 32: a child's addresses are its parent's kind."""
    key = bk.extended(ZPUB)
    child = key.child(0)
    assert child.script == "p2wpkh" == key.script
    assert bk.address_of(child.child(0).key, child.script) == FIRST
