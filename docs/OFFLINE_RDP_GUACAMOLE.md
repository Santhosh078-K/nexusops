# Offline LAN Deployment: Apache Guacamole RDP Gateway & Encryption Keys

This guide covers deploying **Apache Guacamole (`guacamole/guacamole:1.5.5` + `guacamole/guacd:1.5.5`)** in an air-gapped or private LAN environment for NexusOps Windows Remote Desktop (RDP), along with **`CREDENTIAL_ENCRYPTION_KEY`** management and rotation.

> **Important Security Boundaries**
> - `guacd` listens only on the internal Docker bridge network (`nexusops_rdp_net:4822`) and is **never** exposed to the host or LAN.
> - `guacamole` binds to `127.0.0.1:8088` by default (avoiding conflicts with Zabbix on `8085` and Portainer on `8000/9443`). Expose it to LAN users only through a TLS-terminating reverse proxy (e.g., Nginx).
> - Never set weak defaults for `GUACAMOLE_JSON_SECRET_KEY` or `CREDENTIAL_ENCRYPTION_KEY`, and never commit `.env` or secret values to Git.

---

## 1. Generate Required Secrets

On the NexusOps control node:

```bash
# 1. Guacamole auth-json key: EXACTLY 32 hex characters (16 bytes for AES-128-CBC)
openssl rand -hex 16

# 2. Dedicated Fernet key for encrypted SSH / WinRM / RDP credentials at rest
cd nexusops/backend
.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Store these in `nexusops/backend/.env` (and pass `GUACAMOLE_JSON_SECRET_KEY` to Docker Compose):

```env
CREDENTIAL_ENCRYPTION_KEY=<generated-fernet-key>
GUACAMOLE_URL=http://127.0.0.1:8088/guacamole
GUACAMOLE_PUBLIC_URL=https://nexusops.lan/guacamole
GUACAMOLE_JSON_SECRET_KEY=<generated-32-hex-chars>
GUACAMOLE_VERIFY_TLS=true
GUACAMOLE_TIMEOUT_SECONDS=15
GUACAMOLE_TOKEN_TTL_SECONDS=3600
SFTP_MAX_UPLOAD_BYTES=104857600
# Optional comma-separated allowlist for SSH tunnel destinations (host or host:port)
SSH_TUNNEL_ALLOWED_TARGETS=
```

---

## 2. Offline Docker Image Transfer (Air-Gapped LAN)

On a machine **with** internet access:

```bash
docker pull guacamole/guacd:1.5.5
docker pull guacamole/guacamole:1.5.5
docker save -o guacamole-1.5.5-images.tar guacamole/guacd:1.5.5 guacamole/guacamole:1.5.5
```

Transfer `guacamole-1.5.5-images.tar` **and** `guacamole-auth-json-1.5.5.tar.gz` (from the official Apache Guacamole 1.5.5 release page) to the offline Ubuntu control node, verify their SHA-256 checksums, and prepare the explicit extension and properties files:

```bash
docker load -i guacamole-1.5.5-images.tar

# Extract guacamole-auth-json-1.5.5.jar into the mounted extensions directory
tar -xzf guacamole-auth-json-1.5.5.tar.gz
cp guacamole-auth-json-1.5.5/guacamole-auth-json-1.5.5.jar nexusops/guacamole/extensions/

# Configure guacamole.properties (never commit this file)
cp nexusops/guacamole/guacamole.properties.example nexusops/guacamole/guacamole.properties
# Edit nexusops/guacamole/guacamole.properties and set json-secret-key to match GUACAMOLE_JSON_SECRET_KEY

# Optional persistent directory for RDP file transfer (/drive/user-<id>)
mkdir -p nexusops/guacamole/drive
chown 1000:1000 nexusops/guacamole/drive
```

Start the gateway using Docker Compose:

```bash
cd nexusops
docker compose -f docker-compose.guacamole.yml up -d
```

Check health (the healthcheck verifies `guacamole-auth-json-1.5.5.jar`, `json-secret-key:` in `guacamole.properties`, and `/guacamole/` HTTP reachability):

```bash
docker compose -f docker-compose.guacamole.yml ps
curl -fsS http://127.0.0.1:8088/guacamole/ | head -n 5
```

> **Note:** Do **not** set `JSON_SECRET_KEY` in `docker-compose.guacamole.yml` when mounting `guacamole-auth-json-1.5.5.jar` into `./guacamole/extensions/`. The `guacamole/guacamole:1.5.5` entrypoint script (`start.sh`) copies `GUACAMOLE_HOME=/etc/guacamole` into `/home/guacamole/.guacamole` and then runs `ln -s /opt/guacamole/json/guacamole-auth-*.jar` if `JSON_SECRET_KEY` is set, which fails with `File exists`. Supplying `json-secret-key:` inside `guacamole.properties` loads the mounted extension cleanly. No SQL database setup is needed for Guacamole itself because NexusOps stores RDP/VNC profiles and session audit logs in SQLite.

---

## 3. Nginx Reverse Proxy (Same-Origin TLS + WebSocket + Iframe)

Serve NexusOps frontend, FastAPI backend, and Guacamole under the same HTTPS origin so browser iframes, WebSockets, and `X-Frame-Options` work securely:

```nginx
server {
    listen 443 ssl http2;
    server_name nexusops.lan;

    ssl_certificate     /etc/ssl/certs/nexusops.crt;
    ssl_certificate_key /etc/ssl/private/nexusops.key;

    # FastAPI backend REST & WebSocket terminal
    location /api/ {
        proxy_pass http://127.0.0.1:8001/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:8001/ws/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header Origin $http_origin;
    }

    # Apache Guacamole HTML5 RDP gateway (SAMEORIGIN allows embedding in NexusOps only)
    location /guacamole/ {
        proxy_pass http://127.0.0.1:8088/guacamole/;
        proxy_buffering off;
        proxy_http_version 1.1;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $http_connection;
        proxy_set_header Host $host;
        proxy_hide_header X-Frame-Options;
        add_header X-Frame-Options "SAMEORIGIN" always;
    }

    # NexusOps built frontend
    location / {
        root /var/www/nexusops/dist;
        try_files $uri /index.html;
        add_header X-Frame-Options "SAMEORIGIN" always;
    }
}
```

Ensure `CORS_ORIGINS` in `backend/.env` includes `https://nexusops.lan` so WebSocket `Origin` validation allows browser terminal sessions.

---

## 4. Windows Target Prerequisites (NLA & RDP)

NexusOps keeps **Network Level Authentication (`security=nla`)** enabled and **certificate verification (`ignore-cert=false`)** strict by default:

1. Enable Remote Desktop on the Windows PC (**System Properties → Remote → Allow remote connections** with **NLA required**).
2. Allow TCP port `3389` (or your custom `rdp_port`) on the Windows Firewall **only** from the NexusOps control node IP. Never disable Windows Firewall.
3. For trusted TLS RDP certificates, issue certificates from your internal CA and mount the CA root certificate into the `guacd` container trust store (or install it before starting `guacd`).
4. Note the distinction:
   - **WinRM (5985/5986)** is used for Ansible automation and PowerShell execution.
   - **RDP (3389)** is used for interactive desktop sessions via Guacamole.
   - A single Windows inventory host can support both.

### Optional: RDP File Transfer Drive Mapping
When `file_transfer_enabled` is enabled on an RDP profile, NexusOps passes `drive-path=/drive/user-<id>`. To persist and isolate transferred files inside `guacd`, mount a dedicated writable volume at `/drive` in `docker-compose.guacamole.yml` owned by the `guacd` container user.

### VNC Remote Desktop Support (Shared Guacamole Gateway)
VNC profiles (`TigerVNC`, `TightVNC`, `RealVNC`, `UltraVNC`, and compatible servers) reuse the same `guacamole` and `guacd` containers via `guacamole-auth-json` with `protocol: "vnc"`:
- Standard RFB password authentication is not strongly encrypted over untrusted networks. For non-isolated LAN segments, forward the VNC port over SSH to `127.0.0.1` and choose **SSH Tunnel (`ssh_tunnel`)** encryption mode (enforced to loopback destinations).
- Profiles set to **TLS Required (`tls_required`)** fail closed unless `GUACAMOLE_VNC_TLS_SUPPORTED=true` is explicitly verified on your deployed `guacd`/`libvncclient` build. NexusOps never silently downgrades to plaintext VNC.
- Optionally restrict VNC destinations with `VNC_ALLOWED_TARGETS` in `backend/.env` (comma-separated `host` or `host:port` list).

---

## 5. `CREDENTIAL_ENCRYPTION_KEY` Rotation & Recovery

NexusOps uses **`MultiFernet`** encryption (`backend/app/services/enterprise_service.py`):
- When `CREDENTIAL_ENCRYPTION_KEY` is set, all new secrets are encrypted using that dedicated Fernet key.
- Existing ciphertexts previously encrypted with the legacy `SECRET_KEY`-derived Fernet key continue to decrypt automatically.
- To migrate legacy ciphertexts onto the new key, call `rotate_secret_ciphertext(value)` from a maintenance script while backing up `nexusops.db` first.
- If `CREDENTIAL_ENCRYPTION_KEY` is lost, stored SSH/RDP/secret ciphertexts **cannot** be decrypted and NexusOps fails closed (`HTTP 500` with a clear error). Keep offline encrypted backups of both `.env` keys and `backend/data/nexusops.db`.

---

## 6. Known Limitations

- **Token revocation on disconnect:** Closing an active RDP tab in NexusOps marks the `RdpSession` record `closed` in SQLite, unmounts the iframe, and issues a best-effort `DELETE {GUACAMOLE_URL}/api/tokens/{token}` using an ephemeral in-memory map (raw tokens are never persisted in SQLite or logged). If the server restarts before disconnect, the token expires automatically at `GUACAMOLE_TOKEN_TTL_SECONDS`.
- **Browser vs. container URLs:** `GUACAMOLE_URL` is used server-side by FastAPI; `GUACAMOLE_PUBLIC_URL` must be reachable from the administrator's browser (never a Docker-only hostname like `http://guacamole:8080/guacamole`). The **Test Gateway** endpoint (`GET /api/rdp/gateway/health`) flags this automatically.
- **Unverified in offline dev environment:** Live `guacamole` + `guacd` containers and a live Windows RDP host were not running during development. Crypto (`guacamole-auth-json` AES-128-CBC + HMAC-SHA256), gateway health probing, token revocation, and `/api/tokens` request/response handling were verified via automated unit/mocked tests (`backend/tests/test_phase2_1_remote_access.py`).
