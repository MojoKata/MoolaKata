# syntax=docker/dockerfile:1
# MoolaKata's image (requirements S17.8). Releases are published as ghcr.io/mojokata/moolakata
# (S17.8.2, built by .github/workflows/release.yml); to build it yourself, from the repository's root:
#   docker buildx build -f web/install/Dockerfile -t ghcr.io/mojokata/moolakata:$(cat web/VERSION) --load .
# Another architecture: add --platform linux/arm64 (or amd64), which runs under QEMU.

ARG PYTHON=python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85

FROM ${PYTHON} AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_PROJECT_ENVIRONMENT=/opt/moolakata/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
COPY web/install/build-requirements.txt /tmp/
RUN pip install --no-cache-dir --require-hashes -r /tmp/build-requirements.txt
WORKDIR /opt/moolakata
# Dependencies first, from the lock with its hashes, so a code change reuses this layer.
COPY web/VERSION web/
COPY web/server/pyproject.toml web/server/uv.lock web/server/
RUN cd web/server && uv sync --frozen --no-dev --no-install-project
COPY web/server/src web/server/src
# Dev mode's code stays out of the image: its seed users and their fixed password (S17.7).
RUN cd web/server && uv sync --frozen --no-dev && rm -rf src/moolakata/dev
# Courier's templates without their words (S19.7.3.4): the server checks every email it makes
# against them.
COPY courier/moolakata_courier/mail_schema.json courier/moolakata_courier/
# The one message file of the server, Courier, the Connector and the browser (S17.3.11).
COPY messages/messages.json messages/
COPY web/ui web/ui
RUN python3 web/ui/vendor/vendor.py extract \
    && rm -f web/ui/vendor/*.tgz \
    && rm -rf web/ui/tests web/ui/mockup
COPY docs/mockups/MoolaKata-mock.html docs/mockups/

# The bundle a linked server's worker runs (S17.10.2, S11.10.1): this release's wheel, every
# dependency's wheel for this architecture, pinned by the lock's hashes, and its pages, as the
# image serves them. Not part of the image; the release workflow takes it out with
#   docker buildx build -f web/install/Dockerfile --target bundle --output type=local,dest=DIR .
FROM build AS bundle-build
ARG TARGETARCH
# The commit it is built from, one of its build id's inputs (S17.10.2): the release workflow's
# checkout; empty for a build that names none, whose id is then its lock's and pages' alone.
ARG SOURCE_COMMIT=""
COPY web/install/bundle-build-requirements.txt /tmp/
# Its build backend by the hashes pinned for it, never whatever PyPI has newest.
RUN cd web/server \
    && uv build --wheel --out-dir /bundle/wheels \
       --build-constraints /tmp/bundle-build-requirements.txt --require-hashes \
    && uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /bundle/requirements.txt \
    && pip download --no-cache-dir --only-binary=:all: --no-deps --require-hashes \
       -r /bundle/requirements.txt -d /bundle/wheels \
    && cd /opt/moolakata \
    && /opt/moolakata/venv/bin/python -m moolakata.releases.bundle make /out "$(cat web/VERSION)" \
       "$TARGETARCH" /bundle/wheels /bundle/requirements.txt web/ui "$SOURCE_COMMIT" \
    && mkdir /build \
    && /opt/moolakata/venv/bin/python -m moolakata.releases.bundle build \
       "/out/moolakata-$(cat web/VERSION)-$TARGETARCH.bundle.tar" > /build/BUILD

FROM scratch AS bundle
COPY --from=bundle-build /out/ /

FROM ${PYTHON}
# /var/lib/moolakata-pairing: the folder it shares with the Courier beside it, where it leaves
# a pairing code (S19.5.2), readable by Courier's account; Courier's image has it the same.
RUN groupadd --gid 10001 moolakata \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin moolakata \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/moolakata /var/backups/moolakata \
    && install -d -o 10001 -g 10001 -m 0755 /var/lib/moolakata-pairing \
    && install -d -o 0 -g 0 -m 0755 /etc/moolakata
COPY --from=build /opt/moolakata /opt/moolakata
# Its own build id, the one its bundle's manifest names (S11.10.2, S17.10.2): the SHA-256 of
# its inputs, the same on every architecture, which a linked server matches the release that
# draws this server's copies by.
COPY --from=bundle-build /build/BUILD /opt/moolakata/web/BUILD
ENV PATH=/opt/moolakata/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
LABEL org.opencontainers.image.source="https://github.com/MojoKata/MoolaKata" \
      org.opencontainers.image.description="MoolaKata: a self-hosted personal finance server for a household"
USER 10001:10001
EXPOSE 37373
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["moolakata", "health"]
ENTRYPOINT ["moolakata"]
CMD ["serve"]
