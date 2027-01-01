# syntax=docker/dockerfile:1
# The MoolaKata Connector's image (requirements S18.10), published as
# ghcr.io/mojokata/moolakata-connector (S17.8.2). To build it yourself, from the repository's root:
#   docker buildx build -f connector/Dockerfile -t ghcr.io/mojokata/moolakata-connector:$(cat web/VERSION) --load .
# Another architecture: add --platform linux/arm64 (or amd64), which runs under QEMU.

ARG PYTHON=python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85

FROM ${PYTHON} AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/connector
COPY connector/requirements.txt ./
# Only the pinned, hashed wheels (S18.1.2); the package itself is copied as it is, with no
# build step, so nothing unpinned is fetched.
RUN python -m venv venv && venv/bin/pip install --no-cache-dir --require-hashes -r requirements.txt
COPY connector/moolakata_connector moolakata_connector
# The one message file of the server, Courier, the Connector and the browser (S17.3.11), which
# texts.py finds in the folder above its package.
COPY messages/messages.json messages/
RUN printf '#!/bin/sh\nexec /opt/connector/venv/bin/python -m moolakata_connector.main "$@"\n' \
      > venv/bin/moolakata-connector && chmod 0755 venv/bin/moolakata-connector

FROM ${PYTHON}
RUN groupadd --gid 10002 connector \
    && useradd --uid 10002 --gid 10002 --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin connector \
    && install -d -o 10002 -g 10002 -m 0700 /var/lib/moolakata-connector /run/moolakata-connector
COPY --from=build /opt/connector /opt/connector
ENV PATH=/opt/connector/venv/bin:$PATH \
    PYTHONPATH=/opt/connector \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
LABEL org.opencontainers.image.source="https://github.com/MojoKata/MoolaKata" \
      org.opencontainers.image.description="The MoolaKata Connector: keeps accounts current from their institutions"
USER 10002:10002
VOLUME ["/var/lib/moolakata-connector"]
# Its page (S18.11), its one listening port.
EXPOSE 37374
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s --retries=3 \
    CMD ["moolakata-connector", "status"]
ENTRYPOINT ["moolakata-connector"]
CMD ["serve"]
