#!/usr/bin/env bash
set -euo pipefail

server_ip=${1:?Usage: bash prepare-env.sh PUBLIC_IPV4}
python3 -c 'import ipaddress, sys; ipaddress.IPv4Address(sys.argv[1])' "$server_ip"

if [[ -e .env ]]; then
  echo '.env already exists; refusing to replace server keys' >&2
  exit 1
fi

umask 077
corporate_key=$(openssl rand -hex 32)
control_key=$(openssl rand -hex 32)
printf 'DEMO_HOST=%s.sslip.io\nDEMO_STUB_CORPORATE_KEY=%s\nDEMO_STUB_CONTROL_KEY=%s\n' \
  "$server_ip" "$corporate_key" "$control_key" > .env
echo "Created .env for $server_ip.sslip.io"
