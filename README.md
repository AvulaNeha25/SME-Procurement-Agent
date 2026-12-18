# AI Agent for SME Procurement (Reduced MVP)

A full-stack procurement workflow assistant for small and medium-sized enterprises (SMEs), built with **React (Vite)**, **Python (FastAPI)**, **PostgreSQL (SQLAlchemy 2.0)**, and an optional local **Ollama (`qwen2.5:1.5b`)** LLM integration with deterministic guardrails.

> **Prototype & Simulation Notice**
> - **Simulated Payments & Delivery Tracking:** Payment execution (`SIM-` references) and fulfillment milestones (`CONFIRMED → SHIPPED → DELIVERED`) are simulated locally in PostgreSQL. No real payment gateways, bank APIs, or shipping carriers are integrated.
> - **Seeded Supplier Catalog:** Supplier offers come from a deterministic seeded demo dataset (`1` product, `6` suppliers, `6` offers). Catalog inventory counts are verified at approval and placement but are never decremented so demos remain repeatable.
> - **No Authentication:** User login, sessions, JWTs, and role-based access control are **not implemented**. API endpoints operate against a single default `DemoUser` account and should not be exposed to untrusted public traffic without adding authentication and rate limiting.

---

## Table of Contents

- [Technology Stack](#technology-stack)
- [Implemented Features](#implemented-features)
- [Application Workflow](#application-workflow)
- [Architecture & Folder Structure](#architecture--folder-structure)
- [Environment Variables](#environment-variables)
- [Local Setup & Running](#local-setup--running)
- [Backend Automated Testing](#backend-automated-testing)
- [Deployment Notes](#deployment-notes)
- [Known Limitations](#known-limitations)

---

## Technology Stack

| Layer | Technologies Used (Verified in Code) |
|---|---|
| **Backend** | Python, FastAPI (`0.115.8`), Uvicorn (`0.34.0`), Pydantic (`2.10.6`), `pydantic-settings` (`2.8.0`), `httpx` (`0.28.1`) |
| **Database & ORM** | PostgreSQL, SQLAlchemy (`2.0.38`), `psycopg[binary]` (`3.2.4`); isolated SQLite `:memory:` for `pytest` |
| **Frontend** | React (`^19.2.8`), Vite (`^8.3.0`), `@vitejs/plugin-react` (`^6.1.1`), Oxlint (`^1.81.0`), native `fetch`, plain CSS variables |
| **AI / LLM** | Local Ollama REST API (`/api/tags`, `/api/chat`), default model `qwen2.5:1.5b` (optional, with deterministic fallback) |
| **Testing** | `pytest` (`8.3.4`) with `fastapi.testclient.TestClient` (backend only) |

---

## Implemented Features

1. **System Diagnostics & Seeded Catalog UI (`frontend/src/components/SystemStatus.jsx`, `SampleOffersList.jsx`)**
   - Live status checks for API liveness (`/api/v1/health`), PostgreSQL connectivity (`/api/v1/ready`), and Ollama model availability (`/api/v1/ollama/status`).
   - Live read-only listing of seeded suppliers and offers (`/api/v1/suppliers`, `/api/v1/offers`).

2. **Conversational Requirement Intake & Manual Review (`ChatPanel.jsx`, `RequirementSummaryCard.jsx`, `requirement_engine.py`)**
   - Plain-English procurement chat paired with a structured specification card.
   - Deterministic guardrails prevent small LLMs from inventing numbers on vague phrases (e.g., `"cheap"`, `"urgent"`), keep `max_unit_price` strictly separate from `total_budget`, and preserve previously captured values across follow-up clarifications.
   - Manual editing (`PUT /api/v1/conversations/{id}/requirements`) preserves omitted extended fields (`brand_preference`, `minimum_supplier_rating`, `specifications`, `supplier_preferences`).
   - Explicit user confirmation gate (`POST /api/v1/conversations/{id}/confirm`) required before supplier evaluation.
   - Graceful fallback when Ollama is offline: user messages are saved and requirements can be entered/edited via the manual form.

3. **Deterministic Supplier Evaluation & Weighted Ranking (`SupplierComparisonPanel.jsx`, `recommendation_engine.py`)**
   - Hard-constraint filtering across all seeded catalog offers: active supplier status, product/category/brand/specification matching, normalized city coverage, single-supplier full-quantity stock, unit price / total budget caps, delivery deadline, and minimum supplier rating.
   - Three-tier classification (`ELIGIBLE`, `PARTIALLY_ELIGIBLE`, `INELIGIBLE`); only `ELIGIBLE` offers are ranked.
   - Deterministic weighted composite scoring across four optimization modes:
     - `balanced`: `40%` price, `30%` delivery, `30%` quality
     - `price` (Lowest Price): `65%` price, `20%` delivery, `15%` quality
     - `delivery_speed` (Fastest Delivery): `65%` delivery, `20%` price, `15%` quality
     - `quality` (Highest Quality): `65%` quality, `20%` price, `15%` delivery
   - Immutable `RecommendationSnapshot` persistence with SHA-256 requirement-fingerprint staleness detection.
   - Optional Ollama rationale rewriting validated against verified supplier/numeric facts, falling back cleanly to deterministic backend explanations.

4. **Human Approval Gate, Purchase Orders & Simulated Payment (`PurchaseOrderPanel.jsx`, `order_service.py`)**
   - **Gate 1 — Recommendation Decision:** Approve the `#1` recommended offer or a ranked eligible alternative (`APPROVED` → creates a `DRAFT` Purchase Order `PO-YYYYMMDD-<8HEX>` with an immutable `snapshot_data` payload), reject (`REJECTED` → no PO created), or request revision (`MODIFIED` → unlocks requirements to `PENDING_CONFIRMATION`).
   - **Gate 2 — Explicit Order Placement:** Separate user confirmation (`confirm_order_placement=true`) transitions `DRAFT → PLACED` after revalidating snapshot approval, active status, and catalog stock.
   - **Gate 3 — Simulated Payment Console:** Simulates `FAILED` (`PLACED → PAYMENT_FAILED`) and retry to `SUCCESS` (`CONFIRMED`), recording `Payment` rows (`SIM-...`) and `OrderStatusHistory` entries atomically with row-level DB locks (`FOR UPDATE`).

5. **Simulated Delivery Tracking, History & Session Reopening (`PurchaseOrderPanel.jsx`, `ProcurementHistoryPanel.jsx`, `ProcurementWorkspace.jsx`)**
   - Strict single-step post-payment fulfillment tracking (`CONFIRMED → SHIPPED → DELIVERED`) with chronological `OrderStatusHistory` audit trails and a 5-step progress stepper.
   - Chronological Procurement History registry (`GET /api/v1/conversations/procurement-history`) with one-click **Reopen in Workspace**.
   - Compact 4-stage Workflow Status & Quick-Navigation Bar at the top of the workspace for one-click smooth scrolling to Specifications, Supplier Comparison, Purchase Order/Payment, and Delivery Tracking.

---

## Application Workflow

1. **Create or Reopen Session:** Start a request in **Procurement Workspace** or reopen an existing session from the sidebar / **Procurement History**.
2. **Capture & Confirm Requirements:** Enter requirements via chat or **Edit Fields Manually**, then click **Confirm Requirements for Supplier Evaluation** (`CONFIRMED`).
3. **Evaluate Suppliers:** Click **Evaluate Eligible Suppliers & Rank Offers** to run hard-constraint checks and rank eligible offers.
4. **Approve & Generate PO Draft:** Select an eligible offer and approve it (`DRAFT` Purchase Order created; no order placed automatically).
5. **Place Purchase Order:** Review the PO draft, check the explicit placement confirmation box, and click **Place Official Purchase Order** (`PLACED`).
6. **Execute Simulated Payment:** Test simulated failure (`PAYMENT_FAILED`) and/or succeed (`CONFIRMED`).
7. **Advance Simulated Delivery Tracking:** Transition `CONFIRMED → SHIPPED → DELIVERED` and inspect the full audit trail and **Procurement History** tab.

---

## Architecture & Folder Structure

The backend follows a layered FastAPI structure (`api/v1` routers → domain `services` → SQLAlchemy `models` & Pydantic `schemas`), and the frontend is a single-page React app communicating exclusively over HTTP JSON via [`frontend/src/api/client.js`](frontend/src/api/client.js).

```text
SME-Procurement-Agent/
├── .gitignore
├── README.md
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                        # FastAPI factory, CORS middleware, global error handler
│   │   ├── core/
│   │   │   ├── config.py                  # Pydantic Settings (DB_*, CORS_ORIGINS, OLLAMA_*)
│   │   │   └── database.py                # SQLAlchemy engine & SessionLocal
│   │   ├── models/
│   │   │   └── __init__.py                # 12 SQLAlchemy 2.0 domain models
│   │   ├── schemas/                       # Pydantic v2 request/response contracts
│   │   ├── api/v1/                        # health, suppliers, conversations routes
│   │   ├── services/                      # ollama_service, requirement_engine, recommendation_engine, order_service
│   │   └── scripts/                       # inspect_db.py, init_db.py, seed_sample_data.py
│   └── tests/                             # pytest suite (isolated in-memory SQLite)
└── frontend/
    ├── .env.example
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx                        # App shell, navigation tabs, telemetry strip
        ├── api/client.js                  # Fetch API client (VITE_API_BASE_URL)
        └── components/                    # Workspace, chat, requirements, comparison, PO, history, system status
```

---

## Environment Variables

### Backend ([`backend/.env.example`](backend/.env.example))
Copy `backend/.env.example` to `backend/.env` and set your PostgreSQL credentials:

| Variable | Description | Default in [`config.py`](backend/app/core/config.py) |
|---|---|---|
| `APP_NAME` | FastAPI application title | `"AI Agent for SME Procurement"` |
| `APP_ENV` | Environment label | `"development"` |
| `DEBUG` | Debug flag | `True` |
| `HOST` | Bind host | `"127.0.0.1"` |
| `PORT` | Bind port | `8000` |
| `DB_USER` | PostgreSQL username | `"postgres"` |
| `DB_PASSWORD` | PostgreSQL password | `""` |
| `DB_HOST` | PostgreSQL hostname | `"localhost"` |
| `DB_PORT` | PostgreSQL port | `5432` |
| `DB_NAME` | PostgreSQL database name | `"sme_procurement"` |
| `CORS_ORIGINS` | Comma-separated allowed browser origins | `"http://localhost:5173,http://127.0.0.1:5173"` |
| `OLLAMA_BASE_URL` | Ollama API base URL | `"http://127.0.0.1:11434"` |
| `OLLAMA_MODEL` | Ollama model tag | `"qwen2.5:1.5b"` |
| `OLLAMA_TIMEOUT_SECONDS` | Extraction request timeout (seconds) | `45.0` |

### Frontend ([`frontend/.env.example`](frontend/.env.example))
Copy `frontend/.env.example` to `frontend/.env`:

| Variable | Description | Default in [`client.js`](frontend/src/api/client.js) |
|---|---|---|
| `VITE_API_BASE_URL` | Full backend API base URL including `/api/v1` | `http://127.0.0.1:8000/api/v1` |

---

## Local Setup & Running

### 1. Prerequisites
- Python 3.11+ (verified on Python 3.13)
- Node.js 20+ and npm
- Running PostgreSQL instance with an empty target database (default name: `sme_procurement`)
- *(Optional)* Ollama with `qwen2.5:1.5b` pulled (`ollama pull qwen2.5:1.5b`)

### 2. Backend Setup, Database Initialization & Seeding
From `C:\SME-Procurement-Agent` (or the repository root):

```powershell
# Create and activate virtual environment inside backend/
python -m venv backend\venv
.\backend\venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

# Configure backend/.env from backend/.env.example before running DB scripts
$env:PYTHONPATH = "backend"
.\backend\venv\Scripts\python -m app.scripts.inspect_db
.\backend\venv\Scripts\python -m app.scripts.init_db
.\backend\venv\Scripts\python -m app.scripts.seed_sample_data
```

Start the FastAPI backend:
```powershell
$env:PYTHONPATH = "backend"
.\backend\venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(Optional)* Start Ollama in another terminal:
```powershell
ollama serve
```

### 3. Frontend Setup & Development Server
From `frontend/`:

```powershell
npm install
npm run dev
```

Open `http://127.0.0.1:5173/`.

To build the production bundle or run lint:
```powershell
npm run build
npm run lint
```

---

## Backend Automated Testing

All automated tests run against an isolated in-memory SQLite database (`sqlite:///:memory:`) with foreign keys enabled and a fail-fast guard in [`backend/tests/conftest.py`](backend/tests/conftest.py) ensuring PostgreSQL is never modified during test runs. Ollama HTTP calls are mocked/monkeypatched inside the unit and endpoint tests.

Run the suite from the repository root:
```powershell
$env:PYTHONPATH = "backend"
.\backend\venv\Scripts\python -m pytest backend\tests -v
```

---

## Deployment Notes

No platform-specific IaC manifests (`render.yaml`, `vercel.json`, `Dockerfile`, or GitHub Actions workflows) are stored in the repository; hosted deployments use standard service configuration:

- **Backend (e.g., Render Web Service):**
  - **Root Directory:** `backend`
  - **Build Command:** `pip install -r requirements.txt && python -m app.scripts.init_db && python -m app.scripts.seed_sample_data`
  - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
  - **Required Environment Variables:** Set the five individual `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` variables (note that [`config.py`](backend/app/core/config.py) does not parse a combined `DATABASE_URL` string) and set `CORS_ORIGINS` to your deployed frontend origin (exact `https://...` domain without trailing slash).
  - **Cloud Ollama Behavior:** Unless `OLLAMA_BASE_URL` points to an externally reachable Ollama instance, Ollama status will report offline and users will enter/edit requirements via the manual specification form while supplier recommendations run deterministically.
- **Frontend (e.g., Vercel / Static Host):**
  - **Root Directory:** `frontend`
  - **Build Command:** `npm run build` (`dist/` output)
  - **Environment Variable:** Set `VITE_API_BASE_URL` to `https://<your-backend-host>/api/v1` (must end with `/api/v1` and no trailing slash).

---

## Known Limitations

- **No Authentication / Multi-User Security:** There is no login flow, password hashing, session management, or API rate limiting. All callers share the primary seeded `DemoUser`.
- **Simulated Order Lifecycle:** Payments (`SIM-` demo references), catalog stock levels, and delivery transitions (`SHIPPED`, `DELIVERED`) are simulated and do not connect to external vendors, banks, or logistics carriers.
- **Single-Product Seeded Catalog:** Only `Ergonomic High-Back Mesh Office Chair` across `6` seeded suppliers is populated by `seed_sample_data.py`; supplier/product CRUD endpoints and UI are not included.
- **Schema Evolution Without Migrations:** `init_db.py` uses `Base.metadata.create_all()` to create missing tables; schema changes to existing tables are not managed via Alembic migrations.
- **Deferred MVP Scope:** `DocumentMetadata` exists in [`backend/app/models/__init__.py`](backend/app/models/__init__.py), and `CANCELLED` exists in [`order_service.py`](backend/app/services/order_service.py), but document upload/download and PO cancellation endpoints/UI are not implemented.
- **Extended Requirement Fields UI:** `RequirementSummaryCard.jsx` exposes `8` core fields for manual editing (`item_name`, `category`, `quantity`, `max_unit_price`, `total_budget`, `delivery_deadline_days`, `delivery_location`, `priority_focus`). Extended fields (`brand_preference`, `minimum_supplier_rating`, `specifications`, `supplier_preferences`) can be captured via chat or API and are preserved during manual saves, though dedicated UI edit inputs for them are not included.
- **No Frontend Automated Tests:** Automated test coverage is backend-only (`pytest`); `frontend/` includes build and `oxlint` checks without unit/E2E test scripts.
