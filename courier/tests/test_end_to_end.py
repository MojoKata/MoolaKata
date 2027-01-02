"""Courier against a real MoolaKata (requirements S19.4, S19.5, S19.6, S19.8): paired from the
code Settings › Courier shows, confirmed, its store made with the key the server keeps, unlocked
again after it locks, handed a credential sealed for it, alerted on when its store does not open
or it falls silent, and unpaired. MoolaKata runs in-process and calls Courier's real HTTPS
listener on the loopback, pinned to its certificate."""

import datetime as dt
import json

import pytest
from calling import seal
from moolakata_courier import VERSION
from moolakata_courier import keys as courier_keys

from moolakata import alerts, settings
from moolakata.courier import client, manage
from moolakata.ids import SYSTEM
from moolakata.store.entities.alerts import Alert
from moolakata.store.entities.courier import Courier
from moolakata.ui.prices import apply_egress


def at(server, port: int) -> None:
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "courierAddress", f"https://127.0.0.1:{port}", SYSTEM)
    apply_egress(server)


def open_alerts(server) -> set[str]:
    from sqlalchemy import select

    alerts.sweep(server)
    with server.db.read(unscoped="test") as s:
        return {a.kind for a in s.scalars(select(Alert).where(Alert.resolvedAt.is_(None)))}


@pytest.fixture
def paired(server, admin_client, courier, listening):
    """Paired from Settings' code and confirmed, as an admin leaves it, the server's public
    address set first, which the pairing carries (S19.3.5.1)."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.doe.example", SYSTEM)
    code = admin_client.post("/ui/api/settings/courier/pairings").json()["code"]
    shown = courier.pair(code)
    at(server, listening.port)
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "paired" and view["fingerprint"] == shown
    r = admin_client.post("/ui/api/settings/courier/confirm")
    assert r.status_code == 200, r.text
    return r.json()


def test_courier_pairs_confirms_unlocks_takes_a_credential_and_unpairs(
    server, admin_client, courier, listening, monkeypatch
):
    code = admin_client.post("/ui/api/settings/courier/pairings").json()
    assert code["code"].startswith("mkc1.") and code["via"] == "page"
    # The code waits until Courier is given it on its page; meanwhile nothing pairs.
    at(server, 1)
    manage.check(server)
    assert admin_client.get("/ui/api/settings/courier").json()["state"] == "pairing"
    shown = courier.pair(code["code"])
    at(server, listening.port)
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "paired" and view["fingerprint"] == shown
    assert view["confirmedAt"] is None and view["locked"] is True and view["sealingKey"] is None
    # Until an admin confirms, Courier is handed nothing (S19.5.2).
    manage.check(server)
    assert courier.store.open is False
    r = admin_client.post("/ui/api/settings/courier/confirm")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["locked"] is False and view["confirmedBy"] and courier.store.open
    # The sealing key the browser seals to is signed by the Courier key confirmed.
    sealing = courier_keys.unb64(view["sealingKey"])
    assert manage.signed_by(
        courier_keys.unb64(view["courierKey"]),
        manage.SEALING_LABEL,
        sealing,
        courier_keys.unb64(view["sealingSignature"]),
    )
    assert admin_client.post("/ui/api/settings/courier/confirm").status_code == 200

    # A restart locks it; the next check hands it the key again (S19.4.2).
    courier.lock()
    manage.check(server)
    assert courier.store.open
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["locked"] is False and view["courierVersion"] == VERSION

    # A credential typed in its section, sealed for Courier, bound to its host (S19.6).
    monkeypatch.setitem(manage.CREDENTIALS, "smtpPassword", lambda s: settings.get(s, "smtpHost"))
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.fastmail.com", SYSTEM)
    sealed_at = dt.datetime(2026, 12, 27, 21, 0, tzinfo=dt.UTC)
    iso = sealed_at.isoformat()
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "hunter22", iso)
    url = "/ui/api/settings/courier/credentials/smtpPassword"
    body = {"box": box, "host": "smtp.fastmail.com", "sealedAt": iso}
    r = admin_client.post(url, json={**body, "host": "smtp.old.example"})
    assert r.status_code == 422 and r.json()["code"] == "host-changed"
    r = admin_client.post(url, json={**body, "box": "short"})
    assert r.json()["code"] == "box-invalid"
    r = admin_client.post("/ui/api/settings/courier/credentials/nothing", json=body)
    assert r.status_code == 404
    # An unlocked Courier is handed the box in the same request.
    r = admin_client.post(url, json=body)
    assert r.status_code == 200, r.text
    assert "hunter22" not in r.text
    cred = r.json()["credentials"][0]
    assert cred["waiting"] is False and cred["setAt"] and cred["host"] == "smtp.fastmail.com"
    assert courier.store.credential("smtpPassword").value == "hunter22"
    # A box sealed for another Courier is refused, and the section says so.
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    elsewhere = X25519PrivateKey.generate().public_key().public_bytes_raw()
    other = seal(elsewhere, "smtpPassword", "smtp.fastmail.com", "x", iso)
    assert admin_client.post(url, json={**body, "box": other}).status_code == 200
    cred = admin_client.get("/ui/api/settings/courier").json()["credentials"][0]
    assert cred["problem"] == "box-unopened" and cred["waiting"] is False
    # A box for a locked Courier waits for the check that unlocks it.
    courier.lock()
    with server.db.tx(unscoped="test") as s:
        manage.paired(s).locked = True  # as its last status said
    later = (sealed_at + dt.timedelta(minutes=1)).isoformat()
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "hunter23", later)
    r = admin_client.post(url, json={**body, "box": box, "sealedAt": later})
    assert r.status_code == 200 and r.json()["credentials"][0]["waiting"] is True
    manage.check(server)
    cred = admin_client.get("/ui/api/settings/courier").json()["credentials"][0]
    assert cred["waiting"] is False and cred["problem"] is None
    assert courier.store.credential("smtpPassword").value == "hunter23"

    # Unpair: Courier is told, and the server forgets its keys and credentials (S19.5.5).
    r = admin_client.post("/ui/api/settings/courier/unpair")
    assert r.status_code == 200 and r.json()["state"] == "none"
    assert courier.state() == "unpaired" and not courier.store.path.exists()
    assert admin_client.post("/ui/api/settings/courier/unpair").status_code == 404
    assert admin_client.post("/ui/api/settings/courier/confirm").status_code == 404
    with server.db.read(unscoped="test") as s:
        from moolakata.store.repos import secrets as secret_repo

        row = s.get(Courier, view_id(s))
        assert row.state == "ended"
        assert secret_repo.info(s, "Courier", row.id, manage.STORE_KEY) is None


def test_a_courier_installed_beside_the_server_pairs_at_the_first_start_through_their_folder(
    server, admin_client, courier, listening, tmp_path
):
    """S19.5.2: with the folder the two share, the server, once unlocked with no Courier ever
    paired, leaves a code there that Courier takes; the pairing is confirmed and Courier
    unlocked with no one comparing fingerprints, and the code is gone. An admin's Unpair ends
    that; Pair then leaves a new code there, never shown."""
    import dataclasses

    shared = tmp_path / "shared"
    shared.mkdir()
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    at(server, listening.port)
    manage.check(server)
    assert (shared / "code").read_text().startswith("mkc1.")
    view = admin_client.get("/ui/api/settings/courier").json()
    assert (view["state"], view["via"]) == ("pairing", "folder")
    manage.check(server)  # a code out already: no other is left
    assert courier.look(shared) is True
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "paired" and view["via"] == "folder"
    assert view["confirmedAt"] and view["locked"] is False and courier.store.open
    assert view["fingerprint"] == courier_keys.short(courier.pairing.fingerprint)
    assert view["serverFingerprint"] == courier_keys.short(courier.pairing.server_fp)
    assert not (shared / "code").exists(), "the code is used once, and gone"
    # A restart of Courier finds the pairing as it was: the server unlocks it again.
    courier.lock()
    manage.check(server)
    assert courier.store.open and not (shared / "code").exists()
    # Unpaired by an admin: nothing is left again on its own.
    assert admin_client.post("/ui/api/settings/courier/unpair").status_code == 200
    manage.check(server)
    assert not (shared / "code").exists()
    assert admin_client.get("/ui/api/settings/courier").json()["state"] == "none"
    # Pair leaves a new code there, never shown, and the pairing is confirmed here.
    made = admin_client.post("/ui/api/settings/courier/pairings").json()
    assert made["code"] is None and made["via"] == "folder"
    assert courier.look(shared) is True
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "paired" and view["confirmedAt"] and view["locked"] is False


def test_a_folder_pairing_courier_did_not_take_the_store_key_of_is_confirmed_at_a_later_check(
    server, admin_client, courier, listening, tmp_path, monkeypatch, caplog
):
    """S19.5.2: a pairing through the folder is confirmed here once its store key reaches
    Courier. One that could not reach it stays paired and unconfirmed, tried as it paired and
    again in the same check, and logged; the next check that reaches Courier confirms it."""
    import dataclasses
    import logging

    shared = tmp_path / "shared"
    shared.mkdir()
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    at(server, listening.port)
    manage.check(server)
    assert courier.look(shared) is True
    unlock, tried = manage._unlock, []

    def not_yet(srv, row, by):
        tried.append(by)
        raise client.CourierError("unreachable", "Courier did not answer.")

    monkeypatch.setattr(manage, "_unlock", not_yet)
    with caplog.at_level(logging.INFO, logger="moolakata.courier"):
        manage.check(server)
    assert tried == [SYSTEM, SYSTEM]
    # Each try's log line names the code of why (S17.3.11), the state shown below.
    assert [r.args for r in caplog.records if r.args == ("unreachable",)] == [("unreachable",)] * 2
    view = admin_client.get("/ui/api/settings/courier").json()
    assert (view["state"], view["via"], view["confirmedAt"]) == ("paired", "folder", None)
    assert not courier.store.open
    monkeypatch.setattr(manage, "_unlock", unlock)
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["confirmedAt"] and view["locked"] is False and courier.store.open


def test_a_folder_the_server_cannot_write_is_passed_over_for_the_page(
    server, admin_client, tmp_path, caplog
):
    import dataclasses
    import os

    shared = tmp_path / "shared"
    shared.mkdir(mode=0o500)
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    if os.access(shared, os.W_OK):
        pytest.skip("this account writes anywhere (root)")
    made = admin_client.post("/ui/api/settings/courier/pairings").json()
    assert made["code"].startswith("mkc1.") and made["via"] == "page"
    # Logged with the folder it passed over, the state being the page's pairing (S19.5.2).
    assert [r.args for r in caplog.records if r.levelname == "WARNING"] == [(shared,)]
    # No folder at all: the page as well, and nothing is left at the start.
    server.config = dataclasses.replace(server.config, pairing_dir=tmp_path / "none")
    assert manage.pair_at_install(server) is False


def test_a_code_left_in_the_folder_that_expired_is_taken_away_and_another_left(
    server, admin_client, tmp_path
):
    import dataclasses

    from moolakata import clock

    shared = tmp_path / "shared"
    shared.mkdir()
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    assert manage.pair_at_install(server) is True
    first = (shared / "code").read_text()
    with server.db.tx(unscoped="test") as s:
        manage.code_out(s).codeExpiresAt = clock.now() - dt.timedelta(minutes=1)
    manage.check(server)  # no Courier answers at the default address
    second = (shared / "code").read_text()
    assert second != first and second.startswith("mkc1.")
    # A code an admin made, and let expire, ends that: none is left on its own after it.
    with server.db.tx(unscoped="test") as s:
        manage.code_out(s).codeExpiresAt = clock.now() - dt.timedelta(minutes=1)
    admin_client.post("/ui/api/settings/courier/pairings")
    with server.db.tx(unscoped="test") as s:
        manage.code_out(s).codeExpiresAt = clock.now() - dt.timedelta(minutes=1)
    assert manage.pair_at_install(server) is False
    manage.check(server)
    assert not (shared / "code").exists()


def test_a_new_public_address_pairs_courier_again_beside_the_server_and_asks_for_a_code_apart(
    server, admin_client, courier, listening, tmp_path
):
    """S19.3.5.1, S19.7.3.2: the pairing carries the server's address, signed, and Courier pins
    its emails' links to it; a new public address pairs the Courier beside the server again by
    itself, through the folder they share, carrying the new one."""
    import dataclasses

    shared = tmp_path / "shared"
    shared.mkdir()
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.home.lan", SYSTEM)
    at(server, listening.port)
    assert manage.pair_at_install(server) is True
    assert courier.look(shared) is True
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert (view["state"], view["via"], view["pinnedAddress"], view["addressMoved"]) == (
        "paired", "folder", "https://money.home.lan", False
    )  # fmt: skip
    assert courier.pairing.address == "https://money.home.lan" and courier.store.open
    first = view["fingerprint"]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.doe.example", SYSTEM)
    assert admin_client.get("/ui/api/settings/courier").json()["addressMoved"] is True
    manage.check(server)  # a code left for it, as Pair leaves one
    assert (shared / "code").read_text().startswith("mkc1.")
    assert manage.repair_moved(server) is False, "one code out at a time"
    assert courier.look(shared) is True
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert (view["state"], view["pinnedAddress"], view["addressMoved"]) == (
        "paired", "https://money.doe.example", False
    )  # fmt: skip
    assert view["fingerprint"] != first and view["confirmedAt"] and not view["codeExpiresAt"]
    assert courier.pairing.address == "https://money.doe.example" and courier.store.open
    assert manage.repair_moved(server) is False, "the same address: nothing to do"


def test_a_new_public_address_leaves_a_courier_on_its_own_needing_a_code(
    server, admin_client, courier, listening, paired
):
    """S19.7.3.2: a Courier paired on its page cannot be given a code by the server: Settings ›
    Courier says it needs one, and no code is made for it."""
    assert paired["pinnedAddress"] == "https://money.doe.example"
    assert paired["addressMoved"] is False and courier.pairing.address == paired["pinnedAddress"]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.new.example", SYSTEM)
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert (view["state"], view["via"], view["addressMoved"]) == ("paired", "page", True)
    assert view["codeExpiresAt"] is None and manage.repair_moved(server) is False


def view_id(s) -> str:
    from sqlalchemy import select

    return s.scalars(select(Courier.id).where(Courier.state == "ended")).first()


def test_a_store_that_does_not_open_and_a_silent_courier_are_alerted(
    server, admin_client, courier, listening, paired
):
    """S19.8: locked, its store not opening with its key; and not heard from for 15 minutes."""
    assert not {"courier-locked", "courier-silent"} & open_alerts(server)
    courier.store.delete()
    manage.check(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["wrongKey"] is True and view["lockedAlert"] is True
    assert "courier-locked" in open_alerts(server)
    # Out of reach: the last error says so, and after 15 minutes it is silent.
    listening.stop()
    manage.check(server)
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        assert row.lastFailure == "unreachable"
        row.lastHeardAt = row.lastHeardAt - dt.timedelta(minutes=16)
    assert "courier-silent" in open_alerts(server)
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["silentForSeconds"] >= 15 * 60
    # Unpaired with Courier out of reach: the server forgets it all the same.
    r = admin_client.post("/ui/api/settings/courier/unpair")
    assert r.status_code == 200 and r.json()["state"] == "none"
    assert not {"courier-locked", "courier-silent"} & open_alerts(server)


def test_a_pairing_answered_with_another_certificate_is_refused(
    server, admin_client, courier, listening, monkeypatch
):
    """S19.5.2: the server checks the certificate Courier names against the one it was
    served."""
    code = admin_client.post("/ui/api/settings/courier/pairings").json()["code"]
    courier.pair(code)
    at(server, listening.port)
    courier.pairing.certificate = "0" * 64
    with pytest.raises(client.CourierError) as e:
        manage.poll_pairing(server)
    assert e.value.code == "certificate-mismatch"
    assert admin_client.get("/ui/api/settings/courier").json()["state"] == "pairing"


def test_courier_answers_refused_unsigned_or_unreachable_are_errors(
    server, admin_client, courier, listening, paired
):
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        where = manage.peer(s, row)
    out, _ = client.call(server, where, "status", {})
    assert out["locked"] is False and json.dumps(out)
    with pytest.raises(client.CourierError) as e:
        client.call(server, where, "nothing", {})
    assert (e.value.code, e.value.status, e.value.values) == (
        "call-unknown",
        404,
        {"call": "nothing"},
    )
    # Another key than the one paired: the answer's signature is not Courier's.
    stranger = client.Peer(where.address, bytes(32), where.certificate)
    with pytest.raises(client.CourierError) as e:
        client.call(server, stranger, "status", {})
    assert e.value.code in ("answer-unsigned", "refused", "bad-signature")
    pinned_elsewhere = client.Peer(where.address, where.public, "1" * 64)
    with pytest.raises(client.CourierError) as e:
        client.call(server, pinned_elsewhere, "status", {})
    assert e.value.code == "certificate-mismatch"
    listening.stop()
    with pytest.raises(client.CourierError) as e:
        client.call(server, where, "status", {})
    assert e.value.code == "unreachable"
    r = admin_client.post("/ui/api/settings/courier/confirm")
    assert r.status_code == 200  # confirmed already: nothing to hand over


def test_the_outbox_goes_through_courier_its_password_sealed_in_the_save_and_capped(
    server, admin_client, courier, listening, paired, monkeypatch
):
    """S19.7.3, S16.2, S19.8.3: Settings › Email saved with its password sealed for Courier;
    the outbox handed to Courier, which sends with the password bound to the host and answers
    sent; an email handed again is not sent twice; past the daily cap the server marks it
    reached and admins are alerted; a host changed in Settings has Courier forget the password
    at its next check."""
    from edits import save_settings
    from moolakata_courier.jobs import mail as courier_mail

    from moolakata.mail import Email
    from moolakata.store.entities.core import QueuedEmail

    sent, subjects = [], []

    def smtp(guard, m, password):
        sent.append((m.host, m.to, password))
        subjects.append(str(m.message["Subject"]))
        return {"status": "sent", "reply": "250 2.0.0 queued"}

    monkeypatch.setattr(courier_mail, "send", smtp)
    sealing = courier_keys.unb64(paired["sealingKey"])
    iso = dt.datetime.now(dt.UTC).isoformat()
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "hunter22", iso)
    r = save_settings(
        admin_client,
        {
            "smtpHost": "smtp.fastmail.com",
            "smtpUsername": "money@doe.example",
            "smtpPassword": {"box": box, "host": "smtp.fastmail.com", "sealedAt": iso},
        },
    )
    assert r.status_code == 200, r.text
    manage.check(server)
    assert courier.store.credential("smtpPassword").host == "smtp.fastmail.com"
    with server.db.tx(unscoped="test") as s:
        values = {"name": "Jane", "username": "jane", "hours": 1,
                  "link": "https://money.doe.example/ui/reset#t"}  # fmt: skip
        server.services.mailer.send(s, Email("jane@doe.example", "reset-password", values))
    (waiting,) = server.services.mailer.waiting()
    assert server.services.mailer.send_waiting(server) == 1
    assert sent == [("smtp.fastmail.com", "jane@doe.example", "hunter22")]
    # Written by Courier from its template; the server's address held for links (S19.3.5.1).
    assert subjects == ["MoolaKata · Reset your password"]
    assert courier_mail.held(courier) == ("https://money.doe.example", 200)
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["state"], e["reply"]) == ("sent", "250 2.0.0 queued")
    # Handed again, as after a lost answer: answered sent, not sent twice.
    with server.db.tx(unscoped="test") as s:
        row = s.get(QueuedEmail, e["id"])
        row.state, row.sentAt = "waiting", None
        row.templateValues = json.dumps(waiting.values)
    assert server.services.mailer.send_waiting(server) == 1 and len(sent) == 1
    # Settings › Courier lists the SMTP host, with the mail job's last call as its status says.
    manage.check(server)
    hosts = admin_client.get("/ui/api/settings/courier").json()["hosts"]
    assert [(h["host"], h["section"], h["outcome"]) for h in hosts] == [
        ("smtp.fastmail.com:587", "email", "ok")
    ]
    # The daily cap: Courier's status says it is reached, and the alert opens; then lifted.
    monkeypatch.setattr(courier_mail, "CAP", 1)
    manage.check(server)
    assert "courier-cap" in open_alerts(server)
    monkeypatch.setattr(courier_mail, "CAP", 200)
    manage.check(server)
    assert "courier-cap" not in open_alerts(server)
    # A new host: Courier forgets the password bound to the old one at the next check.
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.new.example", SYSTEM)
    manage.check(server)
    assert courier.store.credential("smtpPassword") is None


def test_a_kept_email_is_written_by_courier_and_opened_as_it_wrote_it(
    server, admin_client, courier, paired
):
    """S19.7.3.4: with no SMTP host an email is kept in the outbox; the mail task hands it to
    the paired Courier with no host, which writes it whole and sends nothing, and Open shows it
    as Courier wrote it."""
    from moolakata.mail import Email

    with server.db.tx(unscoped="test") as s:
        values = {"name": "Jane", "username": "jane", "hours": 1,
                  "link": "https://money.doe.example/ui/reset#t"}  # fmt: skip
        server.services.mailer.send(s, Email("jane@doe.example", "reset-password", values))
    assert server.services.mailer.write_kept(server) == 1
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["state"], e["kind"], e["written"]) == ("kept", "Password reset", True)
    text = admin_client.get(f"/ui/api/settings/email/outbox/{e['id']}").json()["text"]
    assert text.startswith("To: jane@doe.example\nSubject: MoolaKata · Reset your password\n\n")
    assert "https://money.doe.example/ui/reset#t" in text
    assert not (courier.data / "mail-sent.log").exists(), "nothing sent"
