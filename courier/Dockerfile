# syntax=docker/dockerfile:1
# MoolaKata Courier's image (requirements S19.1, S19.10.1), published as
# ghcr.io/mojokata/moolakata-courier (S17.8.2). To build it yourself, from the repository's root:
#   docker buildx build -f courier/Dockerfile -t ghcr.io/mojokata/moolakata-courier:$(cat web/VERSION) --load .
# Another architecture: add --platform linux/arm64 (or amd64), which runs under QEMU.

ARG PYTHON=python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85

FROM ${PYTHON} AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/courier
COPY courier/requirements.txt ./
# Only the pinned, hashed wheels (S19.1.2); the package itself is copied as it is, with no
# build step, so nothing unpinned is fetched.
RUN python -m venv venv && venv/bin/pip install --no-cache-dir --require-hashes -r requirements.txt
COPY courier/moolakata_courier moolakata_courier
# The one message file of the server, Courier, the Connector and the browser (S17.3.11), which
# texts.py finds in the folder above its package.
COPY messages/messages.json messages/
RUN printf '#!/bin/sh\nexec /opt/courier/venv/bin/python -m moolakata_courier.main "$@"\n' \
      > venv/bin/moolakata-courier && chmod 0755 venv/bin/moolakata-courier

FROM ${PYTHON}
# /var/lib/moolakata-pairing: the folder it shares with the server beside it (S19.5.2), the
# server's (uid 10001) to write, as the server's image has it: a new volume mounted there takes
# its owner from whichever of the two starts first.
RUN groupadd --gid 10003 courier \
    && useradd --uid 10003 --gid 10003 --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin courier \
    && install -d -o 10003 -g 10003 -m 0700 /var/lib/moolakata-courier /run/moolakata-courier \
    && install -d -o 10001 -g 10001 -m 0755 /var/lib/moolakata-pairing
COPY --from=build /opt/courier /opt/courier
ENV PATH=/opt/courier/venv/bin:$PATH \
    PYTHONPATH=/opt/courier \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
LABEL org.opencontainers.image.source="https://github.com/MojoKata/MoolaKata" \
      org.opencontainers.image.description="MoolaKata Courier: makes MoolaKata's calls to the internet"
USER 10003:10003
VOLUME ["/var/lib/moolakata-courier"]
# The server's calls (S19.3.2), its one listening port, on the courier network only: no
# compose file publishes it.
EXPOSE 37376
# Alive, locked or not: a locked Courier waits for the server's next call, it is not failing.
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s --retries=3 \
    CMD ["moolakata-courier", "status"]
ENTRYPOINT ["moolakata-courier"]
CMD ["serve"]
