"""A web address as a setting or a link takes it (moolakata/webaddress.py): one of its schemes
and a host, else refused in words."""

from moolakata.webaddress import why_not

REFUSED = "Must be a web address starting with https:// or http://."


def test_a_web_address_needs_both_its_scheme_and_a_host():
    """Either missing refuses it: another scheme with a host, or the scheme with none."""
    assert why_not("https://money.example.org") is None
    assert why_not("ftp://money.example.org") == REFUSED
    assert why_not("https://") == REFUSED
