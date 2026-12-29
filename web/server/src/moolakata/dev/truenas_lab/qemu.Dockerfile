# The TrueNAS lab's QEMU (docs/test-plan.md, "The TrueNAS lab"): this machine has no QEMU of its
# own and no root to install one, so it runs from Ubuntu's packages in a container, with /dev/kvm.
# Ubuntu 24.04 by digest; its packages as the archive has them at the build. Built by
# `web/dev.sh truenas-lab up`, tagged by this file's hash, so a change here builds it again.
FROM ubuntu:24.04@sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      qemu-system-x86 qemu-utils ovmf socat \
 && rm -rf /var/lib/apt/lists/*
