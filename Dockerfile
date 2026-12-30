# docker build -t bloodkv .                   builds from source
# docker build --target ready -t bloodkv .    takes build/linux-amd64/bloodkv, or linux-arm64, as it is
#
# The image holds the program, the C library, OpenSSL for TLS and backups to S3, and the authorities that sign certificates.
# There is no shell in it: `docker exec -it NAME bloodkv cli` gets you in.
FROM --platform=$BUILDPLATFORM debian:trixie-slim AS files
ARG TARGETARCH
RUN dpkg --add-architecture "$TARGETARCH" && apt-get update -q && apt-get install -qy --no-install-recommends ca-certificates
WORKDIR /packages
RUN for p in libc6 libssl3t64 zlib1g libzstd1; do apt-get download -q "$p:$TARGETARCH"; done && for p in *.deb; do dpkg-deb -x "$p" all; done
RUN set -eu; cd all; d=$(echo usr/lib/*-linux-gnu); mkdir -p "/out/$d" /out/etc/ssl/certs /out/usr/lib64; \
    for x in c m dl pthread resolv nss_dns nss_files ssl crypto z zstd; do cp -P "$d/lib$x.so."* "/out/$d/"; done; \
    cp -P "$d"/ld-linux-* "/out/$d/"; for l in usr/lib/ld-linux-* usr/lib64/ld-linux-*; do if [ -e "$l" ] || [ -h "$l" ]; then cp -P "$l" "/out/${l%/*}/"; fi; done; \
    ln -s usr/lib /out/lib; ln -s usr/lib64 /out/lib64; \
    cp /etc/ssl/certs/ca-certificates.crt /out/etc/ssl/certs/; \
    echo 'bloodkv:x:6379:6379::/data:' > /out/etc/passwd; echo 'bloodkv:x:6379:' > /out/etc/group; \
    for p in libc6 libssl3t64 zlib1g libzstd1; do install -D -m 644 "usr/share/doc/$p/copyright" "/out/usr/share/doc/$p/copyright"; done; \
    install -D -m 644 /usr/share/doc/ca-certificates/copyright /out/usr/share/doc/ca-certificates/copyright; \
    cp -a /usr/share/common-licenses /out/usr/share/; \
    install -d -o 6379 -g 6379 -m 700 /out/data

FROM scratch AS base
COPY --from=files /out /
COPY LICENSE NOTICE /usr/share/doc/bloodkv/
ENV PATH=/usr/local/bin SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
VOLUME /data
WORKDIR /data
USER bloodkv
EXPOSE 6379
# Other machines are only let in with a password: docker run ... bloodkv --requirepass secret
ENTRYPOINT ["bloodkv", "--bind", "0.0.0.0", "--dir", "/data"]
HEALTHCHECK --interval=10s --timeout=3s CMD ["bloodkv", "cli", "--alive"]

FROM base AS ready
ARG TARGETARCH
COPY build/linux-$TARGETARCH/bloodkv /usr/local/bin/bloodkv

FROM debian:trixie-slim AS build
RUN apt-get update -q && apt-get install -qy --no-install-recommends clang lld make curl ca-certificates python3 git
WORKDIR /src
COPY workspace.blood ./
ADD https://raw.githubusercontent.com/anomalyco/blood/33adaffeea9df818beb72cb24057d21e2702e83a/tools/install/install.sh /tmp/install.sh
RUN sh /tmp/install.sh --version "$(sed -n 's/.*toolchain: "\(.*\)".*/\1/p' workspace.blood)"
COPY . .
RUN make

FROM base
COPY --from=build /src/build/bloodkv /usr/local/bin/bloodkv
