"""What the lab installs, made from the repository's own files and nothing else: DEPLOY.md §4.2's
YAML as it is written (its images tagged on the NAS under the names it gives), the same YAML with
no Courier for the server a Courier installed on its own is paired with (S19.5.6), DEPLOY.md
§9.2's YAML for that Courier, the catalog app's form, and the catalog's train entry for the app
TrueNAS's tools rendered."""

import datetime as dt
import html
import io
import json
import re
import shutil
import tarfile
from pathlib import Path

import yaml

from ... import paths
from . import APART_PORT, CATALOG_PORT

DEPLOY = paths.ROOT / "docs" / "DEPLOY.md"
CATALOG_APP = paths.ROOT / "publish" / "truenas" / "moolakata"
YAML_APP = "moolakata"  # DEPLOY.md §4.2 names the custom app so
APART_APP = "mkapart"
COURIER_APP = "mkcourier"  # the Courier on its own, from DEPLOY.md §9.2's YAML
CATALOG_APPS = {"bridge": "mkcat", "hostnet": "mkhost"}
LAB_APPS = (YAML_APP, APART_APP, COURIER_APP, *CATALOG_APPS.values())


def deploy_yaml(text: str) -> str:
    """The custom app's YAML, as DEPLOY.md §4.2 gives it to paste."""
    section = text.split("### 4.2 Install the app", 1)[1]
    found = re.search(r"```yaml\n(.*?)```", section, re.S)
    if not found:
        raise ValueError("DEPLOY.md §4.2 holds no YAML block")
    return found.group(1)


def courier_yaml(text: str, names: str) -> str:
    """The YAML for a Courier on its own host, as DEPLOY.md §9.2 gives it to paste, with the
    addresses it is reached at in MOOLAKATA_COURIER_NAMES, the one change it asks for."""
    section = text.split("### 9.2 Pairing", 1)[1].split("\n### ", 1)[0]
    found = re.search(r"```yaml\n(.*?)```", section, re.S)
    if not found:
        raise ValueError("DEPLOY.md §9.2 holds no YAML block")
    d = yaml.safe_load(found.group(1))
    env = d["services"]["courier"]["environment"]
    if "MOOLAKATA_COURIER_NAMES" not in env:
        raise ValueError("DEPLOY.md §9.2's Courier names no MOOLAKATA_COURIER_NAMES")
    env["MOOLAKATA_COURIER_NAMES"] = names
    return yaml.safe_dump(d, sort_keys=False)


def images(compose: str) -> list[str]:
    """The images a compose file names, each once, in order."""
    out: list[str] = []
    for svc in yaml.safe_load(compose)["services"].values():
        if svc.get("image") and svc["image"] not in out:
            out.append(svc["image"])
    return out


def catalog_images(ix_values: str) -> list[str]:
    """The images the catalog app runs of MoolaKata's own: the server's and Courier's."""
    imgs = yaml.safe_load(ix_values)["images"]
    return [f"{imgs[k]['repository']}:{imgs[k]['tag']}" for k in ("image", "courier_image")]


def datasets(compose: str) -> list[str]:
    """The datasets a compose file's host paths need (DEPLOY.md §4.1), parents first."""
    out: list[str] = []
    for svc in yaml.safe_load(compose)["services"].values():
        for v in svc.get("volumes", []):
            src = v.split(":", 1)[0]
            if not src.startswith("/mnt/"):
                continue
            parts = src.removeprefix("/mnt/").split("/")
            for i in range(2, len(parts) + 1):
                name = "/".join(parts[:i])
                if name not in out:
                    out.append(name)
    return out


def apart_yaml(text: str, port: int = APART_PORT) -> str:
    """DEPLOY.md §4.2's YAML with no Courier: no Courier services, no folder shared with one, none
    of Courier's networks, the server's datasets under tank/mkapart and its page on `port`, its
    network
    beside the first app's (two apps' ranges may not overlap)."""
    d = yaml.safe_load(deploy_yaml(text))
    for name in [n for n in d["services"] if n.startswith("courier")]:
        d["services"].pop(name)
    d.pop("volumes", None)
    for name in [n for n in d["networks"] if n.startswith("courier")]:
        d["networks"].pop(name)
    m = d["services"]["moolakata"]
    m["volumes"] = [v for v in m["volumes"] if not v.startswith("courier-")]
    for name in [n for n in m["networks"] if n.startswith("courier")]:
        m["networks"].pop(name)
    m["ports"] = [f"{port}:37373"]
    out = yaml.safe_dump(d, sort_keys=False)
    out = out.replace("/mnt/tank/moolakata/", "/mnt/tank/mkapart/").replace(
        "172.30.37.", "172.30.47."
    )
    if "courier" in out:
        raise ValueError("the YAML for a Courier on its own still names Courier")
    return out


def catalog_values(host_network: bool, port: int = CATALOG_PORT) -> dict:
    """The catalog app's form, as an admin fills it in: its datasets made by TrueNAS (ix volumes),
    the NAS's addresses as the certificate's names."""

    def volume(name: str) -> dict:
        return {
            "type": "ix_volume",
            "ix_volume_config": {"dataset_name": name, "create_host_path": True},
        }

    return {
        "TZ": "America/Chicago",
        "moolakata": {"names": ["10.0.2.15", "127.0.0.1"]},
        "network": {
            "host_network": host_network,
            "certificate_id": None,
            "web_port": {"bind_mode": "published", "port_number": port},
        },
        "storage": {k: volume(k) for k in ("data", "backups", "courier")},
        "resources": {"limits": {"cpus": 2.0, "memory": 4096}},
    }


def train_entry(app_dir: Path, now: dt.datetime | None = None) -> bytes:
    """A catalog train's entry for one app, as TrueNAS's publish step lays it out (the app's version
    folder, its item.yaml and app_versions.json) and the catalog.json lines for it, packed as a
    gzip-compressed tar to unpack in the NAS's catalog (`trains/community/<app>/`, `ours.json`)."""
    meta = yaml.safe_load((app_dir / "app.yaml").read_text())
    item = yaml.safe_load((app_dir / "item.yaml").read_text())
    name, version = meta["name"], meta["version"]
    when = (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%d %H:%M:%S")
    readme = (app_dir / "README.md").read_text().strip().splitlines()
    readme_html = (
        f"<h1>{html.escape(readme[0].lstrip('# '))}</h1> "
        f"<p>{html.escape(' '.join(readme[1:]).strip())}</p>"
    )
    human = f"{meta['app_version']}_{version}"
    location = f"/mnt/.ix-apps/truenas_catalog/trains/community/{name}"
    entry = {
        "healthy": True, "supported": True, "healthy_error": None,
        "location": f"{location}/{version}", "last_update": when, "required_features": [],
        "human_version": human, "version": version, "app_metadata": meta,
        "schema": yaml.safe_load((app_dir / "questions.yaml").read_text()),
        "readme": readme_html, "changelog": None, "chart_metadata": meta,
    }  # fmt: skip
    catalog = {
        "community": {
            name: {
                "app_readme": readme_html, "categories": meta["categories"],
                "description": meta["description"], "healthy": True, "healthy_error": None,
                "home": meta["home"], "location": location, "latest_version": version,
                "latest_app_version": meta["app_version"], "latest_human_version": human,
                "last_update": when, "name": name, "recommended": False, "title": meta["title"],
                "maintainers": meta["maintainers"], "tags": item.get("tags", []),
                "screenshots": meta["screenshots"], "sources": meta["sources"],
                "icon_url": meta["icon"], "capabilities": meta["capabilities"],
                "run_as_context": meta["run_as_context"],
            }
        }
    }  # fmt: skip
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        skip = shutil.ignore_patterns("item.yaml", "rendered", "test_values")

        def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
            parts = Path(info.name).parts
            return None if parts and skip(str(app_dir), parts[-1:]) else info

        t.add(app_dir, arcname=f"trains/community/{name}/{version}", filter=keep)
        _add(t, f"trains/community/{name}/item.yaml", (app_dir / "item.yaml").read_bytes())
        _add(t, f"trains/community/{name}/app_versions.json", json.dumps({version: entry}).encode())
        _add(t, "ours.json", json.dumps(catalog).encode())
    return buf.getvalue()


def _add(t: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o644
    t.addfile(info, io.BytesIO(data))
