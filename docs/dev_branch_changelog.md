# AAA Proxy Project - Development Branch Changelog

This document provides a detailed overview of the technical progress, structural changes, and features introduced in the `dev` branch. It is structured to help team members understand the architectural evolution of the project and prepare for technical cross-questioning.

## 1. Initial Architecture & Foundational Setup
* **Core Components:** Introduced Kubernetes (K8s) manifests for FreeRADIUS (AAA server), APISIX (API Gateway / Load Balancer), and Prometheus (Monitoring).
* **Custom APISIX Plugins:** Created custom Lua plugins (`radius-traffic-metrics.lua` and `radius-metrics-endpoint.lua`) to inspect UDP streams and expose RADIUS-specific traffic metrics.
* **TRex Integration:** Added initial TRex Python scripts (`radius_acct_500tps.py`, `trex_radius_runner.py`) and PCAP replays to simulate high-TPS (Transactions Per Second) RADIUS accounting traffic.

## 2. TRex RADIUS Load Generator Refinements
* **Packet & Layer Fixes:** Resolved packet mangling issues by updating TRex Field Engine byte offsets, removing Dot1Q double-tagging, and correcting the MAC/IPv6 alignments.
* **Realistic Traffic Diversity:** Rewrote the TRex runner to inject production-realistic packet diversity (multiple APNs, calling stations, and dynamic volume counters).
* **Kubernetes/OpenShift Compatibility:** Wrapped the TRex load generator in OpenShift-compatible K8s Job and Deployment manifests to run the load tests seamlessly inside the cluster.
* **Baremetal Alignment:** Transitioned TRex configurations to target real baremetal server configurations and cleaned up obsolete K8s runner manifests.

## 3. APISIX UDP Load Balancer Integration
* **UDP Load Balancing:** Created a dedicated configuration to handle stateless UDP RADIUS traffic using Apache APISIX.
* **Backend Registration:** Integrated a Redis-based backend registration mechanism to allow APISIX to dynamically discover and route to FreeRADIUS backend pods.
* **Scripts & Tooling:** Added deployment scripts, log collection utilities, and pre-warm scripts to ensure the Load Balancer handles immediate high-concurrency traffic without dropping packets.

## 4. Migration to Helm Chart (The `radius-apisix` Chart)
* **Helm Standardization:** Consolidated all standalone K8s manifests (APISIX, FreeRADIUS, Redis, MetalLB) into a unified, production-ready Helm chart located at `helm/radius-apisix`.
* **Namespace & MetalLB:** Standardized deployment to the `freeradius` namespace and configured MetalLB address pools for exposing the APISIX load balancer externally.
* **Autoscaling (HPA):** Introduced Horizontal Pod Autoscalers (HPA) for FreeRADIUS to automatically scale under heavy simulated load.
* **Cleanup:** Removed the obsolete `k8s/` and `apisix-lb/` directories to maintain a single source of truth within the Helm chart.

## 5. Analytics & Data Warehouse Pipeline
* **Kafka Integration:** Added Kafka into the Helm chart to act as a highly-available message broker. FreeRADIUS was configured to publish accounting events directly to Kafka topics.
* **Postgres Data Warehouse:** Deployed a PostgreSQL instance alongside a custom `warehouse-writer` service. The writer consumes the RADIUS accounting logs from Kafka and ingests them into Postgres for long-term analytics and correlation (Start/Interim/Stop CDRs).
* **Demo UI:** Developed a lightweight Python Flask server (`demo-server.py`) and a real-time web dashboard (`demo.html`, `Dockerfile.demo`) to visualize the Postgres data. The UI reports live metrics like Active Sessions, Complete CDRs, and Network Data Transferred.
* **Documentation:** Authored `DEMO_RUNBOOK.md` to guide users on running the live Data Warehouse demo.

## 6. Recent Optimizations & Fixes
* **Postgres PV Scaling:** Increased the PostgreSQL Persistent Volume Claim (PVC) size from 10Gi to 50Gi to accommodate prolonged load testing.
* **UI Clarifications:** Updated the Demo UI to accurately label the "34.7 GB" metric as "Network Data Transferred" (the sum of input/output octets on the network), clarifying that it does not represent the physical disk space consumed by Postgres.
* **Dashboard Redesign & Restructuring:** Rebranded the "Demo UI" to a professional "Data Warehouse Analytics Dashboard" and consolidated its files (along with the load generator and warehouse writer) neatly inside the Helm chart's `files/` directory. The load generator pod now runs in privileged mode to allow on-the-fly file edits.
* **Subscriber Reporting Analytics:** Added a dedicated "Subscriber Reports" tab to the Postgres Data Warehouse dashboard. Provides subscriber-based utilization (data volume, session duration, upload/download split) and access analytics (access events, APNs accessed, first/last access timestamps). New APIs: `/api/reports/subscribers`, `/api/reports/subscribers/summary`, and `/api/reports/subscribers/<subscriber_id>` for drill-down.

## 7. Exposed Services and APIs
The following services, ports, and APIs are exposed within the cluster as part of the `radius-apisix` Helm deployment:

* **Dashboard UI (`radius-apisix-dashboard-ui`)**:
  * **Port**: `8080` (TCP, Web Dashboard frontend and backend)
  * **APIs Exposed**: 
    * `/api/stats`: High-level aggregated statistics
    * `/api/events`: Raw RADIUS accounting events
    * `/api/sessions`: Correlated Charge Data Records (CDRs)
    * `/api/unique-apns`: Aggregated metrics grouped by APN
    * `/api/unique-calling`: Distinct calling stations (devices)
    * `/api/reports/subscribers`: Subscriber utilization &amp; access report (grouped by IMSI/device)
    * `/api/reports/subscribers/summary`: Aggregated subscriber report summary
    * `/api/reports/subscribers/<subscriber_id>`: Per-subscriber drill-down (sessions + access events)
* **APISIX API Gateway (`radius-apisix-gateway`)**:
  * **RADIUS Ingress Port**: `1813` (UDP, Main entry point for AAA proxy traffic)
  * **Metrics Port**: `9080` (TCP, Prometheus scraping endpoint)
* **PostgreSQL Data Warehouse (`radius-apisix-postgres`)**:
  * **Port**: `5432` (TCP, Relational Database)
* **Kafka Message Broker (`radius-apisix-kafka`)**:
  * **Port**: `9092` (TCP, Internal message streaming)
* **Prometheus Monitoring (`radius-apisix-prometheus`)**:
  * **Port**: `9090` (TCP, Metrics UI and scraping)
