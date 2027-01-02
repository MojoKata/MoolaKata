"""The words of an Activity entry (S10.8): the fields a change touched, listed as a sentence,
and a count of transactions with its plural. Plain entries, no database: render reads only
the entry and the names it is given."""

import json

import pytest

from moolakata.ids import SYSTEM
from moolakata.store.entities.core import Activity
from moolakata.ui.activity import TEXT, render, sentence

NAMES = {("user", "usr_jane"): "Jane", ("account", "acc_1"): "Checking"}


def _say(kind: str, **detail) -> str:
    a = Activity(id="act_1", kind=kind, actorId="usr_jane", subjectKind="account",
                 subjectId="acc_1", detail=json.dumps(detail), text="")  # fmt: skip
    return render(a, NAMES)


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        # None recorded: the entry still reads as a sentence.
        ([], "details"),
        # A field with a name of its own is said by that name.
        (["displayName"], "the name"),
        # A field without one is said as recorded.
        (["terms"], "terms"),
        (["payee", "terms"], "the payee and terms"),
        (["displayName", "memo", "plan"], "the name, the memo and plan"),
        (["date", "amount", "payee", "memo"], "the date, the amount, the payee and the memo"),
    ],
)
def test_changed_fields_are_listed_as_a_sentence(fields, said):
    """The fields are named in their order, the last joined by "and", the rest by commas."""
    assert _say("account.updated", fields=fields) == f"Jane changed {said} of Checking"


def test_no_fields_recorded_says_details():
    """An entry recording no fields at all names "details" rather than nothing."""
    assert _say("account.updated") == "Jane changed details of Checking"


@pytest.mark.parametrize(
    ("added", "said"),
    [(0, "0 new transactions"), (1, "1 new transaction"), (2, "2 new transactions")],
)
def test_a_count_of_transactions_is_plural_except_for_one(added, said):
    """One transaction is singular; none and more than one are plural."""
    assert _say("account.imported", added=added) == f"Jane imported {said} into Checking"


@pytest.mark.parametrize(("count", "said"), [(1, "1 transaction"), (3, "3 transactions")])
def test_a_count_without_an_adjective_reads_plainly(count, said):
    """A count with no adjective has a single space between the number and the noun."""
    assert _say("transaction.categorized", count=count) == (
        f"Jane changed the category of {said} in Checking"
    )


WHO = {
    ("user", "usr_jane"): "Jane",
    ("user", SYSTEM): "System",
    ("account", "acc_1"): "Checking",
    ("group", "grp_1"): "Family",
    ("link", "lnk_1"): "Oak Street",
}


def _row(kind: str, actor="usr_jane", via=None, kind_of=None, about=None, text="",
         **detail) -> Activity:  # fmt: skip
    return Activity(id="act_1", kind=kind, actorId=actor, via=via, subjectKind=kind_of,
                    subjectId=about, detail=json.dumps(detail), text=text)  # fmt: skip


def _entry(kind: str, **kw) -> str:
    return render(_row(kind, **kw), WHO)


@pytest.mark.parametrize(
    ("actor", "via", "said"),
    [
        ("usr_jane", None, "Jane"),
        ("usr_jane", "access token Claude", "Jane"),
        # The server's own, and the host's commands: System by name (S10.1.10). What it was
        # done through is the entry's via, beside the sentence, never in it.
        (SYSTEM, None, "System"),
        (SYSTEM, "the host", "System"),
    ],
)
def test_an_entry_names_who_made_it_a_user_or_system(actor, via, said):
    """Each entry names who made it (S10.8): a user by name, or System (S10.1.10)."""
    assert _entry("backups.started", actor=actor, via=via) == f"{said} started a backup"


@pytest.mark.parametrize(
    ("about", "grantee", "allow", "said"),
    [
        ("acc_1", "grp_1", "write", "Jane shared Checking with Family (write)"),
        # Deleted since, or never known here: still a sentence, naming no id.
        ("acc_gone", "grp_gone", "read", "Jane shared something with someone (read)"),
    ],
)
def test_a_share_names_its_item_and_grantee_or_something_and_someone(about, grantee, allow, said):
    """A share's entry names the item and who it is shared with, as they are named here; what
    is not known reads as "something" and "someone"."""
    got = _entry("share.given", actor="usr_jane", kind_of="account", about=about,
                 granteeKind="group", granteeId=grantee, allow=allow)  # fmt: skip
    assert got == said


@pytest.mark.parametrize(
    ("count", "shares", "said"),
    [
        (
            3,
            ["Jane's Checking", "Family's budget"],
            "3 changed items: Jane's Checking; Family's budget",
        ),
        (2, ["Jane's Checking"], "2 changed items: Jane's Checking"),
        # No share changed: nothing follows the count.
        (2, [], "2 changed items"),
    ],
)
def test_a_link_exchange_says_how_many_items_and_which_shares(count, shares, said):
    """A pull says how many items came over and the shares they changed, joined by "; "."""
    got = _entry("link.pulled", kind_of="link", about="lnk_1", count=count, shares=shares)
    assert got == f"Oak Street sent {said}"


def test_a_price_source_is_named_as_recorded():
    """A price source's entry names the source it recorded."""
    got = _entry("prices.source-added", actor="usr_jane", source="Tiingo")
    assert got == "Jane added the price source Tiingo"


def test_an_unlock_names_the_master_keys_fingerprint():
    """An unlock names the fingerprint of the key it opened with (S15.6.5)."""
    got = _entry("key.unlocked", fingerprint="ab12 cd34")
    assert got == "The server was unlocked with the recovery phrase (ab12 cd34)"


@pytest.mark.parametrize(
    ("attested", "said"),
    [(True, "version 1.6.0 (attested)"), (False, "version 1.6.0-dev (not attested)")],
)
def test_a_release_uploaded_names_it_and_whether_it_is_attested(attested, said):
    """S11.8: each release uploaded into the releases, by whom and whether it is attested,
    never by the product's name."""
    version = "1.6.0" if attested else "1.6.0-dev"
    got = _entry("release.uploaded", actor="usr_jane", version=version, attested=attested)
    assert got == f"Jane uploaded {said} into the releases"


def test_a_release_chosen_for_a_copy_names_it_and_the_copy():
    """S11.8, S11.10.2: the upload an admin chose for a source that reports no build."""
    got = _entry("link.release-picked", actor="usr_jane", kind_of="link", about="lnk_1",
                 version="1.6.0-dev", attested=False)  # fmt: skip
    assert got == "Jane chose version 1.6.0-dev (not attested) for the linked copy from Oak Street"


def test_a_release_removed_names_it_and_its_build():
    """S11.8: an admin's removal of a release from the repository, its build by its short id."""
    got = _entry("release.removed", actor="usr_jane", version="1.6.0", build="ab" * 32,
                 attested=True)  # fmt: skip
    assert got == "Jane removed version 1.6.0 build abababab (attested) from the releases"


def test_a_kind_without_words_is_recorded_as_its_actor_and_kind():
    """An entry of a kind with no words of its own is recorded saying who and what."""
    assert sentence(_row("ledger.mended", actor="usr_jane"), WHO) == "Jane: ledger.mended"


def test_an_entry_is_recorded_with_the_words_its_kind_makes():
    """S17.3.11: the words an entry keeps are those its kind makes as it is recorded."""
    row = _row("prices.source-added", source="Tiingo")
    assert sentence(row, WHO) == render(row, WHO) == "Jane added the price source Tiingo"


def test_a_kind_retired_from_the_table_reads_as_it_was_recorded():
    """S17.3.11, docs/schema.md §11: an entry whose kind the table no longer has reads
    the words made when it was recorded."""
    kept = "Jane mended the ledger of Checking"
    assert "ledger.mended" not in TEXT
    assert _entry("ledger.mended", kind_of="account", about="acc_1", text=kept) == kept


def test_an_entry_missing_a_value_its_words_name_reads_as_it_was_recorded():
    """S17.3.11: a kind whose words name a value the entry does not record (its template
    changed since) reads the words made when it was recorded."""
    kept = "Jane added a price source"
    assert _entry("prices.source-added", text=kept) == kept


def test_an_entry_its_table_still_makes_reads_as_the_table_makes_it_now():
    """S17.3.11: while the table makes an entry's words, they follow the table as it is
    now, never the words kept with it."""
    got = _entry("prices.source-added", source="Tiingo", text="older words")
    assert got == "Jane added the price source Tiingo"


# What every writer of a kind records, by key, for the kinds whose words name it.
RECORDED = {"count": 2, "allow": "read", "added": 3, "source": "Tiingo", "fingerprint": "ab12",
            "from": "Food", "to": "Groceries",
            "keptFrom": [{"code": "entry.keep-parents", "values": {}}],
            "keptTo": [{"code": "entry.years", "values": {"n": 7}}],
            "name": "Rent", "tool": "list_accounts",
            "why": "restart", "files": 1200, "key": "cd34", "documents": 2, "secrets": 1,
            "subject": "Welcome", "gift": "Kite", "budget": "the budget from 2026",
            "plan": "Lisa's birthday", "changes": [["the status", "idea", "bought"]],
            "note": "Bank fee refunded", "granteeKind": "user", "granteeId": "usr_jo",
            "version": "1.6.0", "attested": True,
            "arch": "amd64", "emailKind": "Invitation", "label": "Jane's Schwab"}  # fmt: skip


@pytest.mark.parametrize("kind", sorted(TEXT))
def test_every_kinds_words_are_filled_from_what_its_entry_records(kind):
    """An Activity list holding an entry of any kind is answered (S10.8): each value a kind's
    words name is worked out from what its writers record, none left unfilled."""
    got = _entry(kind, actor="usr_jane", kind_of="account", about="acc_1", **RECORDED)
    assert got and "{" not in got


@pytest.mark.parametrize(
    ("documents", "secrets", "said"),
    [
        (0, 0, "0 documents and 0 secrets"),
        (1, 1, "1 document and 1 secret"),
        (2, 3, "2 documents and 3 secrets"),
    ],
)
def test_a_restores_check_says_how_many_documents_and_secrets_dont_open(documents, secrets, said):
    """S15.6.8: the unlock after a restore records how many documents and secrets it can't
    open, each count with its noun, one said singular (GH #832)."""
    got = _entry("db.restore-checked", documents=documents, secrets=secrets, setAside=0)
    assert got == f"After the restore: {said} do not open"


def test_a_forgotten_previous_key_is_named_by_its_fingerprint():
    """S15.7.1.4: forgetting the previous key names it by the fingerprint recorded (GH #857)."""
    got = _entry("keys.previous-forgotten", actor="usr_jane", key="cd34 ef56")
    assert got == "Jane forgot the previous key cd34 ef56"


def test_an_opened_email_names_its_kind():
    """Opening a kept email names whom it is to and its kind, as recorded (S19.7.3.4): the
    entry is about no item, so it names the email's kind, not an item's name (GH #810)."""
    got = _entry("email.opened", actor="usr_jane", to="bob@example.com", emailKind="Invitation")
    assert got == "Jane opened a kept email to bob@example.com: Invitation"


def test_a_gift_plans_entry_names_the_plan_and_what_each_field_was_and_became():
    """S7.8.8: a plan's entries name it as it was named then, and a change says what each field
    was and became, an amount only by its name (R3.8)."""
    said = [["the status", "idea", "bought"], ["the year", None, "2026"], ["the cost", None, None]]
    got = _entry("gift.changed", actor="usr_jane", gift="Kite", plan="Lisa's birthday",
                 changes=said)  # fmt: skip
    assert got == (
        "Jane changed the status from idea to bought, the year from none to 2026 and the cost "
        "of the gift “Kite” in Lisa's birthday"
    )
    assert _entry("gift.made", actor="usr_jane", gift="Kite") == "Jane added the gift “Kite”"
    assert _entry("gift-plan.changed", actor="usr_jane", plan="X", changes=[]) == (
        "Jane changed nothing of the gift plan X"
    )


def test_only_the_welcome_makes_the_master_key_so_only_its_making_has_words():
    """S12.14, S15: the master key is made by the welcome, which records `key.made-welcome`;
    the host has no command that makes one, so no words name a key made on the host."""
    assert "key.made-welcome" in TEXT
    assert "key.made" not in TEXT


def test_a_balance_adjustment_names_its_note_and_never_its_amount():
    """S1.11.4: a difference accepted as a balance adjustment shows in Activity with its note;
    its amount is never named (R3.8)."""
    got = _entry("account.balance-adjusted", actor="usr_jane", kind_of="account", about="acc_1",
                 note="Bank fee refunded", amount="42.18")  # fmt: skip
    assert got == "Jane adjusted the balance of Checking: Bank fee refunded"


@pytest.mark.parametrize("kind", ["keys.reencrypt-cancelled", "loan.payment"])
def test_entries_nothing_records_have_no_words(kind):
    """A scheduled re-encryption is never cancelled (S15), and a loan payment is a transaction,
    which is not an Activity entry (S10.8): neither kind has words (GH #884)."""
    assert kind not in TEXT


def test_a_field_emptied_by_a_change_says_it_became_none():
    """S7.8.8: a field a change emptied says what it was and that it became none."""
    got = _entry("gift.changed", actor="usr_jane", gift="Kite", plan="Lisa's birthday",
                 changes=[["the store", "Toyland", None]])  # fmt: skip
    assert (
        got == "Jane changed the store from Toyland to none of the gift “Kite” in Lisa's birthday"
    )
