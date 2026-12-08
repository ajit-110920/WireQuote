# WireQuote — System Architecture

## 1. Architectural Overview

WireQuote follows a decoupled client-server SaaS architecture with strict separation between presentation, API orchestration, persistence, and document rendering:

```text
┌──────────────────────────────────────────────────────────┐
│                  Frontend (React + Vite)                 │
│  TypeScript • Tailwind CSS • shadcn/ui (Phase 2+)        │
└────────────────────────────┬─────────────────────────────┘
                             │ HTTPS / JSON (REST API)
                             ▼
┌──────────────────────────────────────────────────────────┐
│                 Backend API (FastAPI)                    │
│  Config • Auth Verification • Tenant Guard • Services    │
│  AI Quotation Engine • WeasyPrint (PDF) • python-docx    │
└──────────────┬───────────────────────────┬───────────────┘
               │                           │
               ▼                           ▼
┌─────────────────────────────┐  ┌─────────────────────────┐
│    Supabase Platform        │  │  External AI Provider   │
│  • PostgreSQL + RLS         │  │  (Server-side only)     │
│  • Supabase Auth (JWT)      │  └─────────────────────────┘
│  • Supabase Storage         │
└─────────────────────────────┘
```

## 2. Phase 1 Implemented Architecture

Phase 1 establishes the verified communication spine without premature feature coupling:

### Backend (`backend/`)
- **`app/core/config.py`**: Loads typed runtime settings via `pydantic-settings` (`APP_NAME`, `APP_ENV`, `APP_VERSION`, `API_V1_PREFIX`, `CORS_ORIGINS`), reading from `backend/.env` when present.
- **`app/api/routes/health.py`**: Exposes `GET /api/v1/health` (and `GET /health`) returning `HealthResponse` (`status`, `service`, `version`, `environment`, `timestamp`).
- **`app/main.py`**: `create_app()` factory initializes FastAPI, configures `CORSMiddleware` from environment origins, and mounts routers cleanly.
- **`tests/test_health.py`**: Verifies endpoint status codes, JSON payload contract, CORS headers, and settings parsing using `fastapi.testclient.TestClient`.

### Frontend (`frontend/`)
- **`vite.config.ts`**: Configures React, `@tailwindcss/vite`, and `@/*` path resolution ready for `shadcn/ui` components.
- **`src/types/health.ts`**: Defines the `HealthStatus` TypeScript contract matching the backend schema.
- **`src/lib/api.ts`**: Centralizes `VITE_API_BASE_URL` resolution and typed `fetchHealthStatus()` requests with `AbortSignal` support and explicit error handling.
- **`src/App.tsx`**: Minimal Phase 1 diagnostic shell displaying connection status, backend metadata, error feedback, and a manual re-check action.

## 3. Planned Multi-Tenant Isolation Design (Upcoming Phases)

1. **Identity & Tenant Resolution:** Users authenticate via Supabase Auth; backend endpoints validate the JWT and resolve the caller's authorized `company_id` membership.
2. **Defense-in-Depth Isolation:**
   - **Database Layer:** Every tenant-owned table includes `company_id` with PostgreSQL Row-Level Security (RLS) policies restricting rows to the active tenant.
   - **API / Service Layer:** Repository and service queries explicitly filter by verified `company_id` derived from authenticated context—never from untrusted client parameters alone.
   - **Storage Layer:** Tenant assets (company logos, exported quotations) are partitioned under company-scoped storage prefixes with signed URLs or policy checks.
3. **Secret & Key Boundary:** Service role keys and AI provider keys remain strictly in backend environment variables and are never exposed to the browser bundle (`VITE_*` variables are restricted to public client values only).

## 4. Coding & Maintainability Conventions

- Keep backend routes thin; isolate business logic in dedicated service modules as features are added.
- Maintain strict TypeScript compilation (`tsc -b`) and linting (`oxlint`) on the frontend.
- Keep dependency trees reproducible with `backend/requirements.lock` and `frontend/package-lock.json`.

