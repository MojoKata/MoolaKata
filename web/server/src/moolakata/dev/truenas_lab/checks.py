"""`test`: the server's and Courier's images built from this checkout, loaded on the lab NAS, and
the five checks run against them, each logged with the times it measured:

1. DEPLOY.md §4.2's YAML as written: its networks have IPv6 off; Courier pairs beside the server
   by itself (S19.5.2), the code is gone from the folder they share, Unpair then Pair pairs again
   with no code shown, and a restart of Courier, of the server or of both is unlocked again
   (S19.4.2).
2. The catalog app (S17.8.3.1), rendered by TrueNAS's own current tools, on a bridge network and
   on the host's: the same, its permissions step leaving the shared volume to uid 10001.
3. DEPLOY.md §9.3's rule on check 1's server: no IPv4 way out but to Courier, and no IPv6 at all.
4. A Courier installed on its own (S19.5.6) from DEPLOY.md §9.2's YAML as written, its certificate
   naming the NAS's addresses (S19.3.1), paired on its page from a browser and confirmed in
   Settings › Courier.
5. Courier stopped during a pairing: Settings › Courier says it is unreachable (S19.9).

Evidence goes to runs/<time>/: log.txt, summary.json and shots/."""

import datetime as dt
import gzip
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from ... import paths
from ..release import images
from . import APART_PORT, CATALOG_PORT, COURIER_PORT, YAML_PORT, Lab, apps
from .browser import Browser
from .client import Server, paired, summary
from .nas import Nas, RpcError
from .vm import proc, run

TAG = "truenas-lab"
# The two images of the one list (web/install/images.json) that the NAS runs together, each
# built from its Dockerfile with the repository's root as its context, as smoke.sh builds them.
LISTED = {i.name: i for i in images.load().images}
IMAGES = {"server": f"moolakata:{TAG}", "courier": f"moolakata-courier:{TAG}"}
DOCKERFILES = {
    key: (LISTED[ref.split(":", 1)[0]].dockerfile_path, paths.ROOT) for key, ref in IMAGES.items()
}
APART_COURIER = f"ix-{apps.COURIER_APP}-courier-1"  # DEPLOY.md §9.2's, as a custom app
PROBE = "/mnt/tank/.mk-probe.py"
RULE = "-s 172.30.37.2 -m conntrack --ctstate NEW -j DROP"  # DEPLOY.md §9.3's, word for word
CHECKS = {
    1: "DEPLOY.md §4.2's YAML: Courier pairs beside the server",
    2: "the catalog app, bridge and host network: Courier pairs beside the server",
    3: "DEPLOY.md §9.3's rule: no way out but to Courier",
    4: "a Courier on its own, paired on its page",
    5: "Courier stopped during a pairing: Settings › Courier says unreachable",
}
ORDER = (1, 3, 5, 2, 4)  # 3 and 5 use check 1's install


class Failed(AssertionError):
    pass


def containers(project: str) -> tuple[str, str]:
    """A TrueNAS app's server and Courier containers, as its Docker Compose project names them."""
    return f"ix-{project}-moolakata-1", f"ix-{project}-courier-1"


class Run:
    def __init__(self, lab: Lab, only: set[int]):
        self.lab = lab
        self.only = only
        self.dir = lab.runs / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.shots = self.dir / "shots"
        self.shots.mkdir(parents=True)
        self.logfile = (self.dir / "log.txt").open("a")
        self.results: list[dict] = []
        self.nas: Nas | None = None
        self.browser: Browser | None = None

    def log(self, msg: str) -> None:
        line = f"{dt.datetime.now().strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        self.logfile.write(line + "\n")
        self.logfile.flush()

    def sh(self, command: str, seconds: float = 900, ok: bool = True) -> str:
        """A root command on the NAS; one that fails fails the check, unless `ok` is False."""
        status, out = self.nas.root(command, seconds=seconds)
        if ok and status:
            raise Failed(f"`{command[:200]}` exited {status}: {out[-1500:]}")
        return out

    # The preparation: images, the NAS cleaned of an earlier run, the probe in place.

    def build(self) -> Path:
        out = self.lab.dir / "images.tar.gz"
        for name, (dockerfile, context) in DOCKERFILES.items():
            self.log(f"building {IMAGES[name]} from {dockerfile.relative_to(paths.ROOT)}")
            run("docker", "buildx", "build", "-q", "-f", str(dockerfile), "-t", IMAGES[name],
                "--load", str(context))  # fmt: skip
        save = ["docker", "save", *IMAGES.values()]
        with (
            subprocess.Popen(save, stdout=subprocess.PIPE) as p,  # noqa: S603 - the lab's own images
            gzip.open(out, "wb", compresslevel=1) as z,
        ):
            shutil.copyfileobj(p.stdout, z)
        if p.returncode:
            raise Failed(f"docker save exited {p.returncode}")
        self.log(f"saved both images: {out.stat().st_size >> 20} MiB")
        return out

    def names(self) -> dict[str, list[str]]:
        """What the install files call the two images: each loaded image is tagged on the NAS
        under every name, so the YAML and the catalog app run as written."""
        deploy = apps.DEPLOY.read_text()
        names = apps.images(apps.deploy_yaml(deploy))
        names += apps.images(apps.courier_yaml(deploy, "10.0.2.15"))
        names += apps.catalog_images((apps.CATALOG_APP / "ix_values.yaml").read_text())
        out: dict[str, list[str]] = {"server": [], "courier": []}
        for n in dict.fromkeys(names):
            out["courier" if "courier" in n.rsplit("/", 1)[-1] else "server"].append(n)
        return out

    def prepare(self, tarball: Path) -> None:
        self.clean()
        self.log("uploading the images")
        self.nas.upload(tarball, "/mnt/tank/.mk-images.tar.gz")
        tags = "; ".join(
            f"docker tag {IMAGES[k]} {shlex.quote(n)}" for k, ns in self.names().items() for n in ns
        )
        self.log(
            self.sh(
                f"docker load -i /mnt/tank/.mk-images.tar.gz && {tags} && "
                "rm /mnt/tank/.mk-images.tar.gz && docker images --format "
                "'{{.Repository}}:{{.Tag}} {{.ID}}' | grep moolakata"
            )
        )
        self.nas.upload(Path(__file__).with_name("probe.py"), PROBE)

    def clean(self) -> None:
        """What an earlier run left: the lab's apps, the rule, the datasets' contents, the images;
        and any container an earlier lab ran by hand rather than as an app (`mk-` and a name,
        such as the Courier on its own that once held port 37376), with its volume: on this NAS,
        which is the lab's alone, nothing else is named so."""
        present = {
            a["name"] for a in self.nas.call("app.query", [["name", "in", list(apps.LAB_APPS)]])
        }
        for name in sorted(present):
            self.log(f"deleting the app {name} an earlier run left")
            self.nas.job("app.delete", name, {"remove_images": False, "remove_ix_volumes": True})
        self.sh(
            "for c in $(docker ps -aq --filter name=^mk-); do docker rm -f $c >/dev/null; done; "
            "for v in $(docker volume ls -q --filter name=^mk-); do docker volume rm $v; done; "
            f"while iptables -D DOCKER-USER {RULE} 2>/dev/null; do :; done; "
            "for v in $(docker volume ls -q | "
            "grep -E '^ix-(moolakata|mkcat|mkhost|mkapart|mkcourier)_'); do "
            "docker volume rm $v; done; for d in /mnt/tank/moolakata /mnt/tank/mkapart; do "
            "[ -d $d ] && find $d -mindepth 2 -delete; done; "
            "for i in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep moolakata); do "
            "docker rmi $i >/dev/null; done; true",
            ok=False,
        )

    # The pieces the checks share.

    def datasets(self, names: list[str]) -> None:
        for ds in names:
            if not self.nas.call("pool.dataset.query", [["id", "=", ds]]):
                self.nas.call("pool.dataset.create", {"name": ds, "share_type": "GENERIC"})

    def ipv6_off(self, project: str) -> None:
        out = self.sh(
            "for n in $(docker network ls -q --filter "
            f"label=com.docker.compose.project=ix-{project}); "
            "do docker network inspect $n --format '{{.Name}} ipv6={{.EnableIPv6}} "
            "internal={{.Internal}}'; done"
        )
        self.log("networks: " + "; ".join(out.splitlines()))
        if not out.strip() or "ipv6=true" in out:
            raise Failed(f"a network of {project} has IPv6 on, or none was found: {out}")

    def courier_unlocked(self, c: str, seconds: int) -> int:
        """Seconds until Courier's own status says it is paired and unlocked."""
        out = self.sh(
            f"t0=$(date +%s); for i in $(seq 1 {seconds}); do "
            f's="$(docker exec {c} moolakata-courier status 2>&1 | head -1)"; '
            'case "$s" in *"paired, unlocked"*) echo "$(( $(date +%s) - t0 ))"; exit 0;; esac; '
            'sleep 1; done; echo "$s"; exit 1',
            ok=False,
        ).strip()
        if not out.isdigit():
            raise Failed(f"{c} not unlocked within {seconds}s: {out}")
        return int(out)

    def beside(self, server: Server, project: str, shot: str) -> None:
        """Check 1's and 2's steps on a server installed with its Courier (S19.5.2, S19.4.2)."""
        s, c = containers(project)
        server.welcome()
        self.log("the welcome made the key and the first admin")
        self.nas.root(
            f"printf '%s\\n' {shlex.quote(server.phrase)} > /mnt/tank/.mk-phrase-{project}"
        )
        took, v = server.wait_courier(paired("folder"), 180, "Courier paired beside the server")
        self.log(
            f"paired beside the server and unlocked {took:.0f}s after the welcome: {summary(v)}"
        )
        status = self.sh(f"docker exec {c} moolakata-courier status")
        if v["fingerprint"] not in status:
            raise Failed(f"Courier's own status names another fingerprint: {status}")
        left = self.sh(
            f"docker exec {s} sh -c 'stat -c %u:%g /var/lib/moolakata-pairing; "
            "ls -A /var/lib/moolakata-pairing'"
        ).split()
        if left != ["10001:10001"]:
            raise Failed(f"the shared folder after the pairing (owner, files): {left}")
        self.log("the code is gone from the shared folder, which uid 10001 owns")
        self.browser.settings(server, self.shots / f"{shot}.png")
        server.unpair()
        answer = server.pair()
        if answer.get("code") is not None or answer.get("via") != "folder":
            raise Failed(f"Pair beside the server showed a code: {answer}")
        took, v = server.wait_courier(paired("folder"), 90, "paired again after Unpair and Pair")
        self.log(f"Unpair, then Pair: no code shown, paired again after {took:.0f}s")
        self.restarts(project)

    def restarts(self, project: str) -> None:
        s, c = containers(project)
        unlock = (
            f"for i in $(seq 1 120); do docker exec {s} moolakata health >/dev/null 2>&1 && break; "
            f"sleep 1; done; docker exec -i {s} moolakata keys unlock "
            f"< /mnt/tank/.mk-phrase-{project}"
        )
        for what, cmd in (
            ("Courier restarted", f"docker restart -t 10 {c}"),
            ("the server restarted, unlocked from the host", f"docker restart -t 10 {s}; {unlock}"),
            (
                "both restarted, the server unlocked from the host",
                f"docker restart -t 10 {s} {c}; {unlock}",
            ),
        ):
            self.sh(cmd + " >/dev/null 2>&1")
            took = self.courier_unlocked(c, 120)
            if took > 90:
                raise Failed(f"{what}: Courier unlocked only after {took}s")
            self.log(f"{what}: Courier unlocked {took}s later")

    def probe(self, container: str, host: str, port: int) -> str:
        return self.sh(f"docker exec -i {container} python - {host} {port} < {PROBE}").strip()

    # The checks.

    def check1(self) -> None:
        compose = apps.deploy_yaml(apps.DEPLOY.read_text())
        self.datasets(apps.datasets(compose))
        self.nas.job(
            "app.create",
            {
                "app_name": apps.YAML_APP,
                "custom_app": True,
                "custom_compose_config_string": compose,
            },
        )
        self.log("installed DEPLOY.md §4.2's YAML as written, as the custom app moolakata")
        self.ipv6_off(apps.YAML_APP)
        self.beside(Server(YAML_PORT), apps.YAML_APP, "1-yaml-paired-beside")

    def check3(self) -> None:
        s, c = containers(apps.YAML_APP)
        server = Server(YAML_PORT)
        before = {t: self.probe(s, *t) for t in (("1.1.1.1", 443), ("10.0.2.2", 38443))}
        self.log(f"before the rule, the server reaches: {before}")
        self.sh(f"iptables -I DOCKER-USER {RULE}")
        try:
            got = {
                "internet": self.probe(s, "1.1.1.1", 443),
                "the LAN, off the NAS": self.probe(s, "10.0.2.2", 38443),
                "Courier by name": self.probe(s, "courier", 37376),
                "Courier's own way out": self.probe(c, "1.1.1.1", 443),
            }
            self.log(f"with the rule: {got}")
            if not got["internet"].startswith("refused") or not got[
                "the LAN, off the NAS"
            ].startswith("refused"):
                raise Failed(f"the server still reaches out past the rule: {got}")
            if got["Courier by name"] != "connected" or got["Courier's own way out"] != "connected":
                raise Failed(f"the rule cut Courier off: {got}")
            if server.health() != "ok":
                raise Failed("the page stopped answering under the rule")
            self.log("waiting 65s for the server's status call to Courier under the rule")
            time.sleep(65)
            calls = self.sh(
                f"docker logs --since 70s {c} 2>&1 | grep -c 'POST /courier/status: 200'",
                ok=False,
            ).strip()
            if calls in ("", "0"):
                raise Failed("no status call reached Courier under the rule")
            self.log(f"the server's status calls reached Courier under the rule ({calls})")
        finally:
            self.sh(
                f"while iptables -D DOCKER-USER {RULE} 2>/dev/null; do :; done; "
                "iptables -S DOCKER-USER",
                ok=False,
            )
            self.log("the rule removed")
        v6 = self.sh(f"docker exec {s} cat /proc/net/if_inet6").split()
        if [a for a in v6[::6] if a != "00000000000000000000000000000001"]:
            raise Failed(f"the server has an IPv6 address other than ::1: {v6}")
        out = self.probe(s, "fec0::2", 22)
        if out == "connected":
            raise Failed("the server reaches the LAN over IPv6")
        self.log(f"the server has no IPv6 address but ::1, and IPv6 out: {out}")

    def check5(self) -> None:
        _, c = containers(apps.YAML_APP)
        server = Server(YAML_PORT)
        server.unpair()
        self.sh(f"docker stop -t 10 {c}")
        server.pair()
        took, v = server.wait_courier(
            lambda v: v.get("lastFailure") == "unreachable",
            90,
            "Settings › Courier saying unreachable",
        )
        self.log(
            f"Courier stopped: Settings › Courier says unreachable after {took:.0f}s: {summary(v)}"
        )
        self.browser.settings(server, self.shots / "5-courier-unreachable.png")
        self.sh(f"docker start {c}")
        took, _ = server.wait_courier(paired("folder"), 120, "paired once Courier is back")
        self.log(f"Courier started again: paired after {took:.0f}s")

    def check2(self) -> None:
        app_dir = self.render()
        tgz = self.lab.dir / "catalog-train.tgz"
        tgz.write_bytes(apps.train_entry(app_dir))
        self.nas.upload(tgz, "/mnt/tank/.mk-train.tgz")
        # The app's lines merged into the catalog's catalog.json, which the NAS lists apps from.
        merge = (
            "import json, sys; p, o = sys.argv[1], json.load(open(sys.argv[2])); "
            'c = json.load(open(p)); c["community"].update(o["community"]); '
            'json.dump(c, open(p, "w"))'
        )
        self.sh(
            "set -e; C=/mnt/.ix-apps/truenas_catalog; rm -rf /tmp/mk-train; mkdir /tmp/mk-train; "
            "tar -xzf /mnt/tank/.mk-train.tgz -C /tmp/mk-train; "
            "rm -rf $C/trains/community/moolakata; "
            "cp -r /tmp/mk-train/trains/community/moolakata $C/trains/community/; "
            f"python3 -c {shlex.quote(merge)} $C/catalog.json /tmp/mk-train/ours.json"
        )
        self.nas.call("catalog.apps", {"cache": False})
        self.log("placed the rendered app in the NAS's catalog")
        for mode, project in apps.CATALOG_APPS.items():
            self.nas.job(
                "app.create",
                {
                    "app_name": project,
                    "catalog_app": "moolakata",
                    "train": "community",
                    "version": "latest",
                    "values": apps.catalog_values(mode == "hostnet"),
                },
            )
            self.log(f"installed the catalog app, {mode}, as {project}")
            _s, c = containers(project)
            perms = self.sh(
                f"docker logs ix-{project}-permissions-1 2>&1 | grep -A6 -- '- pairing -'"
            )
            final = [line for line in perms.splitlines() if "Final:" in line]
            if not final or "[10001:10001]" not in final[0]:
                raise Failed(
                    f"the permissions step did not leave the shared volume to 10001: {perms}"
                )
            self.log("its permissions step leaves the shared volume to uid 10001")
            if mode == "hostnet":
                listen = self.sh(f"docker logs {c} 2>&1 | grep -m1 'listening on'")
                outside = self.sh(f"python3 - 10.0.2.15 37376 < {PROBE}").strip()
                if "127.0.0.1:37376" not in listen or outside == "connected":
                    raise Failed(
                        f"Courier on the host's network is reached from outside: {listen} {outside}"
                    )
                self.log("Courier listens on the NAS's loopback alone")
            else:
                self.ipv6_off(project)
            self.beside(Server(CATALOG_PORT), project, f"2-catalog-{mode}-paired-beside")
            self.nas.job("app.delete", project, {"remove_images": False, "remove_ix_volumes": True})

    def render(self) -> Path:
        """The catalog app rendered by TrueNAS's own current tools, in a checkout of their catalog
        (the one publish/truenas/check.sh keeps), with their metadata step, both network cases."""
        catalog = Path(os.environ.get("TRUENAS_APPS") or paths.WEB / ".dev" / "truenas-apps")
        git = ("git", "-C", str(catalog))
        if (catalog / ".git").is_dir():
            run(*git, "fetch", "-q", "--depth", "1", "origin", "master")
            run(*git, "checkout", "-q", "--force", "--detach", "FETCH_HEAD")
            run(*git, "clean", "-q", "-fdx", "ix-dev/community")
        else:
            catalog.parent.mkdir(parents=True, exist_ok=True)
            run("git", "clone", "-q", "--depth", "1", "https://github.com/truenas/apps.git",
                str(catalog))  # fmt: skip
        head = run(*git, "log", "-1", "--format=%h %cs")
        app_dir = catalog / "ix-dev" / "community" / "moolakata"
        shutil.rmtree(app_dir, ignore_errors=True)
        shutil.copytree(apps.CATALOG_APP, app_dir)
        for case in ("basic", "hostnet"):
            # TrueNAS's own renderer, as check.sh runs it, with this environment's PyYAML.
            out = proc(sys.executable, ".github/scripts/ci.py", "--app", "moolakata",
                       "--train", "community", "--test-file", f"{case}-values.yaml",
                       "--render-only=true", cwd=catalog)  # fmt: skip
            (self.dir / f"render-{case}.log").write_text(out.stdout + out.stderr)
            if out.returncode:
                raise Failed(
                    f"TrueNAS's tools refused the {case} case: {(out.stdout + out.stderr)[-1500:]}"
                )
        changed = [
            f
            for f in ("app.yaml", "item.yaml", "questions.yaml", "ix_values.yaml")
            if (apps.CATALOG_APP / f).read_bytes() != (app_dir / f).read_bytes()
        ]
        self.log(
            f"TrueNAS's tools (catalog {head}) rendered both cases with their metadata step"
            + (f"; they changed {', '.join(changed)}" if changed else ", changing nothing")
        )
        return app_dir

    def check4(self) -> None:
        compose = apps.apart_yaml(apps.DEPLOY.read_text())
        self.datasets(apps.datasets(compose))
        self.nas.job(
            "app.create",
            {
                "app_name": apps.APART_APP,
                "custom_app": True,
                "custom_compose_config_string": compose,
            },
        )
        # DEPLOY.md §9.2's YAML as written, the NAS's addresses in its names (S19.3.1).
        self.nas.job(
            "app.create",
            {
                "app_name": apps.COURIER_APP,
                "custom_app": True,
                "custom_compose_config_string": apps.courier_yaml(
                    apps.DEPLOY.read_text(), "10.0.2.15,127.0.0.1"
                ),
            },
        )
        self.sh(
            f"for i in $(seq 1 30); do docker exec {APART_COURIER} moolakata-courier status "
            ">/dev/null 2>&1 && break; sleep 1; done"
        )
        start = self.sh(f"docker logs {APART_COURIER} 2>&1 | grep -m1 'locked until'")
        self.log(f"Courier on its own, its port {COURIER_PORT} published: {start.strip()}")
        served = served_names("127.0.0.1", COURIER_PORT)
        if not {"10.0.2.15", "127.0.0.1"} <= set(served):
            raise Failed(f"Courier's certificate names {served}, not the NAS's addresses")
        self.log(f"Courier's certificate names {', '.join(served)}")
        server = Server(APART_PORT)
        server.welcome()
        self.log("the server with no Courier beside it: welcome done")
        fp = self.browser.pair_apart(
            server,
            f"https://127.0.0.1:{COURIER_PORT}/",
            f"https://10.0.2.15:{COURIER_PORT}",
            self.shots,
            self.log,
        )
        _took, v = server.wait_courier(paired("page"), 60, "paired on Courier's page and confirmed")
        status = self.sh(f"docker exec {APART_COURIER} moolakata-courier status")
        if fp not in status or "paired, unlocked" not in status:
            raise Failed(f"Courier's own status after Confirm: {status}")
        self.log(f"confirmed: paired and unlocked on both sides, fingerprint {fp}: {summary(v)}")

    def run(self, tarball: Path) -> bool:
        self.log(f"evidence in {self.dir}")
        self.nas = Nas.wait(120)
        self.prepare(tarball)
        self.browser = Browser()
        wanted = self.only or set(CHECKS)
        if wanted & {3, 5}:
            wanted.add(1)
        try:
            for n in ORDER:
                if n not in wanted:
                    continue
                self.log(f"== check {n}: {CHECKS[n]}")
                t0 = time.monotonic()
                try:
                    getattr(self, f"check{n}")()
                    ok, why = True, ""
                except (
                    Failed,
                    AssertionError,
                    RpcError,
                    RuntimeError,
                    OSError,
                    subprocess.CalledProcessError,
                ) as e:
                    ok, why = False, str(e)
                    self.log(f"FAILED: {why}")
                    self.logfile.write(traceback.format_exc())
                    if n == 1:
                        wanted -= {3, 5}
                        self.log("checks 3 and 5 need check 1's install: skipped")
                self.results.append(
                    {
                        "check": n,
                        "title": CHECKS[n],
                        "ok": ok,
                        "why": why,
                        "seconds": round(time.monotonic() - t0),
                    }
                )
                self.log(f"   check {n}: {'passed' if ok else 'FAILED'}")
        finally:
            self.browser.close()
            self.nas.close()
        if self.browser.errors:
            self.log(f"page errors: {self.browser.errors}")
        (self.dir / "summary.json").write_text(
            json.dumps(
                {
                    "commit": head_commit(),
                    "results": self.results,
                    "pageErrors": self.browser.errors,
                },
                indent=1,
            )
        )
        passed = all(r["ok"] for r in self.results) and not self.browser.errors
        self.log(f"{'all checks passed' if passed else 'FAILED'}: {self.dir}")
        return passed


def served_names(host: str, port: int) -> list[str]:
    """The names the certificate served at host:port carries (S19.3.1)."""
    import ssl

    from cryptography import x509

    pem = ssl.get_server_certificate((host, port), timeout=10)
    cert = x509.load_pem_x509_certificate(pem.encode())
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return sorted(str(getattr(n, "value", n)) for n in san)


def head_commit() -> str:
    return run("git", "-C", str(paths.ROOT), "rev-parse", "HEAD", check=False)
