"""Output descriptors (requirements S1.6.1.4): the BIP 380 checksum, single-key and multisig
descriptors, BIP 86 taproot, and the refusals."""

import hashlib

import pytest

from moolakata.bitcoin import descriptor as dsc
from moolakata.bitcoin import keys as bk

# BIP 86's and BIP 84's test vectors, from "abandon … about".
TR_XPUB = (
    "xpub6BgBgsespWvERF3LHQu6CnqdvfEvtMcQjYrcRzx53QJjSxarj2afYWcLteoGVky7D3UKDP9QyrLprQ3VCECoY49y"
    "fdDEHGCtMMj92pReUsQ"
)
ZPUB = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkgDKf31m"
    "GDtKsAYz2oz2AGutZYs"
)


def as_xpub(z: str) -> str:
    raw = bk.b58check_decode(z)
    return bk.b58check_encode(bytes.fromhex("0488b21e") + raw[4:])


# BIP 380's vector, and two more from its reference code: its symbols' classes are packed three
# at a time, so a length of each remainder by 3 takes a path of its own.
@pytest.mark.parametrize(
    ("body", "want"),
    (("raw(deadbeef)", "89f8spxm"), ("raw(dead)", "j7p6x6xf"), ("raw(deadbe)", "vwtc7tfv")),
)
def test_the_checksum_is_bip_380s(body, want):
    assert dsc.checksum(body) == want


def test_taproot_derives_bip_86s_addresses():
    d = dsc.parse(f"tr([73c5da0a/86'/0'/0']{TR_XPUB}/<0;1>/*)")
    assert (d.kind, d.chains, d.script) == ("tr", (0, 1), "p2tr")
    assert d.address(0, 0) == "bc1p5cyxnuxmeuwuvkwfem96lqzszd02n6xdcjrs20cac6yqjjwudpxqkedrcr"


def test_single_key_descriptors_match_their_extended_keys():
    x = as_xpub(ZPUB)
    d = dsc.parse(f"wpkh([73c5da0a/84'/0'/0']{x}/0/*)")
    assert d.chains == (0,)
    assert d.address(0, 0) == "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
    assert d.address(0, 0) == bk.extended(ZPUB).address(0, 0)
    assert dsc.parse(dsc.parse(f"pkh({x}/1/*)").text()).chains == (1,)
    sh = dsc.parse(f"sh(wpkh({x}/<0;1>/*))")
    assert sh.address(1, 3).startswith("3")


def test_a_multisig_is_derived_from_all_its_keys():
    x = as_xpub(ZPUB)
    d = dsc.parse(f"wsh(sortedmulti(2,[aaaaaaaa/48'/0'/0'/2']{x}/<0;1>/*,{TR_XPUB}/<0;1>/*))")
    assert (d.kind, d.threshold, len(d.keys)) == ("wsh-sortedmulti", 2, 2)
    pubs = sorted(k.key.child(0).child(5).key for k in d.keys)
    script = b"\x52" + b"".join(b"\x21" + p for p in pubs) + b"\x52\xae"
    assert d.address(0, 5) == bk.segwit_encode(0, hashlib.sha256(script).digest())
    unsorted = dsc.parse(d.body().replace("sortedmulti", "multi"))
    assert unsorted.kind == "wsh-multi"
    # Its text, with a checksum, reads back the same.
    assert dsc.parse(d.text()).address(1, 0) == d.address(1, 0)


def test_what_is_refused():
    x = as_xpub(ZPUB)
    body = f"wpkh({x}/0/*)"
    with pytest.raises(bk.Refused) as e:
        dsc.parse(body + "#aaaaaaaa")
    assert e.value.code == "descriptor-checksum"
    for text, code in (
        (f"wpkh({x}/0/1)", "descriptor-ending"),
        (f"sh(wsh(sortedmulti(1,{x}/0/*)))", "descriptor-unsupported"),
        ("wpkh(L1aW4aubDFB7yfras2S1mN3bqg9nwySY8nkoLmJebSLD5BWv3ENZ/0/*)", "private-key"),
        (
            "wpkh(xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJxWUtg6LnF5kejMRNNU3TGtRBeJgk33yuGBxrMPHi/0/*)",
            "private-key",
        ),
    ):
        with pytest.raises(bk.Refused) as e:
            dsc.parse(text)
        assert e.value.code == code, text


def as_version(z: str, version: str) -> str:
    return bk.b58check_encode(bytes.fromhex(version) + bk.b58check_decode(z)[4:])


def _refusals():
    x = as_xpub(ZPUB)
    tpub = as_version(ZPUB, "043587cf")
    multi = (
        "Invalid multisig descriptor: its keys must share one ending, with 1 to "
        "15 keys and a threshold no higher than their number."
    )
    return (
        (f"wpkh({x}/0/*)#aaaaaaaa", "descriptor-checksum",
         "The descriptor's checksum does not match: check it was copied whole."),
        ("wpkh(é)#aaaaaaaa", "descriptor-invalid",
         "Invalid character: a descriptor cannot hold it."),
        (f"wpkh({x}/0/*", "descriptor-invalid",
         "Unsupported descriptor: use pkh(), wpkh(), sh(wpkh()), tr() or wsh() with multi() or "
         "sortedmulti()."),
        ("wpkh(0OIl/0/*)", "descriptor-invalid",
         "Invalid descriptor key: check it was copied whole."),
        (f"wpkh({tpub}/0/*)", "testnet", "Bitcoin testnet keys are unsupported: use mainnet only."),
        (f"wpkh({ZPUB}/0/*)", "descriptor-invalid", ("Unsupported descriptor key: each "
            "one must be an xpub.")),
        (f"tr({x}/0/*,{{pk({x}/1/*)}})", "descriptor-unsupported",
         "A taproot descriptor with scripts is not read yet: its key path only."),
        (f"sh(wsh(sortedmulti(1,{x}/0/*)))", "descriptor-unsupported",
         "Of sh() descriptors, only sh(wpkh(…)) is read."),
        (f"wsh(pk({x}/0/*))", "descriptor-unsupported",
         "Of wsh() descriptors, only sortedmulti and multi are read."),
        (f"wsh(multi(3,{x}/0/*,{TR_XPUB}/0/*))", "descriptor-invalid", multi),
        (f"wsh(multi(1,{x}/0/*,{TR_XPUB}/1/*))", "descriptor-invalid", multi),
        (f"wsh(multi(0,{x}/0/*))", "descriptor-invalid", multi),
        (f"wpkh({x}/0/1)", "descriptor-ending", ("Unsupported key path: a descriptor's keys must "
            "end /0/*, /1/* or /<0;1>/*.")),
        # A private key's length whose first character no WIF has is not taken for one.
        (f"wpkh(X{'1' * 51}/0/*)", "descriptor-invalid", ("Unsupported descriptor key: each "
            "one must be an xpub.")),
        (f"combo({x}/0/*)", "descriptor-unsupported", "combo() descriptors are not read."),
    )  # fmt: skip


@pytest.mark.parametrize(("text", "code", "words"), _refusals())
def test_each_refusal_says_what_is_wrong(text, code, words):
    with pytest.raises(bk.Refused) as e:
        dsc.parse(text)
    assert (e.value.code, str(e.value)) == (code, words)


def test_a_nested_segwit_descriptor_writes_out_as_read():
    x = as_xpub(ZPUB)
    d = dsc.parse(f"sh(wpkh([73c5da0a/49'/0'/0']{x}/0/*))")
    assert d.body() == f"sh(wpkh([73c5da0a/49'/0'/0']{x}/0/*))"
    assert dsc.parse(d.text()) == d


def test_a_sorted_multisig_sorts_its_derived_keys_whatever_their_order():
    x = as_xpub(ZPUB)
    pubs = sorted(
        dsc.parse(f"wpkh({k}/0/*)").keys[0].key.child(0).child(0).key for k in (x, TR_XPUB)
    )
    script = b"\x51" + b"".join(b"\x21" + p for p in pubs) + b"\x52\xae"
    want = bk.segwit_encode(0, hashlib.sha256(script).digest())
    for first, second in ((TR_XPUB, x), (x, TR_XPUB)):
        d = dsc.parse(f"wsh(sortedmulti(1,{first}/0/*,{second}/0/*))")
        assert d.address(0, 0) == want


def test_an_unsorted_multisig_keeps_its_keys_order():
    x = as_xpub(ZPUB)
    for first, second in ((TR_XPUB, x), (x, TR_XPUB)):
        d = dsc.parse(f"wsh(multi(1,{first}/0/*,{second}/0/*))")
        pubs = [k.key.child(0).child(0).key for k in d.keys]
        script = b"\x51" + b"".join(b"\x21" + p for p in pubs) + b"\x52\xae"
        assert d.address(0, 0) == bk.segwit_encode(0, hashlib.sha256(script).digest())


def test_a_key_whose_tweak_is_out_of_range_makes_no_taproot_address(monkeypatch):
    """BIP 341: a tweak at or past the curve's order makes no key (a chance of about 2^-128,
    so the order is lowered to reach it)."""
    pub = dsc.parse(f"tr({TR_XPUB}/0/*)").keys[0].key.key
    tweak = int.from_bytes(dsc._tagged("TapTweak", pub[1:]), "big")
    for order in (1, tweak):  # past it, and exactly on it
        monkeypatch.setattr(bk, "N", order)
        with pytest.raises(bk.Refused) as e:
            dsc.taproot(pub)
        assert (e.value.code, str(e.value)) == (
            "descriptor-invalid",
            "Unsupported key: it cannot make a taproot address.",
        )


def test_arguments_split_only_at_top_level_commas_however_deep():
    assert dsc._split_top("a(b(c),d),e, f") == ["a(b(c),d)", "e", "f"]


XPRV_WORDS = (
    "Private keys are not accepted: that descriptor holds an extended private key. Export the "
    "wallet's public descriptor instead. Nothing was saved."
)
WIF_WORDS = (
    "Private keys are not accepted: that descriptor holds a private key. Export the wallet's "
    "public descriptor instead. Nothing was saved."
)


# S1.6.3: an extended private key of each network and script (xprv, tprv, yprv, zprv) is
# refused by its prefix alone, before it is read: its bytes here are a public key's.
@pytest.mark.parametrize(
    "version",
    ("0488ade4", "04358394", "049d7878", "04b2430c"),
    ids=("xprv", "tprv", "yprv", "zprv"),
)
def test_an_extended_private_key_of_every_kind_is_refused_in_words(version):
    key = as_version(ZPUB, version)
    with pytest.raises(bk.Refused) as e:
        dsc.parse(f"wpkh({key}/0/*)")
    assert (e.value.code, str(e.value)) == ("private-key", XPRV_WORDS)


# S1.6.3: a WIF private key of each kind, mainnet and testnet, uncompressed (51 characters,
# 5 or 9) and compressed (52, K or L, or c), is refused.
@pytest.mark.parametrize(
    ("prefix", "suffix", "first"),
    (("80", "", "5"), ("80", "01", "KL"), ("ef", "", "9"), ("ef", "01", "c")),
    ids=("mainnet", "mainnet-compressed", "testnet", "testnet-compressed"),
)
def test_a_wif_private_key_of_every_kind_is_refused_in_words(prefix, suffix, first):
    wif = bk.b58check_encode(bytes.fromhex(prefix + "11" * 32 + suffix))
    assert (len(wif), wif[0] in first) == (51 + len(suffix) // 2, True)
    with pytest.raises(bk.Refused) as e:
        dsc.parse(f"wpkh({wif}/0/*)")
    assert (e.value.code, str(e.value)) == ("private-key", WIF_WORDS)


def test_a_descriptor_copied_across_lines_and_spaces_reads_as_written_whole():
    x = as_xpub(ZPUB)
    body = f"wpkh({x}/0/*)"
    broken = f" wpkh(\n{x[:50]}\n  {x[50:]}/0/*)\t#{dsc.checksum(body)}\n"
    assert dsc.parse(broken) == dsc.parse(body)


# S1.6.1.4: a single-key descriptor is one key, its threshold 1 as the wallet lists it, and
# reads the chains its ending names.
@pytest.mark.parametrize(
    ("text", "kind", "chains", "ending"),
    (
        ("pkh({x}/0/*)", "pkh", (0,), "/0/*"),
        ("wpkh({x}/1/*)", "wpkh", (1,), "/1/*"),
        ("tr({x}/<0;1>/*)", "tr", (0, 1), "/<0;1>/*"),
        ("sh(wpkh({x}/1/*))", "sh-wpkh", (1,), "/1/*"),
    ),
)
def test_a_single_key_descriptor_is_one_key_of_threshold_one(text, kind, chains, ending):
    d = dsc.parse(text.format(x=as_xpub(ZPUB)))
    assert (d.kind, len(d.keys), d.threshold, d.chains, d.ending) == (kind, 1, 1, chains, ending)


def test_a_multisig_reads_the_chains_its_keys_ending_names_and_writes_it_back():
    text = f"wsh(multi(1,{as_xpub(ZPUB)}/1/*,{TR_XPUB}/1/*))"
    d = dsc.parse(text)
    assert (d.kind, len(d.keys), d.threshold, d.chains, d.ending) == (
        "wsh-multi",
        2,
        1,
        (1,),
        "/1/*",
    )
    assert d.body() == text


def _distinct_xpubs(n: int) -> list[str]:
    """n valid xpubs, one key under n chain codes: a multisig's count is what is checked."""
    raw = bk.b58check_decode(as_xpub(ZPUB))
    return [bk.b58check_encode(raw[:13] + bytes([i]) * 32 + raw[45:]) for i in range(n)]


def test_a_multisig_holds_at_most_15_keys():
    """S1.6.1.4: of at most 15 keys; 15 is read, 16 refused."""
    keys = _distinct_xpubs(16)
    d = dsc.parse(f"wsh(sortedmulti(15,{','.join(k + '/0/*' for k in keys[:15])}))")
    assert (len(d.keys), d.threshold) == (15, 15)
    with pytest.raises(bk.Refused) as e:
        dsc.parse(f"wsh(sortedmulti(1,{','.join(k + '/0/*' for k in keys)}))")
    assert (e.value.code, str(e.value)) == (
        "descriptor-invalid",
        (
            "Invalid multisig descriptor: its keys must share one ending, with 1 to "
            "15 keys and a threshold no higher than their number."
        ),
    )
