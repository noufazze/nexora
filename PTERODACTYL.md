# Optional infrastructure integration

Nexora is designed to work in standalone mode without Pterodactyl. The integration is intended for a trusted, operator-controlled development environment, not a public hosting service.

## Client API (existing servers)

Configure these settings in a private `.env`:

| Variable | Purpose |
| --- | --- |
| `PTERO_URL` | Panel origin, without a path. HTTPS is required outside loopback. |
| `PTERO_CLIENT_KEY` | Client API credential for an account authorized to access the selected servers. |
| `PTERO_OWNER` | Account email; for explicitly selected servers, this must match the Nexora administrator. |
| `PTERO_SERVERS` | Comma-separated eight-character server identifiers (up to five; may be blank for provisioning-only use). |
| `PTERO_WINGS_ORIGIN` | Optional exact Wings WebSocket origin used by the console connection (WSS outside loopback). |

Keep these values on the backend. Do not publish them or expose the service account's credentials to users. The Nexora administrator must be created separately via `manage.py create-admin`.

## Application API (provisioning)

This is optional and disabled without `PTERO_APPLICATION_KEY`. It uses the existing Pterodactyl installation; Nexora does not install the Panel, Wings, Docker or eggs.

- Set `PTERO_APPLICATION_KEY` to an appropriately scoped Application API credential.
- Set `PTERO_NODE_ID` to the configured node. The node needs sufficient RAM, disk and free allocations.
- `PTERO_OWNER` must identify the configured service account in Pterodactyl. New containers are assigned to that account.
- Set `PTERO_PUBLIC_HOST` only if an operator needs to override the displayed game-server hostname.
- Specify real, installed egg profiles in `NEXORA_EGG_PROFILES`. The catalog will advertise only configured versions with a compatible Java image.

An egg profile is a JSON object keyed by core name. The following is a **structural example**, not a ready-to-use configuration. The egg ID, environment variables, startup command and image must be adapted to the corresponding installed egg.

```json
{
  "Paper": {
    "egg": 1,
    "version_variable": "MINECRAFT_VERSION",
    "versions": ["1.21.4"],
    "images": {
      "21": "ghcr.io/pterodactyl/yolks:java_21"
    },
    "startup": "java -Xms128M -Xmx{{SERVER_MEMORY}}M -jar {{SERVER_JARFILE}}",
    "environment": {
      "SERVER_JARFILE": "server.jar",
      "BUILD_NUMBER": "latest"
    }
  }
}
```

Place the JSON on one line in the actual `.env`. The release catalog can query upstream version metadata for configured cores, with configured version lists as fallback. Installation scripts belong to the installed eggs; their download endpoints and runtime dependencies need network access from the node/container. Not every core or version has been integration-tested.

Provisioning uses resource and allocation checks and a stable external order ID. On real server creation, installation and the explicit Minecraft EULA confirmation are part of the server lifecycle. Do not accept the EULA on someone else's behalf or bypass it. File operations, backup creation/restore and add-on installation depend on upstream permissions and server state.

The optional Windows/VirtualBox port-forward helper is disabled by default (`NEXORA_AUTO_PORTS=0`). Avoid exposing game ports or management services unintentionally.

## Existing local Paper instance

This alternative adapter is administrator-only and manages one existing Paper installation rather than provisioning new instances. It requires:

- `NEXORA_MC_DIR`: directory containing your own `paper.jar`, `eula.txt` and `server.properties`.
- `NEXORA_JAVA`: full path to a compatible Java executable.
- `NEXORA_MC_OWNER`: matching Nexora administrator email.

The operator must explicitly accept the Minecraft EULA and configure `server-ip=127.0.0.1`, `server-port=25565`, `online-mode=true` and `enable-rcon=false`. No game binaries or worlds are distributed with Nexora.

## Private Telegram Mini App

The mobile web layout works without a Telegram connection. The optional signed Mini App auth is enabled only with a configured HTTPS origin and allowlisted linked Telegram ID:

- `NEXORA_MINIAPP_ORIGIN`: HTTPS origin without a path.
- `NEXORA_TEST_TG_ID`: a single authorized test account's Telegram ID.
- `BOT_TOKEN` and `BOT_USERNAME`: private bot configuration.

`run_miniapp.py` runs the local listener on port 8000 and a restricted loopback listener on port 8001, intended to sit behind a trusted HTTPS reverse proxy with the configured origin. It shares the same application and database. Do not expose the local listener or use this harness for a public deployment. The public-facing harness restricts administration and regular authentication routes and checks the allowed Telegram account.

## Limitations

- Single-node allocation, shared infrastructure service account, and no independent per-customer SFTP credentials.
- A real billing provider is not integrated.
- Backup and schedule capabilities depend on the configured Pterodactyl instance.
- End-to-end installation, actual Wings connectivity and Telegram connectivity must be tested by the operator; the included suite uses mocked integrations.
