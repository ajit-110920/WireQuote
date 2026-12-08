# WireQuote

AI-powered quotation automation SaaS platform for electrical contractors. WireQuote reduces manual quotation preparation time from 1–2 hours to a few minutes while supporting strict multi-tenant data isolation across contracting companies.

## Technology Stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS (prepared for `shadcn/ui`)
- **Backend:** Python (3.13), FastAPI, Uvicorn
- **Database / Auth / Storage (upcoming phases):** PostgreSQL, Auth, and Storage via Supabase
- **Document Generation (upcoming phases):** WeasyPrint (PDF), `python-docx` (Word)
- **Version Control:** Git

## Project Structure

```text
WireQuote/
├── .env.example                 # Root environment variable template
├── .gitignore                   # Git exclusions (.env, .venv, node_modules, build outputs)
├── README.md
├── PROJECT_REQUIREMENTS.md
├── ARCHITECTURE.md
├── DEVELOPMENT_PROGRESS.md
├── backend/
│   ├── .env.example             # Backend environment template
│   ├── .venv/                   # Local Python 3.13 virtual environment (gitignored)
│   ├── pyproject.toml           # Pytest configuration
│   ├── requirements.txt         # Pinned direct Python dependencies
│   ├── requirements.lock        # Full frozen Python dependency lockfile
│   ├── app/
│   │   ├── main.py              # FastAPI application factory and CORS middleware
│   │   ├── core/config.py       # Environment-backed Settings
│   │   └── api/routes/health.py # Health-check endpoints (/health, /api/v1/health)
│   └── tests/
│       └── test_health.py       # Backend health & CORS tests
└── frontend/
    ├── .env.example             # Frontend environment template
    ├── package.json             # Frontend scripts and dependencies
    ├── package-lock.json        # Locked npm dependency tree
    ├── vite.config.ts           # Vite + Tailwind CSS + @/ alias config
    ├── vitest.config.ts         # Vitest + jsdom test config
    └── src/
        ├── App.tsx              # Phase 1 health-check status view
        ├── index.css            # Tailwind CSS entrypoint
        ├── lib/api.ts           # Typed backend API client
        └── types/health.ts      # Health API response types
```

## Prerequisites

- **Node.js** 20+ (verified on `v24.21.0`) and **npm** (`11.19.0`)
- **Python** 3.13 (verified on `3.13.2`)
- **Git** (`2.45+`)

## Environment Setup

Copy the example environment templates before customizing local values (never commit `.env` files):

- `backend/.env.example` → `backend/.env`
- `frontend/.env.example` → `frontend/.env`

Default local configuration connects the frontend (`http://localhost:5173`) to the backend (`http://127.0.0.1:8000`).

## Local Development

### 1. Start the Backend (`backend/`)

```powershell
cd backend
# Create and activate venv if setting up on a fresh machine:
# py -3.13 -m venv .venv
# .\.venv\Scripts\python.exe -m pip install -r requirements.lock

.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify health endpoint: `http://127.0.0.1:8000/api/v1/health`

### 2. Start the Frontend (`frontend/`)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser to view the WireQuote Phase 1 health-check status page.

## Running Tests & Checks

### Backend

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

### Frontend

```powershell
cd frontend
npm run lint
npm test
npm run build
```

## Current Status

**Phase 1 (Project Foundation)** is implemented and verified. Authentication, database schema, AI integration, and quotation workflows are intentionally deferred to upcoming phases. See [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for details.

