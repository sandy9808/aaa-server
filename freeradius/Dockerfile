# Self-contained FreeRADIUS 3.2.4 + rlm_kafka — one build tree, one runtime image.
# Do not layer rlm_kafka.so onto freeradius-server:latest (ABI magic-number mismatch).
#
# Build: ./scripts/build-freeradius-kafka.sh  (linux/amd64)
# Push:  docker push docker.io/sandy007x/freeradius-kafka:3.2.4-kafka
# Prod:  devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka:3.2.4-kafka

ARG REGISTRY=docker.io
ARG FR_TAG=release_3_2_4
ARG FR_DIR=freeradius-server-release_3_2_4
ARG IMAGE_TAG=3.2.4-kafka

FROM ${REGISTRY}/debian:bookworm-slim AS builder

ARG FR_TAG
ARG FR_DIR
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential wget ca-certificates \
    libssl-dev libtalloc-dev libpcre2-dev libkrb5-dev \
    librdkafka-dev && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN wget -q "https://github.com/FreeRADIUS/freeradius-server/archive/refs/tags/${FR_TAG}.tar.gz" \
    && tar xzf "${FR_TAG}.tar.gz"

COPY rlm_kafka /src/${FR_DIR}/src/modules/rlm_kafka

WORKDIR /src/${FR_DIR}
RUN ./configure --with-modules=rlm_kafka \
    --prefix=/usr \
    --libdir=/usr/lib/freeradius \
    --sysconfdir=/etc \
    --with-raddbdir=/etc/freeradius \
    --localstatedir=/var \
    && make -j"$(nproc)" \
    && make install

FROM ${REGISTRY}/debian:bookworm-slim

ARG IMAGE_TAG
LABEL org.opencontainers.image.title="freeradius-kafka" \
      org.opencontainers.image.version="${IMAGE_TAG}" \
      org.opencontainers.image.description="Self-contained FreeRADIUS 3.2.4 + rlm_kafka"

RUN apt-get update && apt-get install -y --no-install-recommends \
    libssl3 libtalloc2 libpcre2-8-0 libkrb5-3 librdkafka1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r freerad -g 101 \
    && useradd -r -M -s /usr/sbin/nologin -u 101 -g freerad freerad \
    && mkdir -p /var/log/freeradius /var/run/freeradius \
    && chown -R freerad:freerad /var/log/freeradius /var/run/freeradius

COPY --from=builder /usr/sbin/radiusd /usr/sbin/radiusd
COPY --from=builder /usr/lib/freeradius/ /usr/lib/freeradius/
COPY --from=builder /usr/share/freeradius/ /usr/share/freeradius/
COPY --from=builder /etc/freeradius/ /etc/freeradius/

COPY rlm_kafka/raddb/mods-available/kafka /etc/freeradius/mods-available/kafka
COPY rlm_kafka/raddb/mods-config/kafka /etc/freeradius/mods-config/kafka

RUN ln -sf /usr/sbin/radiusd /usr/sbin/freeradius \
    && ln -sf /etc/freeradius/mods-available/kafka /etc/freeradius/mods-enabled/kafka \
    && chown -R freerad:freerad /etc/freeradius \
    && freeradius -n radiusd -CX

USER freerad
EXPOSE 1812/udp 1813/udp
CMD ["freeradius", "-n", "radiusd", "-f", "-l", "stdout"]