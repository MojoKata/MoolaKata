"""Two-step sign-in (requirements S10.1.6)."""

import base64
import datetime as dt
import re
import urllib.parse

import pytest
from conftest import ADMIN_PW, make_user, new_client, sign_in, stale
from sqlalchemy import select
from told import kinds, mails

from moolakata import clock
from moolakata.auth import twostep
from moolakata.auth.tokens import digest
from moolakata.store.entities.core import Activity, Secret
from moolakata.store.entities.users import OneTimeToken, RecoveryCode, Session, User
from moolakata.store.repos import secrets as secret_repo

PW = "a long user passphrase"
T0 = dt.datetime(2026, 10, 13, 12, 0, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def later(seconds: int) -> None:
    clock.fix(clock.now() + dt.timedelta(seconds=seconds))


def code(seed: str, offset: int = 0) -> str:
    return twostep.code_at(seed, twostep._step() + offset)


def turn_on(c) -> tuple[str, list[str]]:
    r = c.post("/ui/api/profile/two-step")
    assert r.status_code == 200, r.text
    setup = r.json()
    assert (
        setup["uri"].startswith("otpauth://totp/") and f"secret={setup['secret']}" in setup["uri"]
    )
    assert setup["qrImage"].startswith("data:image/svg+xml")
    r = c.post("/ui/api/profile/two-step/confirm", json={"code": code(setup["secret"])})
    assert r.status_code == 200, r.text
    return setup["secret"], r.json()["codes"]


def test_rfc_6238_test_vector():
    # RFC 6238 appendix B, SHA-1, at T = 59 s: 94287082, of which an app shows six digits.
    seed = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # base32 of "12345678901234567890"
    assert twostep.code_at(seed, 59 // 30) == "287082"


def test_turning_it_on_needs_a_code_from_the_seed(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    r = c.post("/ui/api/profile/two-step")
    seed = r.json()["secret"]
    assert c.get("/ui/api/profile").json()["twoStep"]["on"] is False
    r = c.post("/ui/api/profile/two-step/confirm", json={"code": "000000"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "code"
    r = c.post("/ui/api/profile/two-step/confirm", json={"code": code(seed)})
    codes = r.json()["codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    me = c.get("/ui/api/profile").json()["twoStep"]
    assert me["on"] is True and me["recoveryCodesLeft"] == 10
    # The seed is sealed as a secret, and the one being set up is gone.
    with server.db.read(unscoped="test") as s:
        fields = {x.field for x in s.scalars(select(Secret).where(Secret.recordType == "User"))}
        assert fields == {"totp"}
    assert "user.two-step-on" in kinds(server)
    assert mails(server)[-1]["Subject"] == "MoolaKata · Two-step sign-in was turned on"


def test_sign_in_asks_for_the_code_and_takes_each_step_once(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    seed, _ = turn_on(c)
    later(30)
    with new_client(server) as b:
        r = b.post("/ui/api/session", json={"login": "jane", "password": PW})
        assert r.status_code == 202 and "mk_session" not in b.cookies
        token = r.json()["twoStepToken"]
        assert b.get("/ui/api/session").status_code == 401
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": "123456"})
        assert r.status_code == 401 and r.json()["errors"][0]["field"] == "code"
        good = code(seed)
        r = b.post(
            "/ui/api/session/two-step", json={"token": token, "code": good[:3] + " " + good[3:]}
        )
        assert r.status_code == 200 and r.json()["user"]["username"] == "jane"
        assert b.get("/ui/api/session").status_code == 200
        # The token was used up with the sign-in.
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": good})
        assert r.status_code == 401 and r.json()["code"] == "two-step-expired"
    with new_client(server) as b2:
        token = b2.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        r = b2.post("/ui/api/session/two-step", json={"token": token, "code": good})
        assert r.status_code == 401, "the same code twice in one step"
        r = b2.post("/ui/api/session/two-step", json={"token": token, "code": code(seed, 1)})
        assert r.status_code == 200, "the next step, for a clock running a little fast"


def test_the_sign_in_token_lasts_five_minutes(server, frozen):
    make_user(server, "jane")
    seed, _ = turn_on(sign_in(server, "jane"))
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        later(5 * 60 + 1)
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
        assert r.status_code == 401 and r.json()["code"] == "two-step-expired"


def test_a_recovery_code_works_once(server, frozen):
    make_user(server, "jane")
    _, codes = turn_on(sign_in(server, "jane"))
    for expected in (200, 401):
        with new_client(server) as b:
            token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
                "twoStepToken"
            ]
            r = b.post("/ui/api/session/two-step", json={"token": token, "code": codes[0].upper()})
            assert r.status_code == expected
    with server.db.read(unscoped="test") as s:
        assert len(s.scalars(select(RecoveryCode)).all()) == 9
    assert "signin.recovery-code" in kinds(server)
    # A sign-in by a recovery code is logged for the admins too; a plain one for the user only.
    with server.db.read(unscoped="test") as s:
        logged = s.scalars(
            select(Activity).where(Activity.kind.in_(("signin", "signin.recovery-code")))
        ).all()
        assert {(a.kind, a.forAdmins) for a in logged} == {
            ("signin", False),
            ("signin.recovery-code", True),
        }
    # The sign-in with a recovery code is emailed, with how many are left.
    [m] = [m for m in mails(server) if "recovery code" in m["Subject"]]
    assert "9 are left" in m.get_body(("plain",)).get_content()


def test_five_wrong_codes_end_the_sign_in_and_ten_lock_the_address(server, frozen, monkeypatch):
    # S10.1.6.3: five wrong codes end a sign-in, so the password is needed again; wrong codes
    # count toward the address's lockout as wrong passwords do (S13.7.5.1).
    from moolakata.ui import session

    monkeypatch.setattr(session.time, "sleep", lambda s: None)
    make_user(server, "jane")
    seed, _ = turn_on(sign_in(server, "jane"))
    later(30)
    two_step = "/ui/api/session/two-step"
    with new_client(server) as b:

        def started() -> str:
            r = b.post("/ui/api/session", json={"login": "jane", "password": PW})
            return r.json()["twoStepToken"]

        first = started()
        codes = [
            b.post(two_step, json={"token": first, "code": "000000"}).json()["code"]
            for _ in range(5)
        ]
        assert codes == ["sign-in-code-wrong"] * 4 + ["two-step-expired"]
        r = b.post(two_step, json={"token": first, "code": code(seed)})
        assert r.status_code == 401 and r.json()["code"] == "two-step-expired"
        second = started()
        for _ in range(5):
            b.post(two_step, json={"token": second, "code": "000000"})
        r = b.post("/ui/api/session", json={"login": "jane", "password": PW})
        assert r.status_code == 429
    assert "signin.locked" in kinds(server)


def test_new_recovery_codes_replace_the_old(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    _, old = turn_on(c)
    new = c.post("/ui/api/profile/two-step/recovery-codes").json()["codes"]
    assert not set(old) & set(new)
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": old[0]})
        assert r.status_code == 401


def test_changing_two_step_needs_the_password_within_ten_minutes(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    turn_on(c)
    later(11 * 60)
    for method, path in (
        ("post", "/ui/api/profile/two-step/off"),
        ("post", "/ui/api/profile/two-step/recovery-codes"),
    ):
        r = getattr(c, method)(path)
        assert r.status_code == 403 and r.json()["code"] == "reauth-required", path
    assert c.post("/ui/api/session/reauth", json={"password": PW}).status_code == 204
    assert c.post("/ui/api/profile/two-step/off").status_code == 200
    assert c.get("/ui/api/profile").json()["twoStep"] == {
        "on": False,
        "since": None,
        "recoveryCodesLeft": 0,
    }
    assert mails(server)[-1]["Subject"] == "MoolaKata · Two-step sign-in was turned off"
    with new_client(server) as b:
        assert b.post("/ui/api/session", json={"login": "jane", "password": PW}).status_code == 200


def test_an_admins_reset_turns_it_off_and_ends_the_users_sessions(server, admin_client, frozen):
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    turn_on(c)
    rows = {u["username"]: u for u in admin_client.get("/ui/api/users").json()["items"]}
    assert rows["jane"]["twoStep"] is True
    r = admin_client.post(f"/ui/api/users/{jane.id}/two-step/reset")
    assert r.status_code == 200 and r.json()["twoStep"] is False
    assert c.get("/ui/api/session").status_code == 401
    with server.db.read(unscoped="test") as s:
        assert s.scalars(select(Session).where(Session.userId == jane.id)).first() is None
        assert s.scalars(select(Secret).where(Secret.recordId == jane.id)).first() is None
    assert "user.two-step-reset" in kinds(server)
    assert "an admin, turned it off for you" in mails(server)[-1].get_body(("plain",)).get_content()
    # Not an admin: refused.
    c2 = sign_in(server, "jane")
    assert c2.post(f"/ui/api/users/{jane.id}/two-step/reset").status_code == 403


def test_an_admins_reset_needs_the_password_again(server, admin_client):
    """S13.7.2: resetting another user's two-step is a change of two-step."""
    jane = make_user(server, "jane")
    stale(server)
    r = admin_client.post(f"/ui/api/users/{jane.id}/two-step/reset")
    assert r.status_code == 403 and r.json()["code"] == "reauth-required"
    r = admin_client.post("/ui/api/session/reauth", json={"password": ADMIN_PW})
    assert r.status_code == 204
    # Past the password, the reset is judged: Jane's two-step was never on.
    r = admin_client.post(f"/ui/api/users/{jane.id}/two-step/reset")
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "two-step-already-off"


def test_a_two_step_sign_in_from_a_new_address_is_emailed(server, frozen):
    # The second step notes the address as a password-only sign-in does (S10.1.9).
    from moolakata.store.entities.users import User

    make_user(server, "jane")
    seed, _ = turn_on(sign_in(server, "jane"))
    with server.db.tx(unscoped="test") as s:
        u = s.query(User).filter_by(username="jane").one()
        u.recentAddresses = '{"192.0.2.1": "2026-10-01T00:00:00+00:00"}'
    later(30)
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
        assert r.status_code == 200, r.text
    assert "signin.new-address" in kinds(server)
    assert any("new address" in m["Subject"] for m in mails(server))


def test_a_new_address_leaves_a_sign_in_waiting_for_its_code(server, frozen):
    """Only the links mailed to the old address end with it: a sign-in elsewhere waiting for its
    two-step code goes on."""
    from devmode import set_public_url
    from told import last_link

    set_public_url(server)
    make_user(server, "jane")
    c = sign_in(server, "jane")
    seed, _ = turn_on(c)
    later(30)
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        assert c.post("/ui/api/profile/email", json={"email": "jane@new.lan"}).status_code == 204
        _, confirm = last_link(server)
        assert c.post("/ui/api/email-change/confirm", json={"token": confirm}).status_code == 204
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
        assert r.status_code == 200, r.text


# ---------- the parts' own rules, called directly ----------


def test_a_seed_without_its_padding_gives_the_same_codes():
    # Setup URIs carry base32 seeds without their "=" padding; a seed of any length decodes.
    padded = base64.b32encode(b"1234567890123456").decode()
    assert padded.endswith("======")
    unpadded = padded.rstrip("=")
    assert [twostep.code_at(unpadded, step) for step in (1, 2)] == [
        twostep.code_at(padded, step) for step in (1, 2)
    ]


def test_a_code_is_good_one_step_either_side_and_no_further(frozen):
    # S10.1.6: a step either side is accepted for clocks that drift, and no wider.
    seed = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    now = twostep._step()
    codes = {offset: twostep.code_at(seed, now + offset) for offset in range(-2, 3)}
    assert len(set(codes.values())) == 5, "each step's code its own"
    got = {offset: twostep.matching_step(seed, c, None) for offset, c in codes.items()}
    assert got == {-2: None, -1: now - 1, 0: now, 1: now + 1, 2: None}
    # Later than the last step accepted only.
    assert twostep.matching_step(seed, codes[0], now) is None
    assert twostep.matching_step(seed, codes[1], now) == now + 1


def test_a_new_seed_is_160_random_bits_in_32_base32_letters():
    # RFC 4226 asks for 160 bits: 20 bytes, which base32 writes as 32 letters with no padding.
    seed = twostep.new_seed()
    assert len(seed) == 32 and len(base64.b32decode(seed)) == 20


def test_the_setup_link_names_the_issuer_and_account_and_the_codes_shape():
    # The otpauth URI an authenticator app reads: label "issuer:account", the issuer again,
    # six digits, 30-second steps.
    assert twostep.uri("ABCD", "jane@home.lan", "MoolaKata") == (
        "otpauth://totp/MoolaKata%3Ajane%40home.lan?secret=ABCD&issuer=MoolaKata&digits=6&period=30"
    )


def test_the_qr_code_is_dark_on_white_whatever_the_theme():
    # Black modules on a white square under the whole code, so it reads on a dark theme too.
    # Its error level, scale and quiet zone are rendering choices no requirement names: not
    # pinned.
    text = twostep.uri("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "jane", "MoolaKata")
    head, svg = twostep.qr_image(text).split(",", 1)
    assert head.startswith("data:image/svg+xml")
    svg = urllib.parse.unquote(svg)
    assert re.search(r"fill='#fff' d='M0 0h(\d+)v\1h-\1z'", svg), "a white square under it all"
    assert "stroke='#000'" in svg, "black modules"


def test_recovery_codes_show_four_groups_of_four_and_keep_hashes_of_their_letters(server, frozen):
    # S10.1.6.2: a code is typed in any case, with or without its dashes or spaces; what is kept
    # is the hash of its letters in lower case, so codes already given keep working.
    jane = make_user(server, "jane")
    _, codes = turn_on(sign_in(server, "jane"))
    letters = "[" + twostep.CODE_ALPHABET + "]{4}"
    assert all(re.fullmatch(f"{letters}(-{letters}){{3}}", c) for c in codes), codes
    with server.db.read(unscoped="test") as s:
        kept = set(s.scalars(select(RecoveryCode.codeHash).where(RecoveryCode.userId == jane.id)))
    assert kept == {digest(c.replace("-", "")) for c in codes}
    assert twostep._normal(" Ab2C-d3eF 9 ") == "ab2cd3ef9"


def test_a_seed_being_set_up_is_kept_as_set_by_its_user(server, frozen):
    jane = make_user(server, "jane")
    assert sign_in(server, "jane").post("/ui/api/profile/two-step").status_code == 200
    with server.db.read(unscoped="test") as s:
        [pending] = s.scalars(select(Secret).where(Secret.recordId == jane.id)).all()
    assert (pending.field, pending.setById) == (twostep.PENDING_SEED, jane.id)


def _entry(server, kind: str) -> tuple:
    with server.db.read(unscoped="test") as s:
        [a] = s.scalars(select(Activity).where(Activity.kind == kind)).all()
        return (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins)


def test_a_wrong_code_while_turning_it_on_is_refused_at_the_code_with_the_words_shown(
    server, frozen
):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    seed = c.post("/ui/api/profile/two-step").json()["secret"]
    good = {code(seed, offset) for offset in (-1, 0, 1)}
    wrong = next(w for w in ("000000", "111111", "222222", "333333") if w not in good)
    r = c.post("/ui/api/profile/two-step/confirm", json={"code": wrong})
    words = "That code is not right: check the app shows this server's name, and the phone's clock."
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (422, "code-wrong", words)
    [error] = r.json()["errors"]
    assert (error["field"], error["code"], error["message"]) == ("code", "code-wrong", words)


def test_turning_it_on_keeps_the_seed_as_set_by_its_user_and_tells_the_admins_and_the_user(
    server, frozen
):
    jane = make_user(server, "jane")
    turn_on(sign_in(server, "jane"))
    with server.db.read(unscoped="test") as s:
        [seed] = s.scalars(select(Secret).where(Secret.recordId == jane.id)).all()
    assert (seed.field, seed.setById) == (twostep.SEED, jane.id)
    # The admins see it in the activity log, about the user, as the user's own doing.
    assert _entry(server, "user.two-step-on") == (jane.id, "user", jane.id, jane.id, True)
    body = mails(server)[-1].get_body(("plain",)).get_content()
    assert "was just turned on. Each sign-in now asks for a code from your app.\n\n" in body


def test_the_code_that_turned_it_on_is_not_taken_again_to_sign_in(server, frozen):
    # S10.1.6: each step's code is taken once; the one that turned it on is spent.
    make_user(server, "jane")
    seed, _ = turn_on(sign_in(server, "jane"))
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
        assert r.status_code == 401
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed, 1)})
        assert r.status_code == 200


def test_new_recovery_codes_are_logged_about_their_user_as_their_own_doing(server, frozen):
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    turn_on(c)
    assert c.post("/ui/api/profile/two-step/recovery-codes").status_code == 200
    assert _entry(server, "user.recovery-codes")[:4] == (jane.id, "user", jane.id, jane.id)


def test_turning_it_off_while_it_is_off_is_refused_with_the_words_shown(server):
    make_user(server, "jane")
    r = sign_in(server, "jane").post("/ui/api/profile/two-step/off")
    words = "Cannot turn off two-step sign-in: it is already off."
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        409,
        "two-step-already-off",
        words,
    )
    [error] = r.json()["errors"]
    assert (error["field"], error["code"], error["message"]) == (
        None,
        "two-step-already-off",
        words,
    )


def test_turning_it_off_keeps_nothing_of_it_and_tells_the_admins_and_the_user(server, frozen):
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    turn_on(c)
    # Setting up starts only while it is off, so no seed waits beside a confirmed one; one is
    # put here all the same, as turning it off leaves no seed of either kind.
    with server.db.tx(unscoped="test") as s:
        secret_repo.put(
            s, server.keys.secrets, "User", jane.id, twostep.PENDING_SEED, "A" * 32, jane.id
        )
    assert c.post("/ui/api/profile/two-step/off").status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.scalars(select(Secret).where(Secret.recordId == jane.id)).all() == []
        assert s.scalars(select(RecoveryCode).where(RecoveryCode.userId == jane.id)).all() == []
        user = s.get(User, jane.id)
        # No step of the old seed is remembered: a seed set up later starts afresh.
        assert (user.twoStepAt, user.totpLastStep) == (None, None)
    # The admins see it in the activity log, about the user, as the user's own doing.
    assert _entry(server, "user.two-step-off") == (jane.id, "user", jane.id, jane.id, True)
    mail = mails(server)[-1]
    assert (mail["To"], mail["Subject"]) == (
        "jane@home.lan",
        "MoolaKata · Two-step sign-in was turned off",
    )
    assert (
        mail.get_body(("plain",))
        .get_content()
        .endswith(
            "was just turned off. Signing in now needs only your password.\n\n"
            "If you did not do this, tell an admin.\n"
        )
    )


@pytest.mark.parametrize("by_admin", [False, True], ids=["by the user", "by an admin"])
def test_a_user_with_no_email_address_turns_it_on_and_off_and_is_emailed_nothing(
    server, admin_client, frozen, by_admin
):
    """S10.1.9: each change is emailed to the user's address; with none, it is made all the
    same, and logged, with no email."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.get(User, jane.id).email = None
    c = sign_in(server, "jane")
    turn_on(c)
    if by_admin:
        r = admin_client.post(f"/ui/api/users/{jane.id}/two-step/reset")
    else:
        r = c.post("/ui/api/profile/two-step/off")
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        assert s.get(User, jane.id).twoStepAt is None
    assert {"user.two-step-on", "user.two-step-reset" if by_admin else "user.two-step-off"} <= set(
        kinds(server)
    )
    assert mails(server) == []


def test_an_admins_reset_is_logged_as_the_admins_doing_and_tells_the_user_how_to_turn_it_on(
    server, admin_client, frozen
):
    jane = make_user(server, "jane")
    turn_on(sign_in(server, "jane"))
    assert admin_client.post(f"/ui/api/users/{jane.id}/two-step/reset").status_code == 200
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User).where(User.username == "admin")).one().id
    assert _entry(server, "user.two-step-reset") == (admin, "user", jane.id, jane.id, True)
    mail = mails(server)[-1]
    assert mail["To"] == "jane@home.lan"
    assert (
        mail.get_body(("plain",))
        .get_content()
        .endswith(
            "was just turned off. Ada Admin, an admin, turned it off for you. Sign in with your "
            "password, and turn it on again in Profile.\n\nIf you did not do this, tell an admin.\n"
        )
    )


def test_a_new_sign_in_takes_the_place_of_its_users_waiting_one_and_no_other(server, frozen):
    # One sign-in waits for its code at a time for each user: another user's waiting sign-in,
    # and the user's links of other kinds, are left as they are.
    jane, bob = make_user(server, "jane"), make_user(server, "bob")
    with server.db.tx(unscoped="test") as s:
        s.add(
            OneTimeToken(
                tokenHash=digest("jane's reset"),
                purpose="reset",
                userId=jane.id,
                createdAt=T0,
                expiresAt=T0 + dt.timedelta(hours=1),
            )
        )
        twostep.start_sign_in(s, s.get(User, jane.id))
        bobs = twostep.start_sign_in(s, s.get(User, bob.id))
        again = twostep.start_sign_in(s, s.get(User, jane.id))
    with server.db.read(unscoped="test") as s:
        rows = {(t.userId, t.purpose, t.tokenHash) for t in s.scalars(select(OneTimeToken))}
    assert rows == {
        (jane.id, "reset", digest("jane's reset")),
        (bob.id, "two-step", digest(bobs)),
        (jane.id, "two-step", digest(again)),
    }


def test_a_sign_in_waiting_for_its_code_ends_at_its_very_end_with_the_words_shown(server, frozen):
    make_user(server, "jane")
    seed, _ = turn_on(sign_in(server, "jane"))
    later(30)
    with new_client(server) as b:
        token = b.post("/ui/api/session", json={"login": "jane", "password": PW}).json()[
            "twoStepToken"
        ]
        later(twostep.SIGN_IN_MINUTES * 60)
        r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
    words = "That took too long. Sign in again."
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (401, "two-step-expired", words)


def test_a_good_code_says_which_kind_it_was(server, frozen):
    # The sign-in is logged and mailed by the kind (S10.1.9): the app's code, or a recovery code.
    jane = make_user(server, "jane")
    seed, codes = turn_on(sign_in(server, "jane"))
    later(30)
    with server.db.tx(unscoped="test") as s:
        user = s.get(User, jane.id)
        key = server.keys.secrets
        assert twostep.check_code(s, key, user, code(seed)) == "code"
        assert twostep.check_code(s, key, user, codes[0]) == "recovery-code"
        assert twostep.check_code(s, key, user, codes[0]) is None
