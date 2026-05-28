FROM devopsartifact.jio.com/docker-virtual-all/cturra/ntp:latest

# Install openssl to generate self-signed certificates
RUN apk add --no-cache openssl

# Create a directory for the NTS certificates and generate a self-signed cert
RUN mkdir -p /etc/chrony/certs && \
    openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout /etc/chrony/certs/nts-server.key \
    -out /etc/chrony/certs/nts-server.crt \
    -subj "/C=IN/ST=MH/L=Mumbai/O=NTP/OU=NTS/CN=ntpsec-server" \
    -addext "subjectAltName = IP:2405:200:8a4:2302:ffff:ffff:ffff:a507,DNS:ntpsec-server,DNS:localhost" && \
    chown -R chrony:chrony /etc/chrony/certs

# The default entrypoint /opt/startup.sh will be executed by the base image
