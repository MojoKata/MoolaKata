"""The image and the compose files keep what requirements S17.8, S15.4 and S13.6 promise:
the unprivileged user, the port, the mounts, the read-only key directory, the health check and
the restart policy. Checked on the files themselves, so a tag or a path can't
drift from the server's own constants."""

import re
import tomllib
from pathlib import Path

import yaml
from PIL import Image

from moolakata import config, paths
from moolakata.dev import wheels
from moolakata.keys.cli import SERVER_UID

INSTALL = paths.WEB / "install"
REGISTRY = "ghcr.io/mojokata"  # where releases are published (S17.8.2)
DOCKERFILE = (INSTALL / "Dockerfile").read_text()
COMPOSE = {
    name: yaml.safe_load((INSTALL / name).read_text())
    for name in ("compose.yaml", "compose.tls.yaml")
}
EXAMPLE = config.parse(tomllib.loads((INSTALL / "moolakata.toml").read_text()), "moolakata.toml")
VERSION = paths.version()


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def _the_installed_release(found: set[str], where: str):
    """The install files name one release: web/VERSION's on a release's commit, and an
    earlier one while web/VERSION names the next release with -dev (S17.10.2.2)."""
    assert len(found) == 1, f"{where} name {found}"
    (release,) = found
    if VERSION.endswith("-dev"):
        assert _numbers(release) < _numbers(VERSION.removesuffix("-dev")), (
            f"{where} name {release}, not a release before {VERSION}"
        )
    else:
        assert release == VERSION, f"{where} name {release}, the build {VERSION}"


def _mounts(service: dict) -> dict[str, tuple[str, bool]]:
    """{container path: (host path, read only)} of a service's bind mounts."""
    out = {}
    for volume in service.get("volumes", []):
        host, target, *flags = volume.split(":")
        out[target] = (host, "ro" in flags)
    return out


def test_the_image_runs_as_the_server_account_on_its_port():
    assert f"USER {SERVER_UID}:{SERVER_UID}" in DOCKERFILE
    assert f"useradd --uid {SERVER_UID} --gid {SERVER_UID}" in DOCKERFILE
    assert f"EXPOSE {config.DEFAULT_PORT}" in DOCKERFILE
    assert 'ENTRYPOINT ["moolakata"]' in DOCKERFILE and 'CMD ["serve"]' in DOCKERFILE
    assert re.search(r'HEALTHCHECK .*\n\s+CMD \["moolakata", "health"\]', DOCKERFILE)


def test_the_image_is_built_from_pinned_sources():
    """A base pinned by digest, the build tool pinned with hashes, and no secret or dev file in
    the build context (S13.7.11, S15.4.5)."""
    base = rf"^ARG PYTHON=python:3\.{wheels.MINOR}-[\w.-]+@sha256:[0-9a-f]{{64}}$"
    assert re.search(base, DOCKERFILE, re.M), "the base image must be the project's Python"
    requirements = (INSTALL / "build-requirements.txt").read_text()
    assert "--hash=sha256:" in requirements
    assert "--require-hashes" in DOCKERFILE
    ignored = (paths.ROOT / ".dockerignore").read_text().split()
    for entry in (".git", "**/.venv", "web/.dev"):
        assert entry in ignored, f".dockerignore must leave out {entry}"


def test_the_image_makes_the_directories_the_example_config_names():
    data, backups = EXAMPLE.data_dir, EXAMPLE.backup_dir
    assert f"install -d -o {SERVER_UID} -g {SERVER_UID} -m 0700 {data} {backups}" in DOCKERFILE
    assert EXAMPLE.mode == "proxy" and EXAMPLE.port == config.DEFAULT_PORT


def test_the_version_is_a_release_or_the_next_ones_dev():
    """S17.10.2.2: a release's three numbers on its commit, the next release's with -dev between
    releases; the connector and Courier carry the server's."""
    assert re.fullmatch(r"\d+\.\d+\.\d+(-dev)?", VERSION), VERSION
    for name in ("connector", "courier"):
        root = paths.ROOT / name
        project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
        package = (root / f"moolakata_{name}" / "__init__.py").read_text()
        assert project["version"] == VERSION and f'VERSION = "{VERSION}"' in package, name


def test_every_compose_service_runs_an_image_of_the_installed_release():
    found = set()
    for name, compose in COMPOSE.items():
        for service, spec in compose["services"].items():
            image = re.fullmatch(
                rf"{REGISTRY}/moolakata(-connector|-courier)?:(\d+\.\d+\.\d+)", spec["image"]
            )
            assert image, f"{name}: {service} runs {spec['image']}"
            found.add(image[2])
        assert compose["services"]["connector"]["image"].startswith(
            f"{REGISTRY}/moolakata-connector:"
        )
        assert compose["services"]["courier"]["image"].startswith(f"{REGISTRY}/moolakata-courier:")
    _the_installed_release(found, "the compose files")


CONNECTOR_PORT = int(
    re.search(
        r"^PORT = (\d+)$",
        (paths.ROOT / "connector" / "moolakata_connector" / "page.py").read_text(),
        re.M,
    ).group(1)
)


def test_the_connector_service_is_apart_locked_down_and_reaches_nothing_in():
    """Its own volume that MoolaKata never mounts, its page's port the only one published,
    read only, all capabilities dropped (S18.2.1, S18.10, S18.11); its socket on a tmpfs
    inside the container."""
    for name, compose in COMPOSE.items():
        c = compose["services"]["connector"]
        assert c["ports"] == [f"{CONNECTOR_PORT}:{CONNECTOR_PORT}"], name
        assert "MOOLAKATA_CONNECTOR_NAMES" in c["environment"], name
        assert c["restart"] == "unless-stopped", name
        assert c["read_only"] is True and c["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in c["security_opt"], name
        assert any(x.startswith("/run/moolakata-connector:uid=10002") for x in c["tmpfs"]), name
        mounts = _mounts(c)
        assert "/var/lib/moolakata-connector" in mounts, name
        assert mounts["/var/lib/moolakata-connector"][0] == "connector-data", name
        assert "connector-data" in compose["volumes"], name
        server = _mounts(compose["services"]["moolakata"])
        assert not any(h == "connector-data" for h, _ in server.values()), name
        for h, _ in mounts.values():
            assert h not in {h2 for h2, _ in server.values()}, f"{name}: a mount shared"
    dockerfile = (paths.ROOT / "connector" / "Dockerfile").read_text()
    assert "USER 10002:10002" in dockerfile and f"EXPOSE {CONNECTOR_PORT}\n" in dockerfile
    assert re.search(r"^ARG PYTHON=python:3\.14-[\w.-]+@sha256:[0-9a-f]{64}$", dockerfile, re.M)
    assert "--require-hashes" in dockerfile


COURIER_MAIN = (paths.ROOT / "courier" / "moolakata_courier" / "main.py").read_text()
COURIER_PORT = int(re.search(r'"MOOLAKATA_COURIER_PORT", "(\d+)"', COURIER_MAIN).group(1))
COURIER_UID = 10003
# Every compose file that runs Courier beside the server (S19.10.1).
WITH_COURIER = {
    **COMPOSE,
    "compose.truenas.yaml": yaml.safe_load((INSTALL / "compose.truenas.yaml").read_text()),
}


# The folder the server and Courier share alone, where the server leaves Courier's pairing
# code (S19.5.2), as the images have it.
PAIRING = str(config.DEFAULT_PAIRING)


def test_the_server_and_courier_alone_share_the_folder_they_pair_through():
    """S19.5.2: a named volume of the compose project's own, the server's to write and
    Courier's to read, mounted by no other service; both images make the folder the server's,
    so a new volume takes that owner from whichever of the two is made first."""
    for name, compose in WITH_COURIER.items():
        assert "courier-pairing" in compose["volumes"], name
        users = {
            s: _mounts(spec)[PAIRING]
            for s, spec in compose["services"].items()
            if PAIRING in _mounts(spec)
        }
        assert users == {
            "moolakata": ("courier-pairing", False),
            "courier": ("courier-pairing", True),
        }, name
        others = [s for s, spec in compose["services"].items()
                  if "courier-pairing" in {h for h, _ in _mounts(spec).values()}]  # fmt: skip
        assert sorted(others) == ["courier", "moolakata"], name
    made = f"install -d -o {SERVER_UID} -g {SERVER_UID} -m 0755 {PAIRING}"
    assert made in DOCKERFILE
    assert made in (paths.ROOT / "courier" / "Dockerfile").read_text()
    assert f'"{PAIRING}"' in COURIER_MAIN


def test_the_courier_service_is_apart_locked_down_and_reaches_only_the_server():
    """S19.3, S19.10.1: Courier's own volume, which the server never mounts; no published
    port; read only, every capability dropped; its socket on a tmpfs of its account; the
    internal courier network it shares with the server alone, listening on its address there
    and nowhere else, and courier-out, its own route out, which the server does not join."""
    import ipaddress

    for name, compose in WITH_COURIER.items():
        services, networks = compose["services"], compose["networks"]
        c = services["courier"]
        assert "ports" not in c and "network_mode" not in c, name
        assert c["restart"] == "unless-stopped", name
        assert c["read_only"] is True and c["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in c["security_opt"], name
        assert "user" not in c, f"{name}: Courier runs as its image's account"
        assert c["tmpfs"] == [
            "/tmp",
            f"/run/moolakata-courier:uid={COURIER_UID},gid={COURIER_UID},mode=0700",
        ], name
        mounts = _mounts(c)
        assert set(mounts) == {"/var/lib/moolakata-courier", PAIRING}, name
        assert mounts[PAIRING] == ("courier-pairing", True), name
        volume = mounts["/var/lib/moolakata-courier"][0]
        assert volume in (compose.get("volumes") or {}) or volume.startswith("/mnt/"), name
        for service, spec in services.items():
            if service not in ("courier", "courier-permissions"):
                assert volume not in {h for h, _ in _mounts(spec).values()}, f"{name}: {service}"
        # Its networks: the internal one, at a fixed address it alone listens on, and its own
        # way out.
        assert set(c["networks"]) == {"courier", "courier-out"}, name
        address = c["networks"]["courier"]["ipv4_address"]
        assert c["environment"] == {"MOOLAKATA_COURIER_HOST": address}, name
        assert networks["courier"]["internal"] is True, name
        assert not (networks["courier-out"] or {}).get("internal"), name
        joined = {s for s, spec in services.items() if "courier" in spec.get("networks", {})}
        assert joined == {"moolakata", "courier"}, f"{name}: the courier network is theirs alone"
        assert not [s for s, spec in services.items() if s != "courier"
                    and "courier-out" in spec.get("networks", {})], name  # fmt: skip
        # The server keeps its own route out, for its linked servers, at the fixed address
        # DEPLOY.md §9.3's rule names; a fixed address is never one Docker hands out first.
        server = services["moolakata"]["networks"]
        assert set(server) == {"default", "courier"}, name
        assert server["default"]["ipv4_address"] == "172.30.37.2", name
        for net, fixed in (("default", server["default"]), ("courier", server["courier"]),
                           ("courier", c["networks"]["courier"])):  # fmt: skip
            (pool,) = networks[net]["ipam"]["config"]
            at = ipaddress.ip_address(fixed["ipv4_address"])
            assert at in ipaddress.ip_network(pool["subnet"]), f"{name}: {net}"
            assert at not in ipaddress.ip_network(pool["ip_range"]), f"{name}: {net}"
        assert networks["default"]["ipam"]["config"][0]["subnet"] == "172.30.37.0/24", name
        assert "networks" not in services.get("connector", {}), f"{name}: the connector's"
    dockerfile = (paths.ROOT / "courier" / "Dockerfile").read_text()
    assert f"USER {COURIER_UID}:{COURIER_UID}" in dockerfile
    assert f"useradd --uid {COURIER_UID} --gid {COURIER_UID}" in dockerfile
    assert f"EXPOSE {COURIER_PORT}\n" in dockerfile
    assert (
        f"install -d -o {COURIER_UID} -g {COURIER_UID} -m 0700 /var/lib/moolakata-courier "
        "/run/moolakata-courier"
    ) in dockerfile
    assert 'ENTRYPOINT ["moolakata-courier"]' in dockerfile and 'CMD ["serve"]' in dockerfile
    assert re.search(r'HEALTHCHECK .*\n\s+CMD \["moolakata-courier", "status"\]', dockerfile)
    assert re.search(r"^ARG PYTHON=python:3\.14-[\w.-]+@sha256:[0-9a-f]{64}$", dockerfile, re.M)
    assert "--require-hashes" in dockerfile
    assert '"/var/lib/moolakata-courier"' in COURIER_MAIN
    assert '"/run/moolakata-courier/sock"' in COURIER_MAIN


def test_a_courier_on_its_own_is_the_compose_files_courier_with_its_port_and_names():
    """S19.5.6, S19.3.1: install/compose.courier.yaml, which DEPLOY.md §9.2 shows, is the
    compose files' Courier with no server beside it: the same lockdown, restart, logs and
    release; its own volume and no folder shared with a server; its port published for the
    server and its page, at every address of its container; and the names its certificate
    carries for the host it is reached at."""
    apart = yaml.safe_load((INSTALL / "compose.courier.yaml").read_text())
    assert set(apart["services"]) == {"courier"}
    c = apart["services"]["courier"]
    beside = COMPOSE["compose.tls.yaml"]["services"]["courier"]
    differ = {"volumes", "environment", "networks", "ports"}
    assert {k: v for k, v in c.items() if k not in differ} == {
        k: v for k, v in beside.items() if k not in differ
    }
    assert c["ports"] == [f"{COURIER_PORT}:{COURIER_PORT}"]
    assert set(c["environment"]) == {"MOOLAKATA_COURIER_NAMES"}
    assert re.fullmatch(r"[0-9a-z.:,-]+", c["environment"]["MOOLAKATA_COURIER_NAMES"])
    mounts = _mounts(c)
    assert set(mounts) == {"/var/lib/moolakata-courier"}
    assert mounts["/var/lib/moolakata-courier"][0] in apart["volumes"]
    assert "networks" not in c and set(apart["networks"]) == {"default"}
    _the_installed_release({c["image"].rsplit(":", 1)[1]}, "compose.courier.yaml")
    assert c["image"].rsplit(":", 1)[0] == f"{REGISTRY}/moolakata-courier"


def test_every_network_an_install_makes_has_ipv6_off():
    """S13.5: only IPv4 is reached, so each network a compose file makes has IPv6 off, whatever
    the Docker daemon turns on for new ones (TrueNAS turns it on for every network), and every
    service that joins one joins only those: a service on a network of Docker's own making has
    IPv6 as the daemon chooses. An address an install fixes is IPv4."""
    names = ("compose.yaml", "compose.tls.yaml", "compose.truenas.yaml",
             "compose.connector-truenas.yaml", "compose.courier.yaml")  # fmt: skip
    for name in names:
        compose = yaml.safe_load((INSTALL / name).read_text())
        networks = compose.get("networks") or {}
        assert "default" in networks, f"{name}: the default network is declared, IPv6 off"
        for net, spec in networks.items():
            assert (spec or {}).get("enable_ipv6") is False, f"{name}: {net}"
        for service, spec in compose["services"].items():
            if spec.get("network_mode") == "none":
                continue
            assert "network_mode" not in spec, f"{name}: {service}"
            joined = spec.get("networks") or {"default": None}
            assert set(joined) <= set(networks), f"{name}: {service}"
            for net in joined.values() if isinstance(joined, dict) else ():
                assert "ipv6_address" not in (net or {}), f"{name}: {service}"


def test_the_server_service_is_locked_down_and_mounts_no_key():
    """The master key is a phrase, never a file (S15.4): nothing named keys is mounted."""
    for name, compose in COMPOSE.items():
        service = compose["services"]["moolakata"]
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert "/tmp" in service["tmpfs"], name
        # Back after every reboot, locked: a server stopped by a shutdown exited cleanly, which
        # on-failure would leave down (S13.6).
        assert service["restart"] == "unless-stopped", name
        mounts = _mounts(service)
        assert mounts[str(config.DEFAULT_CONFIG)][1], f"{name}: moolakata.toml must be read only"
        assert not mounts[str(EXAMPLE.data_dir)][1] and not mounts[str(EXAMPLE.backup_dir)][1]
        # And the host's time zone, read only, which backups and daily emails follow (S14.9.2).
        assert mounts["/etc/localtime"] == ("/etc/localtime", True), name
        assert service["environment"]["TZ"] == "${TZ:-}", name
        assert set(mounts) == {
            str(EXAMPLE.data_dir),
            str(EXAMPLE.backup_dir),
            str(config.DEFAULT_CONFIG),
            "/etc/localtime",
            PAIRING,
        }, f"{name}: the server mounts its data, its backups, its config, the zone and the folder"
        assert mounts[PAIRING] == ("courier-pairing", False), name
        for spec in compose["services"].values():
            for v in spec.get("volumes", []):
                assert "keys" not in str(v), f"{name}: no key directory exists any more"


def test_host_commands_have_their_socket_and_the_proxy_is_trusted_alone():
    """Host commands reach the server over a Unix socket on a tmpfs of its account (S13.6), and
    the example trusts the proxy's own address, never a range anything else could share
    (S13.3)."""
    import ipaddress

    folder = str(config.DEFAULT_SOCKET.parent)
    for name, compose in COMPOSE.items():
        tmpfs = compose["services"]["moolakata"]["tmpfs"]
        assert f"{folder}:uid={SERVER_UID},gid={SERVER_UID},mode=0700" in tmpfs, name
    assert EXAMPLE.trusted_proxies
    subnet = ipaddress.ip_network(
        COMPOSE["compose.yaml"]["networks"]["default"]["ipam"]["config"][0]["subnet"]
    )
    for proxy in EXAMPLE.trusted_proxies:
        assert proxy in subnet, proxy
    assert f"ipv4_address: {EXAMPLE.trusted_proxies[0]}" in (INSTALL / "compose.yaml").read_text()


def test_the_published_port_fits_each_mode():
    """Behind a reverse proxy the plain-HTTP listener is published on the host's loopback only;
    the proxy examples reach it by service name. The tls example serves the LAN itself."""
    port = config.DEFAULT_PORT
    assert COMPOSE["compose.yaml"]["services"]["moolakata"]["ports"] == [f"127.0.0.1:{port}:{port}"]
    assert COMPOSE["compose.tls.yaml"]["services"]["moolakata"]["ports"] == [f"{port}:{port}"]
    for example in (INSTALL / "proxy").iterdir():
        assert f"moolakata:{port}" in example.read_text(), example.name


def test_no_service_runs_as_root_and_the_key_commands_need_none():
    """The key commands run as the image's own user: the keyring is in the data directory,
    which the server's account owns. The welcome makes the key, so no command shows a phrase
    (S15.4.4, S15.4.7)."""
    for name, compose in COMPOSE.items():
        services = compose["services"]
        assert set(services) == {"moolakata", "connector", "courier"}, name
        for service, spec in services.items():
            assert "user" not in spec, f"{name}: {service} must run as the image's user"
    text = (INSTALL / "compose.yaml").read_text()
    assert "keys init" not in text and "welcome" in text
    assert "keys unlock" in text


def test_the_smoke_script_is_there_for_each_platform():
    """The release gate (S17.8.1): the three images built for a platform and run once."""
    script = INSTALL / "smoke.sh"
    assert script.exists() and script.stat().st_mode & 0o111, (
        "web/install/smoke.sh must be executable"
    )
    text = script.read_text()
    assert "linux/arm64" in text and "keys unlock" in text
    # A new server's welcome, then the locked start after a restart (S15.4).
    assert "wait_for uninitialized" in text and "/ui/api/welcome/key" in text
    assert "wait_for locked" in text
    # Every image of the one list, each from its own Dockerfile (test_release_tools holds it).
    assert '"$ROOT/web/install/images.json"' in text and '-f "$ROOT/$dockerfile"' in text
    # Courier (S19.4.2, S19.5): locked and unpaired at its start, on the one address it is
    # given; paired by the server through the folder they share and confirmed by it, no code
    # handled; its page served; unlocked by the server then and again after a restart; its
    # status reported; paired again by Pair after an Unpair; and a clean stop each time.
    assert '-e "MOOLAKATA_COURIER_HOST=$COURIER_IP"' in text
    assert '"listening on $COURIER_IP:37376"' in text
    assert '== "unpaired, locked"' in text
    assert '": paired, locked until the server unlocks it"' in text
    # A log read whole: under pipefail, grep -q stopping early fails the pipe it reads.
    assert "docker logs mkcr-smoke 2>&1 | grep" not in text
    assert "/ui/api/settings/courier/pairings" in text and "moolakata-courier pair" not in text
    assert "-v mkpair-smoke:/var/lib/moolakata-pairing:ro" in text
    assert "-v mkpair-smoke:/var/lib/moolakata-pairing \\\n" in text
    assert text.count("paired_beside ") == 2 and "/ui/api/settings/courier/unpair" in text
    assert "test ! -e /var/lib/moolakata-pairing/code" in text
    assert text.count('[[ "$(courier_state)" == "paired, unlocked" ]]') >= 2
    assert text.count("courier_up\n") == 2 and text.count("courier_stop\n") == 2


def _one_time_step(
    compose: dict, service: str, uid: int, owned: list[str], name: str = "permissions"
) -> None:
    """A TrueNAS app's `permissions` step: root with CHOWN alone, no network, its datasets and
    nothing else, giving them to the service's account once before it starts, which waits for
    it to succeed; so nothing is typed in a shell."""
    app, step = compose["services"][service], compose["services"][name]
    assert app["depends_on"] == {name: {"condition": "service_completed_successfully"}}
    assert step["image"] == app["image"] and step["user"] == "0:0"
    assert step["entrypoint"] == ["chown", f"{uid}:{uid}", *owned]
    assert step["cap_drop"] == ["ALL"] and step["cap_add"] == ["CHOWN"]
    assert step["network_mode"] == "none" and step["restart"] == "no" and step["read_only"]
    assert "no-new-privileges:true" in step["security_opt"]
    own = {t: m for t, m in _mounts(app).items() if t not in ("/etc/localtime", PAIRING)}
    assert _mounts(step) == own
    assert set(owned) == set(_mounts(step))


def test_the_truenas_app_keeps_the_compose_files_promises():
    """install/compose.truenas.yaml (S17.8.3), which docs/DEPLOY.md shows to paste, is the tls
    example's server with the datasets for host paths and its configuration in
    MOOLAKATA_CONFIG (S17.8), after a one-time step that gives the datasets to its account:
    the same lockdown, port, restart and logs, and the release they install; nothing typed in
    a shell."""
    truenas = yaml.safe_load((INSTALL / "compose.truenas.yaml").read_text())
    connector = yaml.safe_load((INSTALL / "compose.connector-truenas.yaml").read_text())
    apart = yaml.safe_load((INSTALL / "compose.courier.yaml").read_text())
    guide = (paths.ROOT / "docs" / "DEPLOY.md").read_text()
    blocks = re.findall(r"^```yaml\n(.*?)^```", guide, re.M | re.S)
    assert [yaml.safe_load(b) for b in blocks] == [truenas, connector, apart], (
        "the guide shows the files as they are"
    )
    # The connector's app (S18.10) is the compose file's connector, with a dataset for its
    # volume, given to its account by the same kind of one-time step, and the NAS's address
    # for its page.
    app = connector["services"]["connector"]
    example = COMPOSE["compose.tls.yaml"]["services"]["connector"]
    differ = {"volumes", "environment", "depends_on"}
    assert {k: v for k, v in app.items() if k not in differ} == {
        k: v for k, v in example.items() if k not in differ
    }
    assert set(_mounts(app)) == {"/var/lib/moolakata-connector", "/etc/localtime"}
    assert app["environment"]["MOOLAKATA_CONNECTOR_NAMES"]
    _one_time_step(connector, "connector", 10002, ["/var/lib/moolakata-connector"])
    app = truenas["services"]["moolakata"]
    tls = COMPOSE["compose.tls.yaml"]["services"]["moolakata"]
    differ = {"volumes", "environment", "depends_on"}
    assert {k: v for k, v in app.items() if k not in differ} == {
        k: v for k, v in tls.items() if k not in differ
    }
    want = {t: ro for t, (_, ro) in _mounts(tls).items() if t != str(config.DEFAULT_CONFIG)}
    assert {t: ro for t, (_, ro) in _mounts(app).items()} == want
    given = config.configured(None, app["environment"])
    assert (given.mode, given.port) == ("tls", 37373) and given.cert_names
    assert {str(given.data_dir), str(given.backup_dir)} <= set(_mounts(app))
    _one_time_step(truenas, "moolakata", SERVER_UID, [str(given.data_dir), str(given.backup_dir)])
    # Courier (S19.10.1) is the tls example's, with a dataset of its own for its volume, given
    # to its account by a one-time step of its own; and the same networks.
    app = truenas["services"]["courier"]
    example = COMPOSE["compose.tls.yaml"]["services"]["courier"]
    differ = {"volumes", "depends_on"}
    assert {k: v for k, v in app.items() if k not in differ} == {
        k: v for k, v in example.items() if k not in differ
    }
    assert _mounts(app) == {
        "/var/lib/moolakata-courier": ("/mnt/tank/moolakata/courier", False),
        PAIRING: ("courier-pairing", True),
    }
    _one_time_step(
        truenas, "courier", COURIER_UID, ["/var/lib/moolakata-courier"], "courier-permissions"
    )
    assert truenas["networks"] == COMPOSE["compose.tls.yaml"]["networks"]
    steps = {"permissions", "courier-permissions"}
    assert set(truenas["services"]) == {"moolakata", "courier", *steps}
    tags = re.findall(r"moolakata[:-](\d+\.\d+\.\d+)", guide)
    assert tags
    _the_installed_release(set(tags), "the guide's tags")


CATALOG = paths.ROOT / "publish" / "truenas"


def _catalog_config(template: str, consts: dict, certificate: bool) -> str:
    """The TOML the server's catalog template gives MOOLAKATA_CONFIG, for one certificate
    choice, the default port and one address: its block's few substitutions, done here."""
    block = re.search(r"\{% set config -%\}\n(.*?)\{%- endset %\}", template, re.S).group(1)
    block = re.sub(
        r"\{% if values\.network\.certificate_id -%\}\n(.*?)\{% endif -%\}\n",
        lambda m: m.group(1) if certificate else "",
        block,
        flags=re.S,
    )
    given = {
        "values.network.web_port.port_number": str(config.DEFAULT_PORT),
        "values.moolakata.names | tojson": '["192.168.1.20"]',
        **{f"values.consts.{k}": str(v) for k, v in consts.items()},
    }
    out = re.sub(r"\{\{ (.*?) \}\}", lambda m: given[m.group(1)], block)
    assert "{%" not in out and "{{" not in out, "the block uses only what is substituted here"
    return out


def _catalog_courier(values: dict, template: str, service: dict) -> None:
    """Courier in MoolaKata's catalog app (S19.10.1): the compose service's image and release,
    as its own account, read only, with its socket's tmpfs, a storage of its own and no port.
    On a bridge it shares a network of the app's own with the server alone; on the host's
    network it listens on the loopback, where the server finds it by its name."""
    consts = values["consts"]
    image = values["images"]["courier_image"]
    assert f"{image['repository']}:{image['tag']}" == service["image"]
    assert image["tag"] == values["images"]["image"]["tag"]
    assert consts["courier_container_name"] == "courier" and consts["courier_user"] == COURIER_UID
    assert consts["courier_data_path"] == "/var/lib/moolakata-courier"
    c2 = 'tpl.add_container(values.consts.courier_container_name, "courier_image")'
    assert f"{{% set c2 = {c2} %}}" in template
    courier = template[template.index(c2) :]
    for line in (
        "c2.set_user(values.consts.courier_user, values.consts.courier_user)",
        "c2.set_read_only(true)",
        'c2.healthcheck.set_custom_test(["CMD", "moolakata-courier", "status"])',
        "c2.add_storage(values.consts.courier_data_path, values.storage.courier)",
        'perm_container.add_or_skip_action("courier", values.storage.courier, courier_perms)',
        'c2.add_storage("/tmp", {"type": "tmpfs"})',
        'c2.add_storage("/run/moolakata-courier", {"type": "tmpfs", "tmpfs_config": {"uid": '
        'values.consts.courier_user, "gid": values.consts.courier_user, "mode": "0700"}})',
        "c2.depends.add_dependency(values.consts.perms_container_name, "
        '"service_completed_successfully")',
    ):
        assert f"{{% do {line} %}}" in courier, line
    assert "c2.add_port" not in template and "c2.add_caps" not in template
    host, bridge = re.search(
        r"\{% if values\.network\.host_network %\}(.*?)\{% else %\}(.*?)\{% endif %\}",
        courier,
        re.S,
    ).groups()
    assert 'c2.environment.add_env("MOOLAKATA_COURIER_HOST", "127.0.0.1")' in host
    assert 'c1.add_extra_host(values.consts.courier_container_name, "127.0.0.1")' in host
    assert "set courier_net = tpl.networks.create_internal(" in bridge
    assert "c1.add_network(courier_net)" in bridge and "c2.add_network(courier_net)" in bridge


def test_the_truenas_catalog_apps_keep_the_compose_files_promises():
    """publish/truenas (S17.8.3.1): each app is its compose service's image and release, run
    as the image's account with the same memory mounts and health check, from a form with a
    port, a certificate and a time zone of TrueNAS's, ixVolumes by default and no user section;
    and the server's template gives it the configuration it reads, tls mode, with or without
    a certificate. As TrueNAS's tools write them, so they change nothing."""
    tags = set()
    services = COMPOSE["compose.yaml"]["services"]
    for name, service, uid, port, health in (
        (
            "moolakata",
            "moolakata",
            SERVER_UID,
            config.DEFAULT_PORT,
            '["CMD", "moolakata", "health"]',
        ),
        (
            "moolakata-connector",
            "connector",
            10002,
            37374,
            '["CMD", "moolakata-connector", "status"]',
        ),
    ):
        app = CATALOG / name
        meta, values, questions = (
            yaml.safe_load((app / f).read_text())
            for f in ("app.yaml", "ix_values.yaml", "questions.yaml")
        )
        template = (app / "templates" / "docker-compose.yaml").read_text()
        image = values["images"]["image"]
        assert f"{image['repository']}:{image['tag']}" == services[service]["image"], name
        assert meta["app_version"] == image["tag"] and meta["name"] == name
        tags.add(image["tag"])
        assert meta["train"] == "community" and meta["lib_version_hash"]
        assert (app / "item.yaml").exists()
        # TrueNAS's tools list each container's account by the container's name.
        accounts = {"moolakata": [COURIER_UID, uid]}.get(name, [uid])
        assert [c["uid"] for c in meta["run_as_context"]] == accounts
        consts = values["consts"]
        assert (consts["run_as_user"], consts["run_as_group"]) == (uid, uid)
        assert sorted(p.name for p in (app / "templates" / "test_values").iterdir()) == [
            "basic-values.yaml",
            "hostnet-values.yaml",
            "https-values.yaml",
        ]
        # The form.
        asked = {q["variable"]: q for q in questions["questions"]}
        assert "run_as" not in asked, "the image's account is fixed"
        assert asked["TZ"]["schema"]["$ref"] == ["definitions/timezone"]
        network = {a["variable"]: a["schema"] for a in asked["network"]["schema"]["attrs"]}
        web = {a["variable"]: a["schema"] for a in network["web_port"]["attrs"]}
        assert web["port_number"]["default"] == port
        assert network["certificate_id"]["$ref"] == ["definitions/certificate"]
        for store in asked["storage"]["schema"]["attrs"]:
            kinds = {a["variable"]: a["schema"] for a in store["schema"]["attrs"]}
            assert kinds["type"]["default"] == "ix_volume", store["variable"]
            host = {a["variable"]: a["schema"] for a in kinds["host_path_config"]["attrs"]}
            assert host["auto_permissions"]["default"] is True, store["variable"]
        # The lockdown, as the compose service has it.
        assert "set_user(values.consts.run_as_user, values.consts.run_as_group)" in template
        assert "set_read_only(not values.network.certificate_id)" in template
        assert f"healthcheck.set_custom_test({health})" in template
        assert "add_caps" not in template and "set_privileged" not in template
        # What TrueNAS's tools refuse otherwise: Host Network, a choice of the form, declared
        # as a risk, which app.yaml lists; and a reason given for each field's characters.
        assert "network" in asked and '{% do tpl.notes.declare_risk("host_network") %}' in template
        assert meta["risks"] == [{"key": "host_network", "label": "Host Networking"}], name

        def fields(schema):
            yield schema
            for sub in schema.get("attrs", []) + schema.get("items", []):
                yield from fields(sub["schema"])

        for q in asked.values():
            for schema in fields(q["schema"]):
                assert "valid_chars" not in schema or schema.get("valid_chars_error"), q
        for mount in services[service]["tmpfs"]:
            path, _, opts = mount.partition(":")
            if not opts:
                assert f'add_storage("{path}", {{"type": "tmpfs"}})' in template
                continue
            assert opts == f"uid={uid},gid={uid},mode=0700"
            assert (
                f'add_storage("{path}", {{"type": "tmpfs", "tmpfs_config": {{"uid": '
                f'values.consts.run_as_user, "gid": values.consts.run_as_group, "mode": "0700"}}}})'
            ) in template
        if name == "moolakata":
            for certificate in (False, True):
                given = config.configured(
                    None, {"MOOLAKATA_CONFIG": _catalog_config(template, consts, certificate)}
                )
                assert (given.mode, given.port) == ("tls", config.DEFAULT_PORT)
                assert given.cert_names == ("192.168.1.20",)
                assert (str(given.data_dir), str(given.backup_dir)) == (
                    consts["data_path"],
                    consts["backups_path"],
                )
                assert given.tls_given == (
                    (Path(consts["ssl_cert_path"]), Path(consts["ssl_key_path"]))
                    if certificate
                    else None
                )
            _catalog_courier(values, template, services["courier"])
        if name == "moolakata-connector":
            # MoolaKata links to the page at its first address, so the install needs one.
            assert "{% if not values.moolakata_connector.names %}" in template
            assert "tpl.funcs.fail(" in template
    _the_installed_release(tags, "publish/truenas's images")
    # What the request links for TrueNAS's CDN: two icons and the connector's pictures in the
    # repository, saved as the app's are, PNG of 256 colors; the app's four pictures are made
    # by CI from main and published on the Pages site (S12.7.5).
    script = (CATALOG / "create-pr.sh").read_text()
    media = re.search(r"^MEDIA=\((.*?)^\)", script, re.M | re.S).group(1).split()
    assert len([m for m in media if m.endswith(".svg")]) == 2
    published = [m for m in media if m.startswith("https://")]
    assert published == [
        f"https://mojokata.github.io/MoolaKata/screenshots/truenas/moolakata-{n}.png"
        for n in range(1, 5)
    ]
    for path in (m for m in media if m not in published):
        assert (paths.ROOT / path).is_file(), path
        if path.endswith(".png"):
            with Image.open(paths.ROOT / path) as shot:
                assert shot.mode == "P" and len(shot.getcolors(256) or []) <= 256, path


def test_the_workflows_pin_their_actions_and_the_register_lists_them():
    """S17.10.3: every action is pinned by a full commit, named in docs/dependencies.md with
    that commit, and a workflow's token can only read unless a job asks for more."""
    register = (paths.ROOT / "docs" / "dependencies.md").read_text()
    workflows = sorted((paths.ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows
    for wf in workflows:
        text = wf.read_text()
        assert yaml.safe_load(text)["permissions"] == {"contents": "read"}, wf.name
        for action, ref in re.findall(r"uses:\s*([\w.-]+/[\w.-]+)@(\S+)", text):
            assert re.fullmatch(r"[0-9a-f]{40}", ref), f"{wf.name}: {action}@{ref} is not a commit"
            assert f"| {action} |" in register and ref in register, (
                f"{action} isn't in the register"
            )


def test_the_register_names_the_one_job_that_attests():
    """S17.10.3: `id-token: write` is held by release.yml's joining and attesting job alone,
    and the register's row for the attesting action names that job, not another."""
    jobs = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "release.yml").read_text())[
        "jobs"
    ]
    holders = [
        n for n, job in jobs.items() if job.get("permissions", {}).get("id-token") == "write"
    ]
    attesting = [
        n
        for n, job in jobs.items()
        if any("attest-build-provenance" in step.get("uses", "") for step in job["steps"])
    ]
    assert holders == attesting == ["publish"]
    register = (paths.ROOT / "docs" / "dependencies.md").read_text()
    (row,) = [
        r for r in register.splitlines() if r.startswith("| actions/attest-build-provenance |")
    ]
    assert "(`publish`) only, which alone holds `id-token: write`" in row
