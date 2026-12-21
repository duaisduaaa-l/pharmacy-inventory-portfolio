# Pharmacy Inventory & Billing

## Built, deployed and run by Kritika Dua
**AI-assisted code (Claude Code), but the production deployment is mine:** Linux VPS, Nginx, HTTPS, firewall, encrypted off-site backups, email and monitoring, live for a real client.

**Cleaned public copy with sample data only. The original repository (client details and history) is private.**

Web app that runs a small pharmacy: **stock by batch, billing, expiry alerts, dealer dues and an audit log**.
Built for a real client and **live in production** (Dec 2026). Built by **Kritika Dua**, AI-assisted (Claude Code).

**[Live demo (sample data)](https://claude.ai/artifact/49eLQeWL172p3DuMxXH8Ee)** | Django 5 | PostgreSQL | REST API | 764 tests | Nginx + Gunicorn + HTTPS

| Dashboard | New Bill | Phone |
|---|---|---|
| ![Dashboard](docs/screenshots/01-dashboard.png) | ![New Bill](docs/screenshots/02-new-bill.png) | ![Phone](docs/screenshots/06-phone.png) |

| Printed bill | Excel import | Users & settings |
|---|---|---|
| ![Bill](docs/screenshots/03-printed-bill.png) | ![Import](docs/screenshots/04-import.png) | ![Settings](docs/screenshots/05-settings.png) |

## How a bill works

```mermaid
flowchart LR
    A["Pick medicines"] --> B["Earliest-expiry batch<br/>chosen automatically"]
    B --> C["Save Bill"]
    C --> D["One DB transaction:<br/>lock batches, re-check stock,<br/>deduct, number the bill"]
    D --> E["Print / PDF"]
    D --> F["Activity log entry"]
    D --> G["Low-stock and expiry alerts update"]
```

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>JS + CSS"] -- "HTTPS, session + CSRF" --> N["Nginx"]
    N --> G["Gunicorn + Django REST"]
    G --> D[("PostgreSQL")]
    G -- "SMTP" --> M["Email: reset codes,<br/>weekly backup"]
    C["Cron"] -- "nightly backup" --> D
    C -- "encrypted copy" --> O["Off-site storage"]
```

## What it does

| Area | Highlights |
|---|---|
| Billing | Batch-wise FEFO selling, 4 store types with own bill series, print A2-A6, cancel requests approved by Owner |
| Stock | Batches with expiry, dealer purchases and payments, Excel/CSV import with preview |
| Alerts | Expired, near expiry, stock out, low stock |
| Reports | Sales, profit, top medicines, stock value, dealer dues |
| Security | Owner / Receptionist roles checked on the server, login lockout, idle logout, uneditable audit log |
| Operations | Nightly backups (14-day set), weekly encrypted email, tested restore |

## Run it

```
pip install -r requirements.lock
python manage.py migrate
python manage.py seed_demo      # fake data, needs DEMO_MODE in .env
python manage.py runserver
```

Full steps: [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md) | Design decisions and ER diagram: [docs/ENGINEERING.md](docs/ENGINEERING.md) |
Deploy: [DEPLOY.md](DEPLOY.md) | Security: [docs/SECURITY.md](docs/SECURITY.md)

> This is a cleaned copy with sample data only, so history starts here. The original repository (client details) is private.

Licence: see [LICENSE](LICENSE).
