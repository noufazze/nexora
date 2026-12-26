# Nexora

**A self-hosted Minecraft server management panel built with Python, FastAPI and vanilla JavaScript.**

![Version](https://img.shields.io/badge/version-0.1.0-818cf8)
![Python](https://img.shields.io/badge/Python-3.12-3776AB)
![License](https://img.shields.io/badge/license-MIT-green)

Nexora combines a responsive web dashboard, an HTTP and WebSocket API, a Telegram bot and an optional Pterodactyl integration. It was built as a software engineering portfolio project to explore the lifecycle of game servers: account management, resource selection, provisioning, monitoring, file operations and support.

The application runs locally without external services by default. The interface is currently in Russian; project documentation is in English.

## Features

| Area | Capabilities |
| --- | --- |
| Accounts | Email/password registration, session authentication, Telegram linking and role-based access |
| Server lifecycle | Plan and version selection, order creation, start/stop/restart, expiration and renewal records |
| Live updates | WebSocket connection, reconnect logic, HTTP polling fallback and console streaming |
| Files | Directory browsing, uploads, text editing, syntax highlighting, line numbers, creation, deletion, renaming, sorting and archive extraction |
| Pterodactyl | Client API adapter, Application API provisioning on a configured node, Wings console, resource checks and EULA consent |
| Backups and add-ons | Backup creation and restoration, automatic backup policy, schedule listing and compatible Modrinth add-on search |
| Administration | User and order overview, promo codes, support tickets and referral statistics |
| Mobile | Responsive navigation, optional Telegram bot and an allowlisted Telegram Mini App |

**Runtime scope:** the standalone provider stores virtual server records and sample metrics; it does not start Minecraft. A configured Pterodactyl connection can manage actual servers. The optional local Paper adapter manages one existing administrator-owned instance. Payments are disabled: all order totals are illustrative, and no payment gateway or money transfer is implemented.

## Screenshots

These are cropped captures of the real interface from earlier development builds. Browser chrome and unrelated desktop content have been excluded. The final release may differ slightly in labels or layout.

### Server overview

![Server status, resource metrics and actions](docs/screenshots/overview.png)

### Server console

![Server workspace and console](docs/screenshots/console.png)

### Resource catalog

![Plans and Minecraft version selection](docs/screenshots/catalog.png)

### File editor

![JSON editing with line numbers and syntax highlighting](docs/screenshots/editor.png)

## Architecture

```mermaid
flowchart LR
    Browser["Web dashboard / mobile browser"]
    Telegram["Telegram bot"]
    Mini["Telegram Mini App"]
    API["FastAPI application"]
    Auth["Authentication and access control"]
    DB[("SQLite")]
    Mock["Standalone virtual provider"]
    Paper["Optional local Paper process"]
    Ptero["Pterodactyl adapter"]
    Panel["Pterodactyl Panel API"]
    Wings["Wings"]
    Game["Minecraft containers"]
    Modrinth["Modrinth API"]

    Browser -->|HTTP + WebSocket| API
    Telegram -->|Local HTTP| API
    Telegram -->|Short-lived sessions and codes| DB
    Mini -->|HTTPS authentication and API| API
    API --> Auth
    Auth --> DB
    API --> DB
    API --> Mock
    API --> Paper
    API --> Ptero
    Ptero -->|Application / Client API| Panel
    Panel --> Wings
    Ptero -->|Console WebSocket| Wings
    Wings --> Game
    API -->|Compatible add-ons| Modrinth
```

The application layer validates access and maps a Nexora server ID to the corresponding provider. API keys and upstream console credentials remain in the backend. The local database stores accounts, sessions, orders, server records, EULA consents, backup policies and tickets. No database or external credentials are included in the repository.

## Technology stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic, HTTPX
- **Frontend:** HTML, CSS and vanilla JavaScript; responsive layout, WebSockets and Fetch API
- **Persistence:** SQLite with WAL and transaction helpers
- **Infrastructure:** optional Pterodactyl Panel, Wings and Minecraft containers
- **Telegram:** aiogram, optional signed Mini App authentication
- **Testing:** Python unittest, FastAPI TestClient, HTTPX mock transports and Node.js assertions

## Quick start

Python 3.12 is recommended. No Docker, Java, API keys, bot token or Pterodactyl installation is necessary for the default standalone mode.

### Windows (PowerShell)

Open PowerShell inside the repository directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe run.py
```

### Linux / macOS

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python run.py
```

Open <http://127.0.0.1:8000> in your browser. Register a local account, select a plan in the catalog, create an order, then confirm creation without payment. Open the server workspace to exercise its virtual lifecycle.

The database is created automatically under `data/` on the first launch. To use a different database location, set `NEXORA_DB` in the local environment or in `.env`. Stop the application with Ctrl+C.

The local OpenAPI documentation is available at <http://127.0.0.1:8000/docs>.

### Local administrator

Run the following in a second terminal using the same environment and configuration:

```bash
python manage.py create-admin
```

Enter your own email and a password of at least 10 characters when prompted. Use a new account and sign in through the web interface. There are no built-in credentials.

## Optional integrations

### Telegram bot

Install the optional requirements and configure `BOT_TOKEN` and `BOT_USERNAME` in your private `.env`. With the web backend running, execute:

```bash
python -m pip install -r requirements-bot.txt
python bot.py
```

Open your own bot, send `/start`, and follow the account linking flow. The bot and backend must use the same SQLite database. The bot communicates with the local HTTP API.

The Mini App shares the web frontend and validates signed Telegram initialization data. It is disabled by default and designed for private, allowlisted testing. It requires a correctly configured HTTPS origin, a linked account and a test Telegram user ID. See [integration notes](PTERODACTYL.md) for configuration constraints.

### Real Minecraft servers

See [Pterodactyl integration](PTERODACTYL.md) for the available adapters and configuration. Keep standalone mode for evaluating the UI safely without infrastructure credentials. Real server provisioning requires a separately configured node, server owner, API keys, egg definitions, version variables, Java images and free allocations.

## Repository layout

```text
nexora/
├── app/                  # FastAPI, persistence, auth, providers and integrations
│   ├── main.py           # Routes, lifecycle orchestration and WebSocket API
│   ├── account_routes.py # Accounts, referrals, support and administration
│   ├── db.py             # SQLite schema and transactions
│   ├── auth.py           # Password hashing, sessions and verification codes
│   ├── provider.py       # Standalone virtual provider
│   ├── local_provider.py # Optional local Paper adapter
│   ├── ptero_provider.py # Pterodactyl Client API and Wings
│   ├── provision.py     # Pterodactyl Application API provisioning
│   ├── catalog.py       # Version catalog and Java selection
│   ├── extras.py        # Backup policies and add-on operations
│   └── miniapp.py       # Telegram Mini App authentication
├── web/                  # Desktop and mobile frontend
├── tests/                # Backend and frontend regression tests
├── docs/screenshots/     # Interface captures
├── .github/workflows/    # Continuous integration
├── bot.py                # Telegram transport
├── bot_menu.py           # Bot navigation and interaction logic
├── manage.py             # Local administrator creation
├── run.py                # Local application entry point
├── run_miniapp.py        # Optional private Mini App entry point
├── .env.example          # Configuration template; no secrets
└── requirements.txt
```

## Tests

From the repository root, with dependencies installed:

```bash
python -m unittest discover -s tests -v
node tests/test_live_frontend.cjs
node --check web/app.js
```

The suite covers account isolation, the standalone order lifecycle, API boundaries, catalog configuration, mocked Pterodactyl operations, Telegram menu behavior, Mini App authentication and live frontend polling behavior. Node.js is required only for the JavaScript tests. Real infrastructure and Telegram network connectivity are not required by the unit tests.

## Release status

**v0.1.0** is the first public source release. See [CHANGELOG.md](CHANGELOG.md).

Nexora is a local-first portfolio project, not a production hosting service. Before any public deployment, the application would need a separate security review, operational monitoring, stronger tenant isolation, a production database and deployment configuration. Multi-node scheduling, real billing and per-user SFTP credentials are not implemented.

## License

The project source is provided under the [MIT License](LICENSE). Third-party software and services (including Minecraft, Pterodactyl, Paper, Telegram and Modrinth) remain subject to their respective licenses and terms. Nexora is not affiliated with or endorsed by those projects.
