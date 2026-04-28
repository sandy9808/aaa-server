#!/bin/bash
# ══════════════════════════════════════════════════════════════
# Register APISIX Stream Route for RADIUS Accounting UDP proxy
# Run this AFTER APISIX pods are healthy
# ══════════════════════════════════════════════════════════════

APISIX_ADMIN="http://apisix-gateway.radius-system.svc.cluster.local:9180"
API_KEY="radius-admin-key-2024"

echo "=== Registering APISIX Upstream (FreeRADIUS pool) ==="
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/upstreams/1" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "type": "roundrobin",
    "nodes": {
      "freeradius-acct.radius-system.svc.cluster.local:1813": 1
    },
    "retries": 2,
    "retry_timeout": 3,
    "scheme": "udp",
    "timeout": {
      "connect": 2,
      "send": 2,
      "read": 5
    },
    "checks": {
      "active": {
        "type": "udp",
        "timeout": 2,
        "healthy": {
          "interval": 5,
          "successes": 2
        },
        "unhealthy": {
          "interval": 3,
          "udp_failures": 3
        }
      }
    }
  }' | python3 -m json.tool

echo ""
echo "=== Registering APISIX Stream Route (UDP 1813 → FreeRADIUS) ==="
echo "    with radius-traffic-metrics plugin enabled"
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/stream_routes/1" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "server_port": 1813,
    "upstream_id": "1",
    "plugins": {
      "radius-traffic-metrics": {
        "window_seconds": 60,
        "scale_up_threshold": 170,
        "min_replicas": 3,
        "max_replicas": 10
      }
    }
  }' | python3 -m json.tool

echo ""
echo "=== Registering HTTP Route for /radius/metrics endpoint ==="
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/routes/radius-metrics" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "uri": "/radius/metrics",
    "plugins": {
      "radius-metrics-endpoint": {}
    }
  }' | python3 -m json.tool

echo ""
echo "=== Verifying routes ==="
curl -s "${APISIX_ADMIN}/apisix/admin/stream_routes" \
  -H "X-API-KEY: ${API_KEY}" | python3 -m json.tool

echo ""
echo "✅ APISIX routes registered:"
echo "   Stream: UDP/1813 → FreeRADIUS (with traffic metrics plugin)"
echo "   HTTP:   /radius/metrics → Prometheus-format metrics"
