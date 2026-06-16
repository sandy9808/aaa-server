FROM devopsartifact.jio.com/docker-virtual-all/cturra/ntp:latest

# Install openssl to generate self-signed certificates
RUN apk add --no-cache openssl

# Create a directory for the NTS certificates (if needed)
RUN mkdir -p /etc/chrony/certs && \
    chown -R chrony:chrony /etc/chrony/certs

# The default entrypoint /opt/startup.sh will be executed by the base image
