# Network and firewall request: let the office reach the INFINITY API

*(Text to send to whoever administers the GPU server `192.168.10.121` and the network. Fill in the
bracketed parts.)*

## Why

The INFINITY API runs on the GPU server (port 8090). From the office network only SSH (port 22) answers; the
server's own firewall (`ufw`) is active and the API port is not allowed, so nobody without SSH access can use
the API, and the backend team cannot integrate with it. The API also cannot reach its database, so today it
depends on a developer keeping an SSH bridge open from a laptop.

## Requested changes

1. **Inbound, so people can use the API** (pick one):
   - **Recommended:** allow TCP **443** from `[office / backend-team subnets, e.g. 10.3.4.0/23]` to
     `192.168.10.121`, and install nginx as a TLS reverse proxy using `deploy/nginx/infinity-api.conf`
     (tokens are then encrypted on the network).
   - **Minimum (plain HTTP, closed office network only):** allow TCP **8090** from the same subnets.
     On the server: `sudo ufw allow from [10.3.4.0/23] to any port 8090 proto tcp comment 'INFINITY API'`
2. **Outbound, so the API does not depend on a laptop:** allow `192.168.10.121` to reach the SQL Server
   `192.168.50.62` on TCP **1433**. After this, `DATABASE_TARGET=database_server` replaces the laptop bridge.
3. **Optional:** allow `192.168.10.121` to reach GitLab `192.168.50.225` on TCP **80** so the server can pull
   releases itself.

## What must NOT be opened

- Not the Guard ports (50050-50053) and not Redis (6379) to the office network: they are internal to the server.
- Not the internet. The API handles banking data; it should be reachable from the office network only.

## How to verify afterwards

From any office laptop: `curl http://192.168.10.121:8090/healthz` (or `https://[name]/healthz`) returns
`{"status":"ok"}`, and `python -m scripts.demo_smoke_test --base-url http://192.168.10.121:8090`
passes (see `docs/deployment.md`).
