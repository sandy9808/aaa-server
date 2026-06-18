# FreeRADIUS with rlm_kafka (https://github.com/thebinary/rlm_kafka)
# Build: docker build -t freeradius-kafka freeradius/
# Push to devopsartifact.jio.com and set values.freeradius.image.repository

FROM devopsartifact.jio.com/docker-virtual-all/debian:bookworm-slim AS builder

ARG FR_VERSION=3.2.4
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git wget ca-certificates \
    libssl-dev libtalloc-dev libpcre2-dev libkrb5-dev \
    librdkafka-dev && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN wget -q "https://github.com/FreeRADIUS/freeradius-server/archive/refs/tags/release_${FR_VERSION}.tar.gz" \
    && tar xzf "release_${FR_VERSION}.tar.gz"

COPY rlm_kafka /src/freeradius-server-release_${FR_VERSION}/src/modules/rlm_kafka

WORKDIR /src/freeradius-server-release_${FR_VERSION}
RUN ./configure --with-modules=rlm_kafka \
    && make -j"$(nproc)" -C src/modules/rlm_kafka

FROM devopsartifact.jio.com/docker-virtual-all/freeradius/freeradius-server:latest

USER root
RUN apt-get update && apt-get install -y --no-install-recommends librdkafka1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /src/freeradius-server-release_3.2.4/build/lib/.libs/rlm_kafka.so /usr/lib/freeradius/
COPY rlm_kafka/raddb/mods-available/kafka /etc/freeradius/mods-available/kafka
COPY rlm_kafka/raddb/mods-config/kafka /etc/freeradius/mods-config/kafka

RUN ln -sf /etc/freeradius/mods-available/kafka /etc/freeradius/mods-enabled/kafka

USER freerad