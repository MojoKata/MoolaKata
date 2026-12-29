"""The TrueNAS lab (docs/test-plan.md, "The TrueNAS lab"): a TrueNAS Community Edition VM on this
machine, run by QEMU under KVM from a pinned image of Ubuntu's packages, on which `test` installs
the server and Courier the ways DEPLOY.md §4 and §9 and the catalog app (S17.8.3.1) do, from
images built from this checkout, and checks their pairing (S19.5.2), their unlock after a restart
(S19.4.2), DEPLOY.md §9.3's rule, a Courier installed on its own (S19.5.6) and what Settings ›
Courier says when it cannot reach Courier (S19.9).

    web/dev.sh truenas-lab up [--adopt DIR]   start the VM (installing TrueNAS and making its pool
                                              first, when new); --adopt moves a lab's disks here
    web/dev.sh truenas-lab install            install TrueNAS on new disks, unattended
    web/dev.sh truenas-lab setup              the pool `tank` and Apps on it
    web/dev.sh truenas-lab test [--only N,..] the five checks; evidence under runs/<time>/
    web/dev.sh truenas-lab status             the VM, its disks and what its API says
    web/dev.sh truenas-lab down [--wipe]      stop the VM; --wipe deletes its disks too

Everything it keeps is in web/.dev/truenas-lab/ (MK_TRUENAS_LAB names another folder): vm/ (the
disks, the QEMU monitor's and serial console's sockets), runs/ (each test's log, summary and
screenshots) and the images a test built. The ISO is the machine's shared copy, claimed through
coworker (docs/test-plan.md, "Shared ISOs"), never copied."""

import os
from dataclasses import dataclass
from pathlib import Path

from ... import paths

# The TrueNAS release DEPLOY.md was run on, and where coworker fetches it from when the machine has
# no copy (docs/test-plan.md, "Shared ISOs").
ISO = "TrueNAS-SCALE-25.10.7.iso"
ISO_URL = "https://download.sys.truenas.net/TrueNAS-SCALE-Goldeye/25.10.7/" + ISO
SHA_URL = ISO_URL + ".sha256"

CONTAINER = "mk-truenas"
# The VM's own admin, as the unattended install makes it: a lab's throwaway password, on a NAS
# only this machine's loopback reaches.
ADMIN = "truenas_admin"
ADMIN_PASSWORD = "mk-test-pass-1"  # noqa: S105 - the lab VM's admin, reached on loopback only

# The VM's size: TrueNAS asks 8 GB to run Apps; its boot disk and the pool's, thin qcow2 files.
MEMORY_MB = 8192
CPUS = 4
BOOT_GB = 20
TANK_GB = 24

# Ports on this machine's loopback, each forwarded to the VM's own: its web UI and API (443), the
# live ISO's installer (8080), and the apps the checks install. Nothing listens on another address.
API_PORT = 38443
INSTALLER_PORT = 38088
YAML_PORT = 37373  # the custom app from DEPLOY.md §4.2
CATALOG_PORT = 30373  # the catalog app's default web port
COURIER_PORT = 37376  # a Courier installed on its own (DEPLOY.md §9.2)
APART_PORT = 37383  # the server check 4 pairs that Courier with
FORWARDS = {API_PORT: 443, INSTALLER_PORT: 8080} | {
    p: p for p in (YAML_PORT, CATALOG_PORT, COURIER_PORT, APART_PORT)
}


@dataclass(frozen=True)
class Lab:
    """The lab's folder and what it keeps there."""

    dir: Path

    @property
    def vm(self) -> Path:
        return self.dir / "vm"

    @property
    def runs(self) -> Path:
        return self.dir / "runs"

    @property
    def disks(self) -> tuple[Path, Path]:
        return self.vm / "boot.qcow2", self.vm / "tank.qcow2"

    @property
    def installed(self) -> Path:
        """Written once TrueNAS is on the boot disk, so `up` boots it rather than the ISO."""
        return self.vm / "installed"


def lab() -> Lab:
    return Lab(Path(os.environ.get("MK_TRUENAS_LAB") or paths.WEB / ".dev" / "truenas-lab"))
