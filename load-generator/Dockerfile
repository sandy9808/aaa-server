# radclient load generator — PCAP-derived accounting lines baked in.
# Build: ./scripts/build-radius-load.sh
FROM freeradius/freeradius-server:latest

WORKDIR /opt/radius-load
COPY atp-42_23062022.radclient.txt run-load.sh ./
RUN chmod +x run-load.sh

# Long-running pod; trigger bursts via: kubectl exec deploy/radius-load -- /opt/radius-load/run-load.sh
CMD ["sleep", "infinity"]