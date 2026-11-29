#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WINDOWS_HOST_IP="$(ip route show default | awk 'NR==1 {print $3}')"

if [[ -z "$WINDOWS_HOST_IP" ]]; then
    echo "Unable to discover Windows host IP."
    exit 1
fi

echo "Windows host IP: $WINDOWS_HOST_IP"

# Verify Ollama is reachable before configuring Kubernetes
curl --fail --silent --show-error \
    --connect-timeout 5 \
    "http://${WINDOWS_HOST_IP}:11434/api/tags" \
    > /dev/null

sudo k3s kubectl apply -f "$SCRIPT_DIR/service.yaml"

cat <<EOF | sudo k3s kubectl apply -f -
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: ollama-external
  namespace: sourcely
  labels:
    kubernetes.io/service-name: ollama
    endpointslice.kubernetes.io/managed-by: sourcely-bootstrap
addressType: IPv4
ports:
  - name: http
    protocol: TCP
    port: 11434
endpoints:
  - addresses:
      - "${WINDOWS_HOST_IP}"
    conditions:
      ready: true
EOF

echo "Ollama endpoint configured successfully."