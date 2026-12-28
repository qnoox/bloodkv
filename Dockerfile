# docker build -t bloodkv .                   builds from source
# docker build --target ready -t bloodkv .    takes build/bloodkv as it is
FROM debian:trixie-slim AS base
# libssl3 is only used with --tls-port.
RUN apt-get update -q && apt-get install -qy --no-install-recommends libssl3 && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 6379 --home-dir /data bloodkv && install -d -o bloodkv -m 700 /data
VOLUME /data
WORKDIR /data
USER bloodkv
EXPOSE 6379
# Other machines are only let in with a password: docker run ... bloodkv --requirepass secret
ENTRYPOINT ["bloodkv", "--bind", "0.0.0.0", "--dir", "/data"]
HEALTHCHECK --interval=10s --timeout=3s CMD bloodkv cli ping 2>&1 | grep -qE 'PONG|NOAUTH'

FROM base AS ready
COPY build/bloodkv /usr/local/bin/bloodkv

FROM debian:trixie-slim AS build
RUN apt-get update -q && apt-get install -qy --no-install-recommends clang lld make curl ca-certificates python3
WORKDIR /src
COPY workspace.blood ./
ADD https://raw.githubusercontent.com/anomalyco/blood/33adaffeea9df818beb72cb24057d21e2702e83a/tools/install/install.sh /tmp/install.sh
RUN sh /tmp/install.sh --version "$(sed -n 's/.*toolchain: "\(.*\)".*/\1/p' workspace.blood)"
COPY . .
RUN make

FROM base
COPY --from=build /src/build/bloodkv /usr/local/bin/bloodkv
