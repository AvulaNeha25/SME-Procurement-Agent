# AI Agent for SME Procurement — Reduced MVP

A local-first AI procurement assistant for small and medium-sized businesses. Built with **React (Vite)**, **Python + FastAPI**, **PostgreSQL 18.6**, **SQLAlchemy 2.0**, **Pydantic v2**, and **Ollama (`qwen2.5:1.5b`)**.

---

## Module 1 Status: Foundation, Database Schema, Sample Data, API & Frontend Shell — SIGNED OFF

### Prerequisites (Verified on Windows 11 64-bit)
- **Python:** 3.13.x (64-bit)
- **Node.js & npm:** Node v24.x / npm 11.x
- **PostgreSQL:** 18.6 (`postgresql-x64-18` Windows service running, database `sme_procurement` created)

---

## Module 2 Status: AI Requirement Understanding & Conversation — SIGNED OFF

- **Status:** **SIGNED OFF (Closed)**
- **Next Module:** **Module 3** (Supplier Discovery, Eligibility Filtering & Explainable Ranking — not yet started)
- **Verified Acceptance Results:**
  - **Backend automated tests:** `24 passed, 0 failed, 1 warning`
  - **Frontend production build:** Passed
  - **Test 4:** Multi-turn clarification manually verified
  - **Test 5:** Manual field editing, saving, and explicit requirement confirmation verified
  - **Page refresh and persistence checks:** Completed and reported successful
  - **FastAPI outage testing:** Completed
  - **Ollama outage and recovery testing:** Completed
  - **Recovery telemetry:** Confirms Local AI (`qwen2.5:1.5b`) ready
  - **FastAPI health, PostgreSQL readiness, and frontend reachability:** Passed

---

## Module 3 Status: Supplier Eligibility, Comparison, Ranking and Recommendations — SIGNED OFF

- **Status:** **SIGNED OFF (Closed)**
- **Verified Acceptance & Scoring Results:**
  - **Backend automated tests:** `37 passed, 0 failed, 1 warning` (11 Module 1 + 13 Module 2 + 13 Module 3)
  - **Frontend production build:** Passed (`25 modules transformed`, `0` errors)
  - **Verified `Balanced` Priority Composite Scores (Hyderabad, 50 units, max ₹8,000, 7 days):**
    - **Apex Office Solutions (Sample) — Rank #1 (Recommended):** **`98.80/100`** (`price_score = 100.00`, `delivery_score = 100.00`, `quality_score = 96.00`; corrected from the `97.00/100` prose typo in the initial completion message)
    - **Bharat Ergonomics Pvt Ltd (Sample) — Rank #2:** **`27.00/100`** (`price_score = 0.00`, `delivery_score = 0.00`, `quality_score = 90.00`)
  - **Verified Priority Switching:**
    - `Lowest Price` (`0.70 price + 0.15 delivery + 0.15 quality`): Apex `#1` (`99.40/100`), Bharat `#2` (`13.50/100`)
    - `Fastest Delivery` (`0.15 price + 0.70 delivery + 0.15 quality`): Apex `#1` (`99.40/100`), Bharat `#2` (`13.50/100`)
    - `Highest Quality` (`0.15 price + 0.15 delivery + 0.70 quality`): Apex `#1` (`97.20/100`), Bharat `#2` (`63.00/100`)

---

## Module 4 Status: Purchase Order Management & Simulated Payment — SIGNED OFF

- **Status:** **SIGNED OFF (Closed)**
- **Next Module:** **Module 5** (not yet started; awaiting explicit authorization)
- **Verified Acceptance Results:**
  - **Full backend automated test suite:** `50 passed, 0 failed, 1 warning` (11 Module 1 + 13 Module 2 + 13 Module 3 + 13 Module 4)
  - **Module 4 automated tests (`test_module4_orders_and_payments.py`):** `13 passed, 0 failed`
  - **Frontend production build:** Verified successfully (`26 modules transformed`, `0` errors)
  - **Manual browser verification scenarios completed:**
    - Recommendation approval creates a `DRAFT` Purchase Order (`PO-YYYYMMDD-<8HEX>`).
    - Eligible alternative supplier selection (`Rank #2 Bharat Ergonomics Pvt Ltd (Sample)`) creates a valid PO draft for the selected alternative.
    - Recommendation rejection (`REJECTED`) persists the decision and creates no Purchase Order.
    - Recommendation revision (`MODIFIED`) unlocks requirements back to `PENDING_CONFIRMATION` and requires re-evaluation before approval.
    - Separate explicit order-placement confirmation transitions the Purchase Order from `DRAFT` to `PLACED`.
    - Simulated payment failure (`FAILED`) transitions the Purchase Order to `PAYMENT_FAILED`, records the failed attempt, and preserves retry capability.
    - Simulated payment retry to `SUCCESS` transitions the Purchase Order to `CONFIRMED`, records the successful attempt, and locks further payment actions.
    - Page refresh and conversation reopening preserve the Purchase Order, simulated payment attempts, and chronological order-status history (`DRAFT → PLACED → PAYMENT_FAILED → CONFIRMED`).
  - **Defect & Safety Audit:**
    - `0` unresolved Module 4 defects reported by the final readiness audit.
    - Simulated payments only (`SIM-` demo references); no external payment gateway is contacted and no real money is processed.
    - Simulated catalog stock quantities remain preserved for repeatable prototype demonstrations while live active-supplier and stock checks are enforced at approval and placement.
    - Modules 1, 2, and 3 implementation files, existing database schema, and the original Module 1 white/light/slate/blue/green UI theme remain unchanged.

---

## Module 6 Status: Essential Tracking and Procurement History, Conversation Reopening, End-to-End Integration, Testing, Local Runbook and College Demo — IMPLEMENTED (Awaiting User Sign-Off)

- **Roadmap Consolidation & Document Management Scope Reconciliation:**
  - Per the approved roadmap revision, **Module 5** was consolidated into **Module 6** to deliver the essential post-payment fulfillment and history capabilities within a single final phase.
  - **Implemented in Module 6:**
    - Sequential post-confirmation simulated order tracking (`CONFIRMED → SHIPPED → DELIVERED`) via `POST /api/v1/conversations/{conversation_id}/purchase-orders/{po_id}/advance-tracking` with strict single-step transition guards, `OrderStatusHistory` persistence, and visual 5-step progress stepper in [`PurchaseOrderPanel.jsx`](file:///c:/SME-Procurement-Agent/frontend/src/components/PurchaseOrderPanel.jsx).
    - Chronological Procurement History API (`GET /api/v1/conversations/procurement-history`) and read-only registry UI ([`ProcurementHistoryPanel.jsx`](file:///c:/SME-Procurement-Agent/frontend/src/components/ProcurementHistoryPanel.jsx)) with one-click **"Reopen in Workspace"**.
    - Enriched conversation list (`GET /api/v1/conversations`) displaying Purchase Order numbers and lifecycle status badges (`PO: Draft`, `PO: Placed`, `PO: Pay Failed`, `PO: Confirmed`, `PO: Shipped`, `PO: Delivered`) in [`ConversationSidebar.jsx`](file:///c:/SME-Procurement-Agent/frontend/src/components/ConversationSidebar.jsx).
    - Full-context conversation reopening across chat transcript, structured requirements, supplier comparison snapshot, purchase order, simulated payment attempts, and status timeline without creating duplicate records.
    - User and cross-conversation ownership enforcement using the existing `DemoUser` (`Conversation.user_id`) and parent-child (`Conversation → ProcurementRequest → PurchaseOrder`) hierarchy checks.
  - **Explicitly Deferred Scope (Preserved in Database Schema, Not Silently Dropped):**
    - **Document Management (Spec Section 6.3 Entity #12 `DocumentMetadata` / Original Module 5 Document Upload, Storage & Retrieval):** The [`DocumentMetadata`](file:///c:/SME-Procurement-Agent/backend/app/models/__init__.py#L185-L196) (`document_metadata`) SQLAlchemy model, PostgreSQL table, and Module 1 model tests in [`test_models.py`](file:///c:/SME-Procurement-Agent/backend/tests/test_models.py) remain 100% preserved in the codebase and database. Runtime document upload UI, local file-storage endpoints, document listing/download, and document text extraction are formally deferred from the Reduced MVP runtime scope under the approved roadmap revision.
- **Verified Automated & Build Results:**
  - **Full backend automated test suite (isolated in-memory SQLite):** `60 passed, 0 failed, 1 warning` (11 Module 1 + 13 Module 2 + 13 Module 3 + 13 Module 4 + 10 Module 6)
  - **Module 6 integration tests (`test_module6_integration_and_history.py`):** `10 passed, 0 failed`
  - **Frontend production build (`npm run build`):** Passed (`27 modules transformed`, `0` errors)
  - **FastAPI restart & PostgreSQL persistence:** Verified across backend restart (`10` saved conversations and `2` purchase orders preserved intact in `sme_procurement`)

---

## 1. Environment Configuration

### Backend (`backend/.env`)
Copy `backend/.env.example` to `backend/.env` and set your local PostgreSQL credentials:
```env
APP_NAME="AI Agent for SME Procurement"
APP_ENV="development"
DEBUG=True
HOST="127.0.0.1"
PORT=8000
DB_USER=postgres
DB_PASSWORD=your_local_postgres_password_here
DB_HOST=localhost
DB_PORT=5432
DB_NAME=sme_procurement
CORS_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"
```

### Frontend (`frontend/.env`)
Copy `frontend/.env.example` to `frontend/.env`:
```env
VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

---

## 2. Database Inspection, Schema Initialization, and Sample Seeding

Run all backend commands from the repository root (`C:\SME-Procurement-Agent`):

### A. Read-Only Schema Inspection
```powershell
$env:PYTHONPATH="backend"; .\backend\venv\Scripts\python -m app.scripts.inspect_db
```

### B. Safe Non-Destructive Table Initialization
Creates only missing tables defined in SQLAlchemy metadata without dropping or altering existing objects:
```powershell
$env:PYTHONPATH="backend"; .\backend\venv\Scripts\python -m app.scripts.init_db
```

### C. Repeatable Sample Data Seeding
Seeds 1 Demo User, 1 Canonical Product, 6 Suppliers, and 6 Offers using fixed UUIDs:
```powershell
$env:PYTHONPATH="backend"; .\backend\venv\Scripts\python -m app.scripts.seed_sample_data
```

---

## 3. Starting the Application

### Start Local Ollama Server (`qwen2.5:1.5b`)
```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```

### Start the FastAPI Backend (Port 8000)
```powershell
$env:PYTHONPATH="backend"; .\backend\venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000
```
- Liveness check: `http://127.0.0.1:8000/api/v1/health`
- Database readiness check: `http://127.0.0.1:8000/api/v1/ready`
- Ollama status check: `http://127.0.0.1:8000/api/v1/ollama/status`
- Suppliers list: `http://127.0.0.1:8000/api/v1/suppliers`
- Offers list: `http://127.0.0.1:8000/api/v1/offers`
- Procurement history registry: `http://127.0.0.1:8000/api/v1/conversations/procurement-history`

### Start the React Frontend Shell (Strict Port 5173)
Open a separate PowerShell terminal in `C:\SME-Procurement-Agent\frontend`:
```powershell
npm run dev
```
- Open `http://127.0.0.1:5173/` in your browser.

---

## 4. Running Automated Tests & Production Build (Isolated from PostgreSQL)

The automated test suite runs strictly against an in-memory SQLite database (`sqlite:///:memory:`) with a fail-fast guard ensuring `sme_procurement` is never touched during test runs:
```powershell
$env:PYTHONPATH="backend"; .\backend\venv\Scripts\pytest backend\tests -v
```

Build the frontend production bundle:
```powershell
cd frontend
npm run build
```

---

## 5. End-to-End College Demo Script (Modules 1–6)

1. **System Telemetry & Demo Catalog (Module 1):**
   - Open `http://127.0.0.1:5173` and verify the top telemetry bar shows **Backend API: Online**, **PostgreSQL: Ready (`sme_procurement`)**, and **Local AI (`qwen2.5:1.5b`): Ready**.
   - Click **System & Demo Inventory** to inspect the 6 seeded supplier offers (active/inactive status, INR unit prices, stock levels, delivery days, and service locations).
2. **Conversational Requirement Extraction & Confirmation (Module 2):**
   - Switch to **Procurement Workspace**, click **+ New Procurement Request**, and enter:
     `"We need 50 ergonomic office chairs delivered to Hyderabad within 7 days, maximum unit price ₹8,000."`
   - Review the extracted structured fields in the **Structured Procurement Requirements** card, optionally edit or change the priority focus (`Balanced`, `Lowest Price`, `Fastest Delivery`, `Highest Quality`), and click **Confirm Requirements**.
3. **Deterministic Supplier Evaluation & Explainable Ranking (Module 3):**
   - Click **Evaluate Eligible Suppliers & Rank Offers**.
   - Inspect the ranked eligible offers (`#1 Apex Office Solutions (Sample)` at `₹6,500/unit`, `98.80/100` in Balanced mode; `#2 Bharat Ergonomics Pvt Ltd (Sample)` at `₹7,200/unit`, `27.00/100`) and the explicit constraint failure reasons for the 4 excluded suppliers.
4. **Human Approval Gate, PO Placement & Simulated Payment (Module 4):**
   - Select either the `#1` recommended supplier or the `#2` eligible alternative in the **Procurement Decision Gate** and click **Approve & Create PO Draft** (`DRAFT` status).
   - In the **Purchase Order Management** panel, check the explicit placement confirmation box and click **Place Official Purchase Order** (`DRAFT → PLACED`).
   - In the **Simulated Payment Execution Console**, click **Simulate Payment Failure (Test Error & Retry)** (`PLACED → PAYMENT_FAILED`), then click **Simulate Payment Success & Confirm Order** (`PAYMENT_FAILED → CONFIRMED`).
5. **Simulated Fulfillment Tracking, Procurement History & Reopening (Module 6):**
   - In **Step 4: Simulated Order Fulfillment & Delivery Tracking**, click **Advance Simulated Order to SHIPPED** (`CONFIRMED → SHIPPED`) and then **Advance Simulated Order to DELIVERED** (`SHIPPED → DELIVERED`).
   - Verify the 5-step progress stepper and the **Order Lifecycle Status History** audit trail (`INITIAL → DRAFT → PLACED → PAYMENT_FAILED → CONFIRMED → SHIPPED → DELIVERED`).
   - Click the **Procurement History** tab in the top navigation bar to view the registry of all saved procurement sessions and purchase orders, then click **Reopen in Workspace** on any record (or refresh with `F5`) to verify full-context persistence from PostgreSQL.

