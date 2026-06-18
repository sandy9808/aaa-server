# FreeRADIUS + rlm_kafka — source: freeradius/rlm_kafka/ (thebinary/rlm_kafka)
#
# Build: ./scripts/build-freeradius-kafka.sh  (linux/amd64)
# Push:  docker push docker.io/sandy007x/freeradius-kafka:3.2.4-kafka
# Pull in cluster via: devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka:3.2.4-kafka

ARG REGISTRY=devopsartifact.jio.com/docker-virtual-all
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
    && make -j"$(nproc)"

FROM ${REGISTRY}/freeradius/freeradius-server:latest

ARG FR_DIR
ARG IMAGE_TAG
LABEL org.opencontainers.image.title="freeradius-kafka" \
      org.opencontainers.image.version="${IMAGE_TAG}"

USER root
RUN apt-get update && apt-get install -y --no-install-recommends librdkafka1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /src/${FR_DIR}/build/lib/.libs/rlm_kafka.so /usr/lib/freeradius/
COPY rlm_kafka/raddb/mods-available/kafka /etc/freeradius/mods-available/kafka
COPY rlm_kafka/raddb/mods-config/kafka /etc/freeradius/mods-config/kafka

RUN ln -sf /etc/freeradius/mods-available/kafka /etc/freeradius/mods-enabled/kafka

USER freerad