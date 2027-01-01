# Auction Engine API

A portfolio reference implementation of a transactional auction marketplace. Built with Django REST Framework, PostgreSQL, Redis and Celery to demonstrate concurrency-safe bid placement, explicit lifecycle rules, background settlement and API security.

> **Scope:** This is a backend engineering demonstration, not a production marketplace. It uses synthetic examples; no payment processing, real customer records, or live commercial integrations are included.

## Why this project

Auction systems are more than CRUD: a bid must be accepted only while an auction is open, with a valid increment, and must update the current price and winner consistently even when requests overlap. This project models those invariants using PostgreSQL transactions and row locks, with an idempotent periodic settlement worker. It also separates publicly observable auction data from account and reserve-price data.

## Features

- JWT access and rotating refresh tokens; authenticated logout with ownership checks.
- Account registration with Django password validators and private account details.
- Categories, scheduled/active/expired/settled auction filters, paginated listings.
- Seller-owned auction creation with optional confidential reserve; owner-only portfolio views.
- Authenticated, increment-validated bids; sellers cannot bid on their own auctions.
- PostgreSQL row-level locks and database constraints; no Redis lock as source of truth.
- Celery Beat discovers expired auctions, and workers settle them idempotently.
- Public bid history contains amounts and timestamps, never bidder identity or contact information.
- OpenAPI, Swagger UI, ReDoc, Docker Compose, automated tests and dependency auditing.

## Architecture

```mermaid
flowchart LR
    Client -->|JWT / HTTPS in deployment| API[Django REST API]
    API -->|atomic transaction / row lock| DB[(PostgreSQL)]
    API -->|rate-limit counters| Redis[(Redis)]
    Beat[Celery Beat] --> Redis
    Redis --> Worker[Celery Worker]
    Worker -->|idempotent settlement| DB
```

See [architecture and invariants](docs/architecture.md), [OpenAPI specification](docs/openapi.yaml) and [security notes](SECURITY.md).

## Run locally with Docker

Prerequisites: Docker Engine and Compose v2. The sample binds the API to loopback, uses a development server, and never exposes PostgreSQL or Redis to the host network.

1. Copy `.env.example` to `.env`. Generate two separate values with Python (run twice), and place them in the corresponding fields privately.

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(64))"
   ```

2. Start the stack.

   ```bash
   docker compose up --build
   ```

3. Open [Swagger UI](http://127.0.0.1:8000/api/docs/) or [ReDoc](http://127.0.0.1:8000/api/redoc/).

4. Create a local admin, then add a category at [Django admin](http://127.0.0.1:8000/admin/):

   ```bash
   docker compose exec web python manage.py createsuperuser
   ```

Alternatively, use a local PostgreSQL server and Redis; set the corresponding environment variables, install dependencies in a Python 3.12 environment and run `python manage.py migrate`. `AUCTION_SQLITE=true` is supported only for fast functional tests, **not** for concurrency or deployment.

## API overview

| Method | Route | Access |
|---|---|---|
| POST | `/api/auth/register/` | Public |
| POST | `/api/auth/token/` | Public |
| POST | `/api/auth/token/refresh/` | Refresh token |
| POST | `/api/auth/logout/` | Owner of refresh token |
| GET | `/api/me/` | Authenticated |
| GET | `/api/categories/` | Public |
| GET | `/api/auctions/?state=active&category=collectibles` | Public |
| POST | `/api/auctions/` | Authenticated seller |
| GET | `/api/auctions/{id}/` | Public |
| GET | `/api/auctions/{id}/bids/` | Public, anonymous projections |
| POST | `/api/auctions/{id}/place-bid/` | Authenticated non-seller |
| GET | `/api/my/auctions/` | Seller's own auctions |
| GET | `/api/my/bids/` | Bidder's own bids |

All amounts are integers in the chosen currency's minor unit (IRR is represented in rials). The first valid bid must be at least starting price plus the minimum increment. No price or outcome can be assigned directly by a client. Scheduled auctions have a half-open acceptance window: start is inclusive, end is exclusive. The worker records `sold` only if an eligible bid meets the reserve (if set); otherwise `unsold`. The API returns a conflict when a bid violates a business rule.

### Local test workflow

1. Create a category in the admin.
2. Register separate seller and bidder accounts; obtain JWT access tokens with `POST /api/auth/token/`.
3. As seller, submit title, category ID, currency, starting price, increment, optional reserve, and future start/end UTC timestamps to `POST /api/auctions/`.
4. Once started, as bidder submit `{"amount": 150}` (or a valid higher amount) with an Authorization bearer token. Try an insufficient bid to observe a 409.
5. After the end, wait for the periodic worker, or run `docker compose exec web python manage.py finalize_auctions`. Inspect the public result and personal bid history.

## Verification

```bash
docker compose exec web python manage.py check
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec web python manage.py test --verbosity 2
```

Run the complete suite against a dedicated PostgreSQL database and Redis broker with `RUN_BROKER_TESTS=1` (CI configures this automatically). PostgreSQL-only tests use separate database connections and synchronized threads; broker integration starts a real Celery worker that consumes a Redis message. Do not run tests against a production cache or broker. The fast SQLite suite deliberately skips concurrency and broker tests.

## Deployment boundaries

A real deployment needs HTTPS termination, explicit hosts, a proxy that sanitizes forwarded headers, protected PostgreSQL/Redis networks with credentials and TLS as appropriate, static-file serving for Django admin, monitoring, backups, a resource strategy for broker abuse, and a separate production security review. Redis-based throttling is best-effort, not a substitute for an edge rate limiter. Auction inventory, payment, notifications, and WebSocket broadcasting are deliberately out of scope.
