FROM python:3.11-slim

WORKDIR /app

# Install dependencies
RUN pip install --no-cache-dir flask psycopg2-binary pandas openpyxl reportlab apscheduler

# Copy dashboard files
COPY dashboard.html dashboard-server.py swagger.html swagger.yaml /app/

# Expose port
EXPOSE 8080

# Run the server (PORT and DEBUG env for flexibility)
# Debug on by default for dashboard (shows detailed errors).
# Re-reloader is OFF in the container (avoids fork + lost logs in k8s/OpenShift).
ENV PORT=8080
ENV HOST=::
ENV DEBUG=true
ENV FLASK_DEBUG=1
ENV FLASK_USE_RELOADER=0
CMD ["python", "dashboard-server.py"]