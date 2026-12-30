"""Settings' routes and the save of a setting (requirements S16): who may save one, what a save
refuses at its key, and the sections' own routes' refusals, each with its code and words."""

import json

import pytest
from conftest import make_user, sign_in
from edits import remove, save_settings
from test_save import create, new, post

from moolakata.ids import SYSTEM
from moolakata.keys import master


def _error(r, status: int):
    assert r.status_code == status, r.text
    return r.json()["errors"][0]


def test_only_an_admin_saves_a_setting(server, admin_client):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    e = _error(post(jane, [create("Setng", new("Setng"), key="serverName", value="x")]), 403)
    assert (e["code"], e["message"]) == ("admins-only", "Only admins can do this.")


def test_a_setting_is_saved_once_by_its_key_and_keeps_it(admin_client):
    """S16: a setting is one record per key, made once, then changed; its key never moves."""
    e = _error(post(admin_client, [create("Setng", new("Setng"), key="nope", value=1)]), 422)
    assert (e["field"], e["code"], e["message"]) == ("key", "setting-unknown", "Not a setting.")
    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    again = post(admin_client, [create("Setng", new("Setng"), key="serverName", value="x")])
    e = _error(again, 409)
    assert (e["field"], e["code"]) == ("key", "setting-saved")
    assert e["message"] == "Already saved: change it."
    ref = admin_client.get("/ui/api/settings").json()["records"]["serverName"]
    op = {"op": "update", "entity": "Setng", "id": ref["id"], "version": ref["version"]}
    e = _error(post(admin_client, [{**op, "fields": {"key": "smtpHost"}}]), 422)
    assert (e["field"], e["code"], e["message"]) == ("key", "setting-fixed",
                                                     "Cannot change a setting's key.")  # fmt: skip
    e = _error(post(admin_client, [{**op, "id": new("Setng")}]), 404)
    assert (e["code"], e["message"]) == ("not-found", "Not found")


def test_a_setting_the_server_keeps_is_refused_at_its_key(admin_client):
    """S1.6.2.4: a node's certificate pin is written by its own route, never by a save."""
    r = post(admin_client, [create("Setng", new("Setng"), key="bitcoinNodeCert", value="ab")])
    e = _error(r, 422)
    assert (e["field"], e["code"], e["message"]) == ("key", "setting-internal",
                                                     ("Cannot change this setting: the "
                                                         "server keeps it itself."))  # fmt: skip


def _answered(r) -> dict:
    assert r.status_code == 200, r.text
    rec = r.json()["saved"][0]["record"]
    return {"key": rec["key"], "value": rec["value"]}


def _sealed_smtp(server, admin_client) -> dict:
    """Settings › Email's host saved and a Courier paired, so a password sealed for that host
    saves (S19.6.2): the box as the browser sends it."""
    from standin_courier import paired_courier, sealed

    paired_courier(server)
    assert save_settings(admin_client, {"smtpHost": "smtp.home.lan"}).status_code == 200
    return sealed("smtp.home.lan")


def test_a_save_answers_a_setting_as_it_now_stands(server, admin_client):
    """S13.8.11: the save's answer is each record as saved; a password is never read back
    (S14.4), so its value answers null."""
    assert _answered(save_settings(admin_client, {"serverName": "doe-home"})) == {
        "key": "serverName",
        "value": "doe-home",
    }
    # Changed by an update sending only its value: the key is the record's own.
    assert _answered(save_settings(admin_client, {"serverName": "doe-away"})) == {
        "key": "serverName",
        "value": "doe-away",
    }
    box = _sealed_smtp(server, admin_client)
    assert _answered(save_settings(admin_client, {"smtpPassword": box})) == {
        "key": "smtpPassword",
        "value": None,
    }


def test_a_password_setting_is_a_sealed_box_or_none(server, admin_client):
    """S19.6.2, S14.4: a password a section saves is a box sealed for Courier, with the host it
    was sealed for and when, or none to clear it; a password in the clear is refused."""
    box = _sealed_smtp(server, admin_client)
    for bad in ("", 7, "app password", {"box": "x"}, {**box, "sealedAt": "yesterday"},
                {**box, "sealedAt": "2026-12-28T07:00:00"}):  # fmt: skip
        e = _error(save_settings(admin_client, {"smtpPassword": bad}), 422)
        want = ("smtpPassword", "box-invalid", "Must be a credential sealed for Courier.")
        assert (e["field"], e["code"], e["message"]) == want
    assert save_settings(admin_client, {"smtpPassword": None}).status_code == 200


def _row(server, key: str):
    from sqlalchemy import select

    from moolakata.store.entities.core import Setting

    with server.db.read(unscoped="test") as s:
        row = s.scalars(select(Setting).where(Setting.key == key)).one()
        s.expunge(row)
        return row


def test_a_password_settings_row_holds_no_copy_of_it(server, admin_client):
    """S14.4, S19.6.2: the box is kept for Courier apart from the record, so a password
    setting's row holds no value (JSON null), never the box nor a placeholder; and its record
    never answers one, whatever its row held."""
    from moolakata.store.entities.core import Setting
    from moolakata.ui import settings as settings_ui

    box = _sealed_smtp(server, admin_client)
    assert save_settings(admin_client, {"smtpPassword": box}).status_code == 200
    row = _row(server, "smtpPassword")
    assert row.value == "null"
    assert not any(box["box"] in str(v) for v in vars(row).values())
    held = Setting(updatedById=SYSTEM, id=row.id, key="smtpPassword", value='"app password"')
    assert settings_ui._setting_current(None, held) == {"key": "smtpPassword", "value": None}


def test_a_setting_records_who_saved_it(server, admin_client):
    """schema.md: a setting's updatedById is who last saved it, a password included (its box
    kept apart, S19.6.2)."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
    box = _sealed_smtp(server, admin_client)
    assert save_settings(admin_client, {"smtpPassword": box}).status_code == 200
    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    assert _row(server, "smtpPassword").updatedById == admin
    assert _row(server, "serverName").updatedById == admin


def test_the_stub_bitcoin_source_is_only_for_dev_modes_stubs(server, admin_client):
    """S1.6: the stub source answers made-up chains, so only a server started with --stubs
    takes it."""
    assert not server.config.stubs
    e = _error(save_settings(admin_client, {"bitcoinSource": "stub"}), 422)
    assert (e["field"], e["code"]) == ("bitcoinSource", "source-unknown")
    assert e["message"] == "Only with dev mode's stubs (--stubs)."


def test_a_network_setting_needs_the_password_again(server, admin_client):
    """S13.7.2, S16.14: who may reach the app, a link or the connector is changed only with
    the password given in the last 10 minutes."""
    from conftest import stale

    stale(server)
    e = _error(save_settings(admin_client, {"networkLinkRanges": ["10.0.0.0/8"]}), 403)
    assert (e["code"], e["message"]) == ("reauth-required",
                                         "Your password is required again to do this.")  # fmt: skip


def test_sign_up_without_email_is_refused_at_the_record_that_turned_it_on(admin_client):
    """S10.1.4, S13.8.11.4: sign-up sends links by email, so turning it on without SMTP and
    the public URL is refused at the record of the setting that did it, not at the first
    record of the save."""
    name, signup = new("Setng"), new("Setng")
    ops = [create("Setng", name, key="serverName", value="doe-home"),
           create("Setng", signup, key="signupEnabled", value=True)]  # fmt: skip
    e = _error(post(admin_client, ops), 422)
    assert (e["field"], e["code"], e["id"]) == ("signupEnabled", "signup-needs-email", signup)
    assert e["message"] == (
        "Cannot turn on sign-up yet: it sends links by email. Set up SMTP and the public URL first."
    )


def test_sign_in_over_none_is_refused_at_the_record_that_chose_none(admin_client):
    """S16.2, S13.8.11.4: a password never goes to the mail server unencrypted, so security
    None with a username is refused at the record of the setting that chose None, not at the
    first record of the save."""
    name, user, security = new("Setng"), new("Setng"), new("Setng")
    ops = [create("Setng", name, key="serverName", value="doe-home"),
           create("Setng", user, key="smtpUsername", value="money@home.lan"),
           create("Setng", security, key="smtpSecurity", value="none")]  # fmt: skip
    e = _error(post(admin_client, ops), 422)
    assert (e["field"], e["code"], e["id"]) == ("smtpSecurity", "sign-in-needs-tls", security)
    assert e["message"] == "Must be STARTTLS or TLS to sign in."


def test_a_settings_change_is_recorded_for_admins_with_every_field_it_changed(server, admin_client):
    """S16, S16.2: one Activity entry per save that changes settings, by its admin, shown to
    admins, naming every field changed, a password a new mail server cleared among them."""
    import json

    from sqlalchemy import select
    from standin_courier import paired_courier, sealed

    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User

    paired_courier(server)
    first = {"smtpHost": "smtp.home.lan", "smtpPassword": sealed("smtp.home.lan")}
    assert save_settings(admin_client, first).status_code == 200
    moved = {"smtpHost": "mail.home.lan", "serverName": "doe-home"}
    assert save_settings(admin_client, moved).status_code == 200
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
        rows = s.scalars(select(Activity).where(Activity.kind == "settings.changed")).all()
        entries = sorted((json.loads(a.detail)["fields"], a.actorId, a.forAdmins) for a in rows)
    assert entries == [
        (["serverName", "smtpHost", "smtpPassword"], admin, True),
        (["smtpHost", "smtpPassword"], admin, True),
    ]
    # A new host clears the password, which is typed again for it (S19.6.3).
    password = admin_client.get("/ui/api/settings/email").json()["password"]
    assert password is None


def test_the_hosts_the_server_may_reach_are_never_the_smtp_or_bitcoin_ones(server, admin_client):
    """S13.5, S19.7.2, S19.7.3: the egress guard reaches none of the hosts Settings name for
    Courier: neither the mail server nor the bitcoin explorer an admin chose."""
    from test_accounts import new_account

    assert save_settings(admin_client, {"smtpHost": "smtp.home.lan"}).status_code == 200
    hosts, named = server.guard.snapshot()
    assert "smtp.home.lan" not in hosts and "smtp" not in named
    new_account(admin_client, name="Cold storage", type="crypto-wallet")
    url = {"bitcoinSource": "esplora", "bitcoinEsploraUrl": "https://esplora.home.lan/api"}
    assert save_settings(admin_client, url).status_code == 200
    hosts, named = server.guard.snapshot()
    assert "esplora.home.lan" not in hosts and "bitcoin" not in named


def test_reading_jobs_changed_while_reading_is_off_resize_the_reader_and_queue_nothing(
    server, admin_client, monkeypatch
):
    """S9.8.7: Jobs at a time is taken up by the reader from the save on; with Read receipts
    off nothing is queued. The reader, a worker process, is a stand-in."""
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    seen = []

    class Reader:
        def resize(self):
            seen.append("resize")

        def queue(self, rid):
            seen.append(rid)

    monkeypatch.setattr(server, "reader", Reader())
    assert save_settings(admin_client, {"receiptReadJobs": 2}).status_code == 200
    assert seen == ["resize"]


def _no_email(server, username: str) -> None:
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    with server.db.tx(unscoped="test") as s:
        s.scalars(select(User).where(User.username == username)).one().email = None


def test_a_test_email_needs_an_address_to_send_to(server, admin_client):
    _no_email(server, "admin")
    r = admin_client.post("/ui/api/settings/email/test")
    assert r.status_code == 409 and r.json()["code"] == "no-email"
    assert r.json()["detail"] == "Your profile has no email address to send to."


def test_an_email_not_kept_isnt_found(admin_client):
    r = admin_client.get("/ui/api/settings/email/outbox/Email_00000000000000000000000000")
    assert r.status_code == 404 and r.json()["detail"] == "No such email."


def test_the_bitcoin_test_asks_courier_and_says_what_failed(
    server, admin_client, monkeypatch, courier_ready
):
    """S1.6.2.5, S19.7.2: Test asks the saved node through Courier, and a failure is answered
    with its words; the server's own guard never lets the node's host through."""
    from types import SimpleNamespace

    from moolakata.bitcoin import sources, sync

    seen = []

    def failing():
        seen.append(server.guard.snapshot()[1].get("bitcoin"))
        raise sources.SourceError("The Bitcoin node refused the RPC user or password.")

    monkeypatch.setattr(sync, "source", lambda srv, s, a=None: SimpleNamespace(test=failing))
    assert not server.config.stubs
    r = admin_client.post("/ui/api/settings/bitcoin/test")
    assert r.status_code == 502 and r.json()["code"] == "source-failed"
    assert r.json()["detail"] == "The Bitcoin node refused the RPC user or password."
    assert seen == [None], "nothing of the node's let through the server's guard"


def test_key_storage_answers_what_isnt_there(server, admin_client, master_key, monkeypatch):
    """S15.7.1, S15.8, S16.12: a rotation's phrase no longer on offer, a copy or a previous key
    that isn't there, and Backup Now when the task can't run are each answered as such; a
    phrase that isn't twelve words is a wrong phrase."""
    from moolakata.keys import phrase

    body = {"token": "gone", "words": {"1": "abandon"}, "phrase": "x"}
    r = admin_client.post("/ui/api/settings/keys/rotate", json=body)
    assert r.status_code == 410 and r.json()["code"] == "phrase-gone"
    assert r.json()["detail"] == "That phrase is not on offer now: show a new one."
    path = "/ui/api/settings/keys/copies/moolakata-20260101-000000"
    r = admin_client.request("DELETE", path, json={"phrase": "not twelve words"})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "phrase-wrong"
    words = " ".join(phrase.to_words(master_key))
    r = admin_client.request("DELETE", path, json={"phrase": words})
    assert r.status_code == 404 and r.json()["detail"] == "No such copy."
    r = admin_client.delete("/ui/api/settings/keys/previous/0000-0000")
    assert r.status_code == 404 and r.json()["detail"] == "No such previous key."
    monkeypatch.setattr(server.tasks, "run_now", lambda *a, **k: False)
    r = admin_client.post("/ui/api/settings/backups/run")
    assert r.status_code == 503 and r.json()["code"] == "not-available"
    assert r.json()["detail"] == "Backups cannot run right now."


def test_a_setting_changed_or_put_back_only_by_an_admin(server, admin_client):
    """S16: a user who isn't an admin changes no setting; a setting saved again as it is
    records nothing in Activity; one deleted is back to its default."""
    from sqlalchemy import func, select

    from moolakata.store.entities.core import Activity

    def changes():
        with server.db.read(unscoped="test") as s:
            q = select(func.count()).where(Activity.kind == "settings.changed")
            return s.scalar(q.select_from(Activity))

    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    before = changes()
    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    assert changes() == before, "nothing changed, nothing recorded"
    ref = admin_client.get("/ui/api/settings").json()["records"]["serverName"]
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    op = {"op": "update", "entity": "Setng", "id": ref["id"], "version": ref["version"],
          "fields": {"value": "mine"}}  # fmt: skip
    e = _error(post(jane, [op]), 403)
    assert (e["code"], e["message"]) == ("admins-only", "Only admins can do this.")
    gone = {"op": "delete", "entity": "Setng", "id": ref["id"], "version": ref["version"]}
    assert post(admin_client, [gone]).status_code == 200
    assert admin_client.get("/ui/api/settings").json()["values"]["serverName"] != "doe-home"


def test_a_sign_in_over_none_saved_before_lets_other_settings_save(server, admin_client):
    """S16.2: security None with a username, from before the rule, refuses only a save of
    Email's sign-in keys; any other setting still saves."""
    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpSecurity", "none", SYSTEM)
        settings.put(s, "smtpUsername", "money@home.lan", SYSTEM)
    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    e = _error(save_settings(admin_client, {"smtpUsername": "m@home.lan"}), 422)
    assert e["code"] == "sign-in-needs-tls"


def test_re_read_all_queues_every_document_for_the_reader(server, admin_client, monkeypatch):
    """S9.8.6: Re-read all hands every document to the reader at once."""
    from test_documents import png, upload

    make_user(server, "jane")
    rid = upload(sign_in(server, "jane"), png((1, 2, 3))).json()["id"]
    queued = []
    monkeypatch.setattr(
        server, "reader", type("R", (), {"queue": lambda self, x: queued.append(x)})()
    )
    r = admin_client.post("/ui/api/settings/documents/reread")
    assert r.status_code == 200, r.text
    assert queued == [rid]


def test_key_storage_shows_a_restore_a_scheduled_and_a_last_re_encryption(
    admin_client, monkeypatch
):
    """S15.7.2, S14.6: what the host's files say of a restore, a re-encryption waiting for the
    restart and the last one finished is shown in Key Storage."""
    from moolakata.store import maintenance, reencrypt

    restore = {"at": "2026-10-01T03:00:00+00:00", "source": "b1"}
    journal = {"scheduledAt": "2026-10-02T03:00:00+00:00", "steps": [1]}
    report = {"finishedAt": "2026-10-03T03:00:00+00:00", "why": "rotation"}
    monkeypatch.setattr(maintenance, "restore_report", lambda c: restore)
    monkeypatch.setattr(reencrypt, "journal", lambda c: journal)
    monkeypatch.setattr(reencrypt, "report", lambda c: report)
    v = admin_client.get("/ui/api/settings/keys").json()
    assert v["lastRestore"]["source"] == "b1"
    assert v["lastRestore"]["at"].startswith("2026-10-01")
    assert v["scheduled"]["why"] == "settings" and v["scheduled"]["started"] is True
    assert v["lastReencryption"]["why"] == "rotation" and v["lastReencryption"]["copies"] == {}
    monkeypatch.setattr(maintenance, "restore_report", lambda c: {"source": "b2"})
    assert admin_client.get("/ui/api/settings/keys").json()["lastRestore"]["at"] is None


def test_key_storage_shows_every_part_of_the_restore_schedule_and_re_encryption_files(
    server, admin_client
):
    """S15.7.2, S14.6: Key Storage shows all a restore's report, a scheduled re-encryption's
    reason and copies' choices, and the last run's report says, each list and outcome as the
    host's files hold it: what was set aside or couldn't be opened, and a rotation that didn't
    finish."""
    import json

    from moolakata.store import maintenance, reencrypt

    # The files as the unlock's restore check and the re-encryption's run write them.
    maintenance.write_restore_report(
        server.config,
        {
            "at": "2026-10-01T03:00:00+00:00",
            "source": "b1.db",
            "documentsSetAside": ["r1.mkr"],
            "documentsUnopened": ["r2.mkr"],
            "secretsUnopened": ["Setting/smtpPassword"],
        },
    )
    reencrypt.schedule(server.config, {"b2.db": "delete"}, None, "host")
    (server.config.data_dir / reencrypt.REPORT).write_text(
        json.dumps(
            {
                "why": "rotation",
                "finishedAt": "2026-10-03T03:00:00+00:00",
                "backup": "b3.db",
                "documentsSetAside": ["r3.mkr"],
                "secretsSetAside": ["Setting/smtpPassword"],
                "copies": {"b3.db": "reencrypted"},
                "rotationUnfinished": "e5f6-a7b8",
            }
        )
    )
    v = admin_client.get("/ui/api/settings/keys").json()
    assert v["lastRestore"] == {
        "at": "2026-10-01T03:00:00Z",
        "source": "b1.db",
        "documentsSetAside": ["r1.mkr"],
        "documentsUnopened": ["r2.mkr"],
        "secretsUnopened": ["Setting/smtpPassword"],
    }
    assert {k: v["scheduled"][k] for k in ("why", "copies", "started")} == {
        "why": "host",
        "copies": {"b2.db": "delete"},
        "started": False,
    }
    assert v["lastReencryption"] == {
        "finishedAt": "2026-10-03T03:00:00Z",
        "why": "rotation",
        "documentsSetAside": ["r3.mkr"],
        "secretsSetAside": ["Setting/smtpPassword"],
        "copies": {"b3.db": "reencrypted"},
        "rotationUnfinished": "e5f6-a7b8",
    }


def test_verify_key_waits_out_a_failing_names_slowing(server, admin_client, monkeypatch):
    """S13.7.5.1: a login that keeps failing is slowed before its phrase is checked."""
    waited = []
    monkeypatch.setattr(server.sign_in, "delay", lambda *a: waited.append(a) or 0.001)
    r = admin_client.post("/ui/api/settings/keys/verify", json={"phrase": "not a phrase"})
    assert r.status_code == 422 and waited


def test_the_key_test_says_which_part_fails(server, admin_client, monkeypatch):
    """S15.6: Test names what doesn't open: a keyring wrapped under another key, a secret that
    won't open; and says so when a secret does."""
    from types import SimpleNamespace

    from moolakata.keys import master
    from moolakata.keys import secrets as sealing
    from moolakata.store.repos import secrets as secret_repo

    with server.db.tx(unscoped="test") as s:
        secret_repo.put(s, server.keys.secrets, *SECRET, "a secret", SYSTEM)
    t = admin_client.post("/ui/api/settings/keys/test").json()
    assert t["ok"] and {"name": "Secrets", "ok": True, "detail": "a secret opens"} in t["checks"]
    real = master.read_keyring(server.config.keyring_path)
    other = SimpleNamespace(master_id=b"\x01" * 16, previous=real.previous)
    monkeypatch.setattr(master, "read_keyring", lambda p: other)

    def broken(*a):
        raise sealing.SecretError("no")

    monkeypatch.setattr(sealing, "open_sealed", broken)
    t = admin_client.post("/ui/api/settings/keys/test").json()
    named = {x["name"]: x for x in t["checks"]}
    assert not t["ok"] and not named["Key storage"]["ok"]
    assert named["Key storage"]["detail"].startswith("the keyring on disk is wrapped under ")
    assert named["Secrets"] == {"name": "Secrets", "ok": False, "detail": "a secret does not open"}


def _offer(admin_client):
    offer = admin_client.post("/ui/api/settings/keys/rotate/phrase").json()
    return {"token": offer["token"],
            "words": {str(n): offer["words"][n - 1] for n in offer["check"]}}  # fmt: skip


def test_a_rotation_refused_by_its_phrase_or_a_pending_re_encryption(
    server, admin_client, master_key, monkeypatch
):
    """S15.7.1: a phrase that isn't twelve words is a wrong one; a rotation while a
    re-encryption waits for the restart is refused; in dev mode a rotation's phrase is kept
    for the next start."""
    import dataclasses

    from moolakata import runtime
    from moolakata.config import RefuseStart
    from moolakata.dev import devmode
    from moolakata.keys import phrase
    from moolakata.store import maintenance

    r = admin_client.post("/ui/api/settings/keys/rotate",
                          json={**_offer(admin_client), "phrase": "not twelve words"})  # fmt: skip
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "phrase-wrong"
    words = " ".join(phrase.to_words(master_key))

    def pending(*a):
        raise RefuseStart("a re-encryption waits for the restart")

    monkeypatch.setattr(maintenance, "rotate_running", pending)
    r = admin_client.post("/ui/api/settings/keys/rotate",
                          json={**_offer(admin_client), "phrase": words})  # fmt: skip
    assert r.status_code == 409 and r.json()["code"] == "reencrypt-pending"
    assert r.json()["detail"] == "a re-encryption waits for the restart"
    kept = []
    monkeypatch.setattr(maintenance, "rotate_running", lambda cfg, store, *a: (store, {}))
    monkeypatch.setattr(runtime, "restart", lambda srv: None)
    monkeypatch.setattr(devmode, "remember_phrase", lambda cfg, key: kept.append(key))
    monkeypatch.setattr(server, "config", dataclasses.replace(server.config, dev=True))
    r = admin_client.post("/ui/api/settings/keys/rotate",
                          json={**_offer(admin_client), "phrase": words})  # fmt: skip
    assert r.status_code == 200, r.text
    assert len(kept) == 1 and master.fingerprint(kept[0]) == r.json()["fingerprint"]


def test_a_previous_key_forgotten_is_recorded(server, admin_client, monkeypatch):
    """S15.7.1: a previous key nothing needs is dropped from the keyring's list."""
    from sqlalchemy import select

    from moolakata.store import copies
    from moolakata.store.entities.core import Activity

    monkeypatch.setattr(copies, "forget_previous", lambda cfg, fp: True)
    r = admin_client.delete("/ui/api/settings/keys/previous/AAAA-BBBB")
    assert r.status_code == 200 and r.json()["deleted"]["id"] == "AAAA-BBBB"
    with server.db.read(unscoped="test") as s:
        kinds = s.scalars(select(Activity.kind)).all()
    assert "keys.previous-forgotten" in kinds


def test_backups_pass_over_a_copy_they_cant_read_and_backup_now_starts(
    server, admin_client, monkeypatch
):
    """S16.12: a backup whose manifest can't be read isn't listed; fewer days than are kept
    takes the phrase, and words that aren't one are a wrong phrase; Backup Now starts the
    task and records it."""
    import datetime as dt
    import json

    from moolakata.store import maintenance

    # Four days of backups, as the backup task leaves them: a folder each with its manifest.
    made = []
    for day in range(1, 5):
        b = server.config.backup_dir / f"{maintenance.BACKUP_PREFIX}202610{day:02}-031500"
        b.mkdir(parents=True)
        at = dt.datetime(2026, 10, day, 3, 15, tzinfo=dt.UTC).isoformat()
        (b / "manifest.json").write_text(json.dumps({"made": at, "files": {}}))
        made.append(b)
    (made[0] / "manifest.json").unlink()
    names = [b["name"] for b in admin_client.get("/ui/api/settings/backups").json()["backups"]]
    assert made[0].name not in names and len(names) == 3
    r = admin_client.post("/ui/api/settings/backups/copies", json={"copies": 3, "phrase": "x y"})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "phrase-wrong"
    monkeypatch.setattr(server.tasks, "run_now", lambda *a, **k: True)
    r = admin_client.post("/ui/api/settings/backups/run")
    assert r.status_code == 202, r.text


def test_re_read_all_needs_reading_on(admin_client):
    """S9.8.7: with Read receipts off, Re-read all is refused, never queued for later."""
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    r = admin_client.post("/ui/api/settings/documents/reread")
    assert r.status_code == 409 and r.json()["code"] == "reading-off"
    assert (
        r.json()["detail"]
        == "Cannot read the documents again while Read receipts is off: turn it on first."
    )


def test_a_setting_put_back_to_its_default_records_who_did(server, admin_client):
    """schema.md: a deleted setting's deletedById is the admin who put it back to its
    default (S16)."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Setting
    from moolakata.store.entities.users import User

    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    ref = admin_client.get("/ui/api/settings").json()["records"]["serverName"]
    gone = {"op": "delete", "entity": "Setng", "id": ref["id"], "version": ref["version"]}
    assert post(admin_client, [gone]).status_code == 200
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
        assert s.get(Setting, ref["id"]).deletedById == admin


# A secret of the server's own, kept as every secret is (S14.4).
SECRET = ("Setting", "test", "secret")


def _task_runs_and_a_password_the_server_set(server, secret: tuple) -> dict:
    """The mail and bitcoin tasks' last runs, each its own, as the server records them, and a
    password stored as set by System."""
    import datetime as dt

    from moolakata.store.entities.core import TaskRun
    from moolakata.store.repos import secrets as secret_repo

    at = {
        "mail": dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC),
        "bitcoin": dt.datetime(2026, 10, 14, 9, 30, tzinfo=dt.UTC),
    }
    with server.db.tx(unscoped="test") as s:
        for name, when in at.items():
            s.add(TaskRun(name=name, startedAt=when, finishedAt=when, error=f"{name} failed"))
        secret_repo.put(s, server.keys.secrets, *secret, "a password", SYSTEM)
    return at


def _when(text: str):
    import datetime as dt

    at = dt.datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=dt.UTC)


def test_email_shows_the_password_courier_holds_and_one_the_server_set_by_system(
    server, admin_client
):
    """S16.2, S19.6.2: Settings › Email shows the password as Courier holds it: its host, when
    and by whom it was set, never its value; one set by the server shows set by System
    (S10.1.10); none at all before one is sealed."""
    import datetime as dt

    from standin_courier import paired_courier

    from moolakata import ids
    from moolakata.store.entities.courier import CourierCredential

    v = admin_client.get("/ui/api/settings/email").json()
    assert (v["password"], v["sealable"], v["outbox"]) == (None, False, [])
    assert v["courier"] == "Courier is not paired"
    cid = paired_courier(server)
    at = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        s.add(
            CourierCredential(
                id=ids.new_id("CrCrd"),
                courierId=cid,
                setting="smtpPassword",
                host="smtp.home.lan",
                sealedAt=at,
                sealedById=SYSTEM,
                setAt=at,
                setById=SYSTEM,
            )
        )
    p = admin_client.get("/ui/api/settings/email").json()["password"]
    assert (p["host"], p["waiting"], p["setBy"], p["problem"]) == (
        "smtp.home.lan",
        False,
        "System",
        None,
    )
    assert p["setAt"] and set(p) == {"host", "waiting", "sealedAt", "setAt", "setBy", "problem"}


def test_bitcoin_shows_its_tasks_last_run_the_live_wallets_and_both_certificates(
    server, admin_client
):
    """S16.7, S1.6.2.4: Settings › Bitcoin shows the bitcoin task's last run and its error,
    never another task's; counts the household's wallets not deleted, no other account; and
    shows the trusted certificate beside another one offered since, and whether a Courier
    reads the wallets."""
    from test_accounts import new_account

    from moolakata import settings

    make_user(server, "jane")
    c = sign_in(server, "jane")
    new_account(c)
    new_account(c, name="Savings", type="savings")
    new_account(c, name="Cold storage", type="crypto-wallet")
    old = new_account(c, name="Old wallet", type="crypto-wallet")
    assert remove(c, "Acct", c.get(f"/ui/api/accounts/{old['id']}").json()).status_code == 200
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinNodeCert", "a" * 64, SYSTEM)
        settings.put(s, "bitcoinNodeCertOffered", "b" * 64, SYSTEM)
    at = _task_runs_and_a_password_the_server_set(server, SECRET)
    v = admin_client.get("/ui/api/settings/bitcoin").json()
    assert v["wallets"] == 1
    assert (_when(v["lastRun"]), v["lastError"]) == (at["bitcoin"], "bitcoin failed")
    assert (v["certificate"], v["certificateOffered"]) == ("a" * 64, "b" * 64)
    # Its node's password is Courier's, and no Courier is paired: no wallet is read (S19.10.3).
    assert "password" not in v and v["courier"] is False


def test_the_reading_queue_counts_every_users_live_documents_by_state_and_the_last_read(
    server, admin_client
):
    """S16.10: Settings › Documents' reading queue counts every user's documents, not only the
    admin's, each state its own, none deleted, zero for a state none is in; and the reader's
    last run is the latest moment a document was read, a deleted one's too, none before any
    was."""
    import datetime as dt

    from test_documents import png, upload

    from moolakata.store.entities.documents import Document

    def queue() -> dict:
        q = admin_client.get("/ui/api/settings/documents").json()
        return {k: q[k] for k in ("waiting", "reading", "failed", "read", "lastRun")}

    assert queue() == {"waiting": 0, "reading": 0, "failed": 0, "read": 0, "lastRun": None}
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    ids = [upload(jane, png((10 * n, 20, 30))).json()["id"] for n in range(7)]
    first = dt.datetime(2026, 10, 13, 8, 0, tzinfo=dt.UTC)
    last = dt.datetime(2026, 10, 14, 9, 30, 15, tzinfo=dt.UTC)
    # The reader's writes, by hand: each document's state, when it was read, whether deleted.
    rows = [
        ("waiting", None, False),
        ("reading", None, False),
        ("reading", None, False),
        ("failed", first, False),
        ("read", last, False),
        ("read", first, True),
        ("waiting", None, True),
    ]
    with server.db.tx(unscoped="test") as s:
        for rid, (state, at, deleted) in zip(ids, rows, strict=True):
            r = s.get(Document, rid)
            r.readStatus, r.readAt = state, at
            if deleted:
                r.mark_deleted(SYSTEM)
    got = queue()
    assert dt.datetime.fromisoformat(got.pop("lastRun")) == last
    assert got == {"waiting": 1, "reading": 2, "failed": 1, "read": 1}
    # The reader last ran when it last read any document, one deleted since included: it did
    # read it then.
    with server.db.tx(unscoped="test") as s:
        s.get(Document, ids[4]).mark_deleted(SYSTEM)
    assert dt.datetime.fromisoformat(queue()["lastRun"]) == last


def test_each_copy_is_re_encrypted_unless_chosen_otherwise_and_another_choice_is_refused(
    server, admin_client
):
    """S15.7.2: Re-encrypt now lists the copies on the host, each re-encrypted by default,
    deleted or left as chosen; a choice that is none of these is refused at the copies, with
    its code and words."""
    import datetime as dt

    from moolakata.store import maintenance

    a = maintenance.backup(server.config, server.store, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    b = maintenance.backup(server.config, server.store, dt.datetime(2026, 10, 2, tzinfo=dt.UTC))
    path = "/ui/api/settings/keys/reencrypt"
    e = _error(admin_client.post(path, json={"copies": {a.name: "keep"}}), 422)
    assert (e["field"], e["code"]) == ("copies", "choice-invalid")
    assert e["message"] == "Must be reencrypt, delete or leave for each copy."
    assert not server.restarting, "nothing scheduled"
    r = admin_client.post(path, json={"copies": {a.name: "leave"}})
    assert r.status_code == 200, r.text
    assert r.json()["copies"] == {a.name: "leave", b.name: "reencrypt"}


def test_key_storage_lists_each_copy_with_what_it_is_its_size_and_the_key_it_opens_with(
    server, admin_client, master_key
):
    """S15.7, S16.13: every copy on the host, each with its name, kind, what it is, when it
    was made, its size, the master key its keyring is under and how it opens; one with no
    keyring has no master key and opens with none known."""
    import datetime as dt
    import os

    from moolakata.store import maintenance

    made = dt.datetime(2026, 10, 1, 3, 0, tzinfo=dt.UTC)
    b = maintenance.backup(server.config, server.store, made)
    aside = server.config.data_dir / "before-restore-20261002-030000"
    aside.mkdir()
    (aside / "moolakata.db").write_bytes(b"12345")
    then = dt.datetime(2026, 10, 2, 3, 0, tzinfo=dt.UTC).timestamp()
    os.utime(aside, (then, then))
    v = admin_client.get("/ui/api/settings/keys/copies").json()
    assert v["copies"] == [
        {
            "name": b.name,
            "kind": "backup",
            "what": "a backup",
            "made": "2026-10-01T03:00:00Z",
            "bytes": sum(p.stat().st_size for p in b.rglob("*") if p.is_file()),
            "masterKey": master.fingerprint(master_key),
            "opens": "current",
        },
        {
            "name": aside.name,
            "kind": "before-restore",
            "what": "what a restore replaced",
            "made": "2026-10-02T03:00:00Z",
            "bytes": 5,
            "masterKey": None,
            "opens": "unknown",
        },
    ]


def test_copies_kept_takes_the_phrase_only_below_both_the_days_kept_now_and_the_backups_there(
    server, admin_client
):
    """S16.12, S16.13: *Copies kept* saved below what it is and below the days that have a
    backup deletes some at the next backup, so the save is refused at its value for the
    phrase; on either bound, or above either, it deletes none and saves."""
    import datetime as dt

    from moolakata.store import maintenance

    def backups(*days):
        for d in days:
            maintenance.backup(server.config, server.store, dt.datetime(2026, 10, d, tzinfo=dt.UTC))

    def copies():
        return admin_client.get("/ui/api/settings").json()["records"]["backupCopies"]

    backups(1, 2, 3)
    assert save_settings(admin_client, {"backupCopies": 3}).status_code == 200  # = the days
    backups(4, 5)
    assert save_settings(admin_client, {"backupCopies": 3}).status_code == 200  # = what it is
    assert save_settings(admin_client, {"backupCopies": 4}).status_code == 200  # above it
    r = save_settings(admin_client, {"backupCopies": 3})  # below both: 4, and 5 days
    e = _error(r, 403)
    assert {k: e[k] for k in ("field", "code", "message", "id")} == {
        "field": "backupCopies",
        "code": "phrase-needed",
        "message": "Must have the recovery phrase: fewer days than the backups kept deletes some.",
        "id": copies()["id"],
    }
    assert admin_client.get("/ui/api/settings").json()["values"]["backupCopies"] == 4


def test_a_password_saved_as_none_is_removed(server, admin_client):
    """S19.6.3, S16.2: a password setting saved as none clears the credential kept for it."""
    from moolakata.courier import manage

    box = _sealed_smtp(server, admin_client)
    assert save_settings(admin_client, {"smtpPassword": box}).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert manage.credential(s, "smtpPassword") is not None
    assert save_settings(admin_client, {"smtpPassword": None}).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert manage.credential(s, "smtpPassword") is None


def test_a_password_kept_without_a_username_stays_when_other_settings_are_saved(
    server, admin_client
):
    """S16.2: only clearing the username clears the password with it; a password kept with no
    username (a relay that takes one alone) stays when other settings are saved."""
    from standin_courier import paired_courier, sealed

    paired_courier(server)
    r = save_settings(
        admin_client, {"smtpHost": "smtp.home.lan", "smtpPassword": sealed("smtp.home.lan")}
    )
    assert r.status_code == 200, r.text
    assert save_settings(admin_client, {"serverName": "doe-home"}).status_code == 200
    assert admin_client.get("/ui/api/settings/email").json()["password"]["host"] == "smtp.home.lan"


def test_clearing_the_username_clears_its_password_and_says_so_unless_one_comes_with_it(
    server, admin_client
):
    """S16.2, S10.8: the username cleared clears its password, and the save's Activity entry
    names both; a new password saved with the username cleared is kept."""
    from sqlalchemy import select
    from standin_courier import sealed, set_up_smtp

    from moolakata.store.entities.core import Activity

    def password():
        return admin_client.get("/ui/api/settings/email").json()["password"]

    set_up_smtp(admin_client)
    r = save_settings(admin_client, {"smtpUsername": None, "smtpPassword": sealed()})
    assert r.status_code == 200, r.text
    assert password() is not None
    set_up_smtp(admin_client)
    assert save_settings(admin_client, {"smtpUsername": None}).status_code == 200
    assert password() is None
    with server.db.read(unscoped="test: the entries read") as s:
        entries = s.scalars(select(Activity).where(Activity.kind == "settings.changed"))
        last = max(entries, key=lambda a: (a.at, a.id))
        assert json.loads(last.detail) == {"fields": ["smtpPassword", "smtpUsername"]}


def test_a_password_removed_with_its_username_kept_is_refused_at_the_password(admin_client):
    """S16.2: a username signs in with its password, so removing the password while the
    username stays is refused at the password, naming its own record, whatever else the save
    changes first."""
    from test_mail import set_up_smtp

    set_up_smtp(admin_client)
    password = admin_client.get("/ui/api/settings").json()["records"]["smtpPassword"]["id"]
    r = save_settings(admin_client, {"serverName": "doe-home", "smtpPassword": None})
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        ("smtpPassword", "password-needed",
         "This field is required to sign in with the username.", password)
    ]  # fmt: skip


def test_a_choice_for_a_copy_the_server_doesnt_keep_is_refused_in_its_words(server):
    """S15.7.2, R3.11: a re-encryption's choice for a copy this server doesn't keep is refused
    at the copies, never dropped."""
    from moolakata.errors import FieldError, Problem
    from moolakata.ui import settings as settings_ui

    with pytest.raises(Problem) as e:
        settings_ui._copies_choices(server, {"elsewhere": "leave"})
    assert e.value.errors == [
        FieldError("copies", "copy-unknown", "Only the copies this server keeps.")
    ]
