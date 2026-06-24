FROM devopsartifact.jio.com/docker-virtual-all/python:3.11-slim

# Install system dependencies needed for psycopg2 (libpq)
RUN apt-get update -qq && \
    apt-get install -y -qq libpq5 && \
    rm -rf /var/lib/apt/lists/*

# Install python dependencies
RUN pip install --no-cache-dir kafka-python psycopg2-binary
