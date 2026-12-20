# Apache Guacamole Extensions & Configuration Directory

This directory supplies the explicit extensions and properties mounted by `docker-compose.guacamole.yml`.

> **Note:** `guacamole/guacamole:1.5.5` also ships `/opt/guacamole/json/guacamole-auth-json-1.5.5.jar` internally, **however** this Compose stack explicitly mounts `./extensions/guacamole-auth-json-1.5.5.jar` and `./guacamole.properties` via `GUACAMOLE_HOME=/etc/guacamole`. Do **not** also set `JSON_SECRET_KEY` in `docker-compose.guacamole.yml` alongside the mounted JAR, or `start.sh` will exit with `ln: ... File exists`.

## Required Setup Before Starting `docker compose -f docker-compose.guacamole.yml up -d`

1. **Obtain `guacamole-auth-json-1.5.5.jar`:**
   - Download `guacamole-auth-json-1.5.5.tar.gz` from the official Apache Guacamole 1.5.5 release page (on an internet-connected host if your control node is air-gapped).
   - Verify the official SHA-256 checksum from Apache Downloads.
   - Extract `guacamole-auth-json-1.5.5.jar` and copy it to:
     ```text
     nexusops/guacamole/extensions/guacamole-auth-json-1.5.5.jar
     ```

2. **Create `nexusops/guacamole/guacamole.properties`:**
   ```bash
   cp guacamole/guacamole.properties.example guacamole/guacamole.properties
   ```
   Set `json-secret-key:` to the **exact same** 32-hex-character value configured as `GUACAMOLE_JSON_SECRET_KEY` in `backend/.env` (generate with `openssl rand -hex 16`).

3. **Create writable drive directory (optional RDP file transfer):**
   ```bash
   mkdir -p guacamole/drive
   chown 1000:1000 guacamole/drive
   ```

4. **Start & Verify:**
   ```bash
   GUACAMOLE_JSON_SECRET_KEY=<same-32-hex-chars> docker compose -f docker-compose.guacamole.yml up -d
   docker compose -f docker-compose.guacamole.yml ps
   ```

Full offline deployment and Nginx TLS reverse-proxy instructions live in [../docs/OFFLINE_RDP_GUACAMOLE.md](../docs/OFFLINE_RDP_GUACAMOLE.md).
