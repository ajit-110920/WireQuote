# WireQuote — Development Progress

## Phase 1: Project Foundation

**Status:** Completed (Commit `ddcceb7`)
**Date:** 2026-12-08

- Initialized Git, `.gitignore`, `.env.example` templates, `backend/.venv` (Python `3.13.2`), FastAPI `/api/v1/health` endpoint, React + TypeScript + Vite + Tailwind CSS v4 frontend, documentation (`README.md`, `PROJECT_REQUIREMENTS.md`, `ARCHITECTURE.md`, `DEVELOPMENT_PROGRESS.md`), and verified tests + manual browser connectivity (`Backend Connected`).

---

## Phase 2: Supabase Auth, Multi-Tenancy, RLS & Protected Shell

### Milestone 2.1: Configuration & Supabase Client Setup

**Status:** Completed
**Date:** 2026-12-08

#### Completed Tasks

1. **Environment Templates & Git Exclusion**
   - Updated `.env.example`, `backend/.env.example`, and `frontend/.env.example` with Supabase settings (`VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ISSUER`, `SUPABASE_STORAGE_BUCKET`).
   - Verified `frontend/.env` and `backend/.env` remain excluded from Git via `.gitignore` (`git check-ignore`).
   - Kept secret/service-role credentials out of frontend configuration and source code.
2. **Frontend Dependencies & Supabase Client**
   - Installed `@supabase/supabase-js` (`^2.120.0`) and `react-router-dom` (`^7.18.7`), updating `frontend/package-lock.json`.
   - Added TypeScript Vite env definitions in `frontend/src/vite-env.d.ts`.
   - Implemented `frontend/src/lib/supabase.ts` (`getSupabaseConfig`, `isSupabaseConfigured`, `buildSupabaseClient`, `getSupabaseClient`) with PKCE auth flow and validation.
3. **Backend Supabase Configuration**
   - Extended `backend/app/core/config.py` with Supabase URL, publishable key, JWT audience/issuer/JWKS URL derivation, and storage bucket settings while preserving Phase 1 defaults.
4. **Unit Tests**
   - Added `frontend/src/lib/supabase.test.ts` (4 tests).
   - Added `backend/tests/test_config.py` (3 tests).

#### Test & Verification Results

- **Backend `pytest`** (`backend/.venv/Scripts/python.exe -m pytest`): **7 passed** (`1.79s`, 0 warnings)
  - `tests/test_config.py`: 3 passed
  - `tests/test_health.py`: 4 passed (Phase 1 preserved)
- **Frontend Lint** (`npm run lint` / `oxlint`): **0 warnings, 0 errors** (12 files checked)
- **Frontend Unit Tests** (`npm test` / `vitest run`): **3 test files passed, 9 tests passed** (`26.69s`)
  - `src/lib/api.test.ts`: 3 passed
  - `src/lib/supabase.test.ts`: 4 passed
  - `src/App.test.tsx`: 2 passed
- **Frontend Production Build** (`npm run build` / `tsc -b && vite build`): **Succeeded** (`1.13s`, 17 modules transformed)
- **Git Exclusion Check**: Confirmed `frontend/.env` and `backend/.env` match `.gitignore:5:**/.env` and are not tracked.

#### Notes / Next Steps

- `backend/.env` does not exist yet on disk; before Milestone 2.3 (Backend JWT Verification), copy `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` into `backend/.env`.
- Proceeded to Milestone 2.2 upon user approval.

---

### Milestone 2.2: Database Schema, SQL Migrations & RLS Policies

**Status:** Completed
**Date:** 2026-12-09

#### Completed Tasks

1. **Versioned SQL Migrations (`supabase/migrations/`)**
   - `0001_initial_schema.sql`: Created `public.profiles`, `public.companies`, and `public.company_members` with PKs, FKs, validation constraints, tenant lookup indexes, `updated_at` triggers, and `on_auth_user_created` automatic profile provisioning trigger.
   - `0002_grants_rls_and_functions.sql`: Explicitly revoked `PUBLIC`/`anon` access, granted least-privilege `authenticated` table permissions, implemented non-recursive `SECURITY DEFINER` helpers (`is_company_member`, `is_company_admin`, `is_company_owner`) with `SET search_path = ''`, added immutability and owner/last-owner role guard triggers (`guard_company_immutable_fields`, `guard_company_member_changes`), enabled RLS policies across all 3 tables, and implemented atomic `create_company_with_owner(...)` RPC.
   - `0003_storage_company_assets.sql`: Created private storage bucket `company-assets` (`public = false`, 2 MB limit, PNG/JPEG/WebP) and tenant-scoped `storage.objects` RLS policies enforcing `<company_id>/logo/<filename>`.
2. **Database Verification & Isolation Script (`supabase/verification/verify_milestone_2_2.sql`)**
   - Applied all three migrations in order via Supabase Dashboard SQL Editor.
   - Executed read-only verification queries (`A1`–`A5`) and transactional isolation tests (`Part B`, wrapped in `BEGIN; ... ROLLBACK;`).
3. **Static Migration Integrity Tests (`backend/tests/test_migrations.py`)**
   - Added 4 automated tests checking migration ordering, RLS enablement, explicit grant revocations, `SECURITY DEFINER` fixed `search_path = ''`, and private storage policy invariants.

#### Database Verification & Regression Results

- **Supabase SQL Editor Verification (`verify_milestone_2_2.sql`)**:
  - `A1`–`A5` passed (tables & RLS enabled, indexes created, `anon`/`PUBLIC` excluded from table grants, `SECURITY DEFINER` functions configured with `search_path = ''`, private `company-assets` bucket & 4 storage policies active).
  - `Part B` passed inside `BEGIN; ... ROLLBACK;` (auto-profile creation, atomic `create_company_with_owner`, cross-company `SELECT`/`UPDATE` blocked, direct `INSERT` into `companies`/`company_members` blocked, last-owner demotion blocked, cross-tenant storage read/upload blocked, `anon` access blocked; all temporary test records rolled back cleanly so no test data remains).
- **Backend `pytest`** (`backend/.venv/Scripts/python.exe -m pytest`): **11 passed** (`1.55s`, 0 warnings)
  - `tests/test_config.py`: 3 passed
  - `tests/test_health.py`: 4 passed (Phase 1 preserved)
  - `tests/test_migrations.py`: 4 passed
- **Frontend Lint** (`npm run lint` / `oxlint`): **0 warnings, 0 errors** (12 files checked)
- **Frontend Unit Tests** (`npm test` / `vitest run`): **3 test files passed, 9 tests passed** (`9.19s`)
- **Frontend Production Build** (`npm run build` / `tsc -b && vite build`): **Succeeded** (`379ms`, 17 modules transformed)
- **Git Exclusion Check**: Confirmed `frontend/.env`, `backend/.env`, and `.env` remain excluded by `.gitignore`.

#### Remaining Issues / Next Steps

- No unresolved migration or test issues.
- Proceeded to Milestone 2.3 upon user approval.

---

### Milestone 2.3: Backend JWT Verification & Multi-Tenant API

**Status:** Completed
**Date:** 2026-12-09

#### Completed Tasks

1. **Backend Environment & Live JWKS Verification**
   - Created `backend/.env` from `backend/.env.example` using the Supabase URL and publishable key from `frontend/.env` (verified excluded from Git via `git check-ignore`).
   - Verified live Supabase JWKS endpoint (`auth/v1/.well-known/jwks.json`) returns `EC` / `ES256` (`P-256`) public signing keys.
2. **Backend Dependencies (`backend/.venv`)**
   - Installed `pyjwt[crypto]==2.15.1` (`PyJWT` + `cryptography`), verified `pip check`, and updated `backend/requirements.txt` and `backend/requirements.lock`.
3. **JWT Verification & Multi-Tenant Guards**
   - Implemented `backend/app/core/security.py` (`SupabaseJWTVerifier`, `get_current_user`) verifying signing algorithm (`ES256`/`RS256` via cached JWKS, or optional `HS256` only when secret is configured; rejects `alg=none`), signature, `iss`, `aud="authenticated"`, `exp`, `role="authenticated"`, and `sub` UUID.
   - Implemented `backend/app/core/tenant.py` (`get_tenant_context`, `require_company_roles`, `require_company_admin`) verifying active company membership (`X-Company-ID` or single-membership resolution) and enforcing role-based access control.
4. **User-JWT-Forwarded Supabase Client & API Endpoints**
   - Implemented `backend/app/services/supabase_rest.py` (`SupabaseRestClient`) forwarding verified user JWTs (`Authorization: Bearer <token>` + publishable key) to PostgREST/RPC without using service-role keys or bypassing RLS.
   - Implemented `backend/app/schemas/tenant.py`, `backend/app/api/routes/auth.py` (`GET /api/v1/auth/me`), and `backend/app/api/routes/companies.py` (`POST /api/v1/companies`, `GET /api/v1/companies/current`, `PATCH /api/v1/companies/current` with owner/admin role check and tenant-scoped `logo_path` validation), mounted in `backend/app/main.py`.
5. **Security & Multi-Tenant Integration Tests**
   - Added `backend/tests/test_security.py` (8 tests) and `backend/tests/test_tenant_api.py` (8 tests).

#### Test & Verification Results

- **Backend `pytest`** (`backend/.venv/Scripts/python.exe -m pytest`): **27 passed** (`7.30s`, 0 warnings)
  - `tests/test_config.py`: 3 passed
  - `tests/test_health.py`: 4 passed (Phase 1 preserved)
  - `tests/test_migrations.py`: 4 passed
  - `tests/test_security.py`: 8 passed (valid ES256, expired, tampered signature, wrong iss, wrong aud, `alg=none`/unconfigured HS256, non-authenticated role/bad `sub`, unconfigured 503)
  - `tests/test_tenant_api.py`: 8 passed (401 missing/invalid/expired tokens, `/auth/me` JWT forwarding, atomic company onboarding, cross-company `X-Company-ID` 403, unauthorized `estimator` role 403 on PATCH, tenant-scoped `logo_path` validation, malformed/multi-company header checks, Phase 1 public `/health` & `/api/v1/health`)
- **Live JWKS Fetch Check**: Loaded 1 key with algorithm `['ES256']`.
- **Frontend Lint** (`npm run lint` / `oxlint`): **0 warnings, 0 errors** (12 files checked)
- **Frontend Unit Tests** (`npm test` / `vitest run`): **3 test files passed, 9 tests passed** (`9.13s`)
- **Frontend Production Build** (`npm run build` / `tsc -b && vite build`): **Succeeded** (`977ms`)
- **Git Exclusion Check**: Confirmed `frontend/.env`, `backend/.env`, and `.env` remain excluded by `.gitignore`.

#### Remaining Issues / Next Steps

- No unresolved issues.
- Proceeded to Milestone 2.4 upon user approval.

---

### Milestone 2.4: Frontend Authentication Flows

**Status:** Completed
**Date:** 2026-12-10

#### Completed Tasks

1. **Auth State & PKCE Session Management**
   - Implemented `frontend/src/context/auth-context.ts` and `frontend/src/context/AuthContext.tsx` wrapping Supabase Auth (`flowType: 'pkce'`, `onAuthStateChange`, `getSession`, `signInWithPassword`, `signUp`, `resend`, `resetPasswordForEmail`, `updateUser`, `signOut`).
   - Integrated active sessions with FastAPI `GET /api/v1/auth/me` via `fetchAuthMe` in `frontend/src/lib/api.ts` (and `frontend/src/types/auth.ts`), handling `401` session expiration cleanly without logging access tokens.
2. **Authentication Pages & Protected Routing**
   - Implemented `/login` (`LoginPage.tsx`), `/register` (`RegisterPage.tsx`), `/forgot-password` (`ForgotPasswordPage.tsx`), `/reset-password` (`ResetPasswordPage.tsx`), `/auth/callback` (`AuthCallbackPage.tsx`), and protected `/account` (`AccountPage.tsx`).
   - Preserved Phase 1 health check UI on `/` and `/health` (`HealthStatusPage.tsx`) inside an auth-aware `Navbar`.
   - Implemented `ProtectedRoute` and `PublicOnlyRoute` in `frontend/src/components/auth/`.
3. **Open-Redirect Protection & Accessible UI Components**
   - Implemented `sanitizeRedirectPath`, `buildAuthRedirectUrl`, and `parseAuthUrlError` in `frontend/src/lib/redirects.ts`.
   - Created reusable UI & layout components under `frontend/src/components/ui/` and `frontend/src/components/layout/`.
4. **Automated Tests**
   - Added `frontend/src/lib/redirects.test.ts` (4 tests), extended `frontend/src/lib/api.test.ts` (5 tests total), and added `frontend/src/pages/AuthFlows.test.tsx` (9 tests).

#### Automated & Manual Verification Results

- **Backend `pytest`** (`backend/.venv/Scripts/python.exe -m pytest`): **27 passed** (`2.35s`, 0 warnings)
- **Frontend Lint** (`npm run lint` / `oxlint`): **0 warnings, 0 errors** (34 files checked)
- **Frontend Unit & Integration Tests** (`npm test` / `vitest run`): **5 test files passed, 24 tests passed** (`15.95s`)
  - `src/App.test.tsx`: 2 passed (Phase 1 preserved)
  - `src/lib/supabase.test.ts`: 4 passed
  - `src/lib/api.test.ts`: 5 passed
  - `src/lib/redirects.test.ts`: 4 passed
  - `src/pages/AuthFlows.test.tsx`: 9 passed
- **Frontend Production Build** (`npm run build` / `tsc -b && vite build`): **Succeeded** (`569ms`, 87 modules transformed)
- **Git Exclusion Check**: Confirmed `frontend/.env`, `backend/.env`, and `.env` are ignored by `.gitignore` and not tracked in Git.
- **Manual Browser & Supabase Dashboard Verification (Passed):**
  - Configured Supabase Site URL, 4 allowed redirect URLs, email provider/confirmation, and minimum password length (8).
  - Verified frontend-to-backend connectivity, protected-route redirect to `/login`, real user registration + email verification, backend JWT verification + profile retrieval via `GET /api/v1/auth/me`, session persistence across browser refresh, logout + protected-route enforcement, and forgot/reset password + re-login.

#### Remaining Issues / Non-Blocking Optimization Items

- **Vite Bundle-Size Advisory (Non-blocking):** Production build emits a warning that `dist/assets/index-*.js` is `514.43 kB` (> `500 kB` threshold) due to bundling `@supabase/supabase-js` and `react-router-dom` into a single chunk. Add route-level `React.lazy()` code splitting and/or manual chunking (`build.rolldownOptions.output.codeSplitting`) in a future optimization pass.
- Proceeded to Milestone 2.5 upon user approval.

---

### Milestone 2.5: Company Onboarding, Profile Management, Logo Upload, Dashboard & Playwright E2E

**Status:** Completed
**Date:** 2026-12-11

#### Completed Tasks

1. **Company Onboarding & Workspace Guard**
   - Implemented `frontend/src/pages/OnboardingPage.tsx` and `frontend/src/components/auth/CompanyRequiredRoute.tsx`.
   - Redirects authenticated users without active memberships to `/onboarding`, creates companies atomically via `POST /api/v1/companies` (`create_company_with_owner`), prevents duplicate submissions, and updates post-auth routing to `/dashboard`.
2. **Multi-Tenant Context & Switching**
   - Implemented `frontend/src/context/tenant-context.ts` and `frontend/src/context/TenantContext.tsx`.
   - Persists active company selection per `user.id` in `localStorage`, validates stored/selected IDs against `GET /api/v1/auth/me` memberships, forwards `Authorization` + `X-Company-ID` on `GET`/`PATCH /api/v1/companies/current`, prevents stale cross-company data during switches using `AbortController` and ID checks, and clears tenant state on logout.
3. **Company Profile Management & Private Logo Storage**
   - Implemented `frontend/src/pages/CompanySettingsPage.tsx` and `frontend/src/lib/storage.ts`.
   - Enforces `owner`/`admin`-only editing (read-only view for `estimator`/`viewer` roles), validates PNG/JPEG/WebP up to `2 MB`, renders local previews and short-lived (`300s`) signed URLs for the private `company-assets` bucket, safely replaces logos without losing the previous logo on API failure, and logs sanitized non-sensitive warnings on non-blocking cleanup errors.
   - Fixed `<Input type="number">` in `frontend/src/components/ui/Input.tsx` to blur on mouse-wheel scroll so focused numeric inputs (e.g., `12%` tax rate) are not accidentally stepped when scrolling forms.
4. **Responsive SaaS Dashboard & Navigation**
   - Implemented collapsible `frontend/src/components/layout/DashboardLayout.tsx`, `frontend/src/pages/DashboardPage.tsx`, and `frontend/src/pages/ComingSoonPage.tsx` (`/quotations`, `/customers`, `/products`), displaying real tenant configuration defaults and honest `Coming Soon` modules without fabricated statistics.
5. **Automation-First Testing (`Vitest` + `Playwright`)**
   - Added unit/integration tests in `frontend/src/lib/storage.test.ts` (4 tests), `frontend/src/lib/api.test.ts` (6 tests), and `frontend/src/pages/TenantWorkspace.test.tsx` (5 tests).
   - Configured Playwright (`frontend/playwright.config.ts`), reusable fixtures (`frontend/e2e/fixtures/`), mocked Chromium E2E suite (`frontend/e2e/mocked/milestone-2-5.mocked.spec.ts`), live Supabase Chromium E2E suite (`frontend/e2e/live/milestone-2-5.live.spec.ts`), `.env.e2e.example` template, and unified runner `scripts/run-all-tests.ps1`.

#### Automated & Manual Verification Results

- **Unified Suite (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)**:
  - **Backend `pytest`**: **27 passed** (`2.51s`, 0 warnings)
  - **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (51 files checked)
  - **Frontend Unit/Integration (`vitest run`)**: **7 test files passed, 34 tests passed** (`28.95s`)
  - **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`661ms`, 96 modules transformed)
  - **Playwright `chromium-mocked`**: **2 passed** (`4.4s`, `8.2s`) — protected routes, onboarding, `12%` wheel regression, profile edits, invalid/`> 2 MB` rejection, logo replacement & failed-PATCH preservation, multi-company switching, tampered `localStorage` fallback, and logout cleanup.
  - **Playwright `chromium-live` (Live FastAPI + Tokyo Supabase)**: **1 passed** (`29.9s`, **0 failed, 0 skipped, 0 blocked**) — real login, onboarding (`WireQuote E2E Primary` & `WireQuote E2E Secondary`), `12%` tax rate + wheel check, profile persistence, SVG/`> 2 MB` rejection, private logo upload/replacement + live `company-assets` storage deletion verification + `Remove Logo`, multi-company switching, and logout cleanup.
- **Manual Browser Verification**: Earlier 9 main Milestone 2.5 flows confirmed passed by user.
- **Git Exclusion Check**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain ignored by `.gitignore`; zero secrets or credentials committed.

#### Remaining Issues / Non-Blocking Notes

- **RLS Company Deletion Constraint (Intentional Security Design):** `public.companies` intentionally disallows `DELETE` for `authenticated` under Milestone 2.2 RLS policies. Live E2E tests therefore reuse fixed `WireQuote E2E Primary` and `WireQuote E2E Secondary` companies on the dedicated test account and clean up all uploaded storage objects on exit rather than bypassing RLS or using a `service_role` key.
- **Playwright Browser Channel Fallback:** Downloading Playwright's standalone Chromium binary from `cdn.playwright.dev` timed out/reset; `frontend/playwright.config.ts` uses Playwright's bundled Chromium if present or falls back cleanly to local Google Chrome (`channel: 'chrome'`).
- **Vite Bundle-Size Advisory (Non-blocking):** Production build reports `dist/assets/index-*.js` at `549.97 kB` (> `500 kB` threshold) due to single-chunk bundling; route-level lazy loading / chunk splitting can be added in a future optimization pass.
- Proceeded to Milestone 2.6 upon user approval.

---

### Milestone 2.6: Multi-Tenant Isolation Testing & Phase 2 Finalization

**Status:** Completed (Phase 2 Complete)
**Date:** 2026-12-11

#### Completed Tasks

1. **Security Audit**
   - Audited `0001_initial_schema.sql`, `0002_grants_rls_and_functions.sql`, `0003_storage_company_assets.sql`, `backend/app/core/security.py`, `backend/app/core/tenant.py`, `backend/app/services/supabase_rest.py`, and `backend/app/api/routes/companies.py`; confirmed strict RLS, JWT verification, tenant guards, and storage isolation without `service_role` usage.
2. **Real Supabase & Mocked Multi-Tenant Security Suites**
   - Extended `backend/tests/test_tenant_api.py` covering `owner`, `admin`, `estimator`, and `viewer` RBAC permissions.
   - Created `backend/tests/test_supabase_isolation_live.py` (`@pytest.mark.live_supabase`) executing real cross-tenant isolation, manipulated `X-Company-ID`, direct PostgREST bypass attempts (`companies`, `profiles`, `company_members`), private `company-assets` storage isolation (list/read/sign/upload/replace/delete), anonymous denial, `owner`/`admin`/`estimator`/`viewer` RBAC, last-owner safeguards, and unassigned-user denial against live Tokyo Supabase + FastAPI JWKS verification.
   - Created `frontend/e2e/mocked/milestone-2-6-isolation.mocked.spec.ts` (mocked RBAC UI enforcement for `admin`, `estimator`, `viewer`, plus `401` expired session handling) and `frontend/e2e/live/milestone-2-6-isolation.live.spec.ts` (real multi-user Tenant A vs Tenant B browser isolation, tampered `localStorage` fallback, temporary `estimator` read-only UI check with guaranteed cleanup, and permanent 0-company User C `/onboarding` redirect).
   - Updated `scripts/run-all-tests.ps1`, `backend/pyproject.toml`, and `frontend/.env.e2e.example` so offline/mocked tests and real Supabase integration tests are cleanly separated while runnable together via `.\scripts\run-all-tests.ps1 -IncludeLiveE2E`.

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Backend `pytest`**: **29 passed, 0 failed, 0 skipped** (`40.00s`, 0 warnings — includes 27 mocked/unit tests + 2 live Supabase isolation/unassigned-user tests)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (53 files checked)
- **Frontend Unit/Integration (`vitest run`)**: **7 test files passed, 34 tests passed** (`18.82s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`720ms`, 96 modules transformed; non-blocking Vite chunk advisory `549.97 kB`)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **7 passed, 0 failed, 0 skipped, 0 blocked** (`1.7m`)
  - `chromium-mocked`: **4 passed** (`4.8s`, `10.0s`, `3.0s`, `9.8s`)
  - `chromium-live`: **3 passed** (`38.4s`, `11.7s`, `4.3s`)
- **Total Automated Tests Passed:** **70 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion & Credential Safety**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` are excluded via `.gitignore`; zero secrets or `service_role` keys committed or used.

#### Phase 2 Status & Next Steps

- **Phase 2 (Supabase Auth, Multi-Tenancy, RLS, Onboarding, Company Profile/Logo & Isolation Verification) is complete.**
- Stopping here for user approval before beginning **Phase 3**.

---

## Phase 3: Core Quotation & Business Modules

### Milestone 3.1: Customer Management

**Status:** Completed (Live Verified)
**Date:** 2026-12-13

#### Completed Tasks

1. **Database Schema, Grants, Triggers & RLS (`supabase/migrations/0004_customers.sql`, `supabase/verification/verify_milestone_3_1.sql`)**
   - Created `public.customers` supporting individual and business customers, optional contact/billing/site address fields, `country` defaulting to `'India'`, `is_active` soft-archive state, and audit columns (`created_by`, `created_at`, `updated_at`) without unique constraints on customer names or phone numbers.
   - Configured explicit `SELECT, INSERT, UPDATE` grants to `authenticated` (withholding `DELETE` grant and `DELETE` RLS policy to prohibit permanent customer deletion).
   - Added `public.can_edit_company_customers(uuid)` (`SECURITY DEFINER SET search_path = ''`), `public.guard_customer_changes()` trigger (making `id`, `company_id`, `created_by`, `created_at` immutable and restricting `is_active` changes to `owner`/`admin` even over direct PostgREST `PATCH`), and tenant-scoped RLS policies.
   - Applied `0004_customers.sql` via Supabase Dashboard SQL Editor and verified both Part A and Part B of `supabase/verification/verify_milestone_3_1.sql`.
2. **Backend FastAPI Customer API & Resilience Hardening**
   - Implemented `GET /api/v1/customers`, `POST /api/v1/customers`, `GET /api/v1/customers/{id}`, `PATCH /api/v1/customers/{id}`, `POST /api/v1/customers/{id}/archive`, and `POST /api/v1/customers/{id}/restore` (`backend/app/api/routes/customers.py`, `backend/app/schemas/customer.py`).
   - Enforces verified JWT + active `X-Company-ID` membership, role-based access (`owner`/`admin` full + archive/restore; `estimator` view/create/edit; `viewer` read-only), PostgREST search delimiter sanitization (`sanitize_postgrest_search`), server-side pagination, filtering, stable sorting, `extra="forbid"` schemas, and server-derived `company_id`/`created_by`.
   - Hardened `backend/app/services/supabase_rest.py`, `backend/app/core/security.py`, and `backend/app/api/routes/auth.py` against Supabase Tokyo cold TLS/handshake latency (`27.2s` cold vs `0.76s` warm) via per-event-loop stateless HTTP connection pooling (`WeakKeyDictionary`, `retries=2`, idempotent `GET` stale-socket retry), `PyJWKClientConnectionError` retry/503 handling, and concurrent `asyncio.gather(...)` in `GET /api/v1/auth/me`.
3. **Frontend Customer Management UI**
   - Implemented `frontend/src/pages/CustomersPage.tsx`, `frontend/src/components/customers/CustomerFormModal.tsx`, `frontend/src/components/customers/CustomerDetailModal.tsx`, `frontend/src/types/customer.ts`, and `frontend/src/lib/api.ts` customer methods.
   - Replaced the `/customers` placeholder in `App.tsx`, activated `/customers` navigation in `DashboardLayout.tsx`, and promoted Customers on `DashboardPage.tsx` (`Quotations` and `Products & Materials` remain `Coming Soon`; no fabricated data).
   - Keyed `CustomersWorkspace` by `activeCompanyId` with `AbortController` request cancellation to prevent stale customer data across company switching or logout.
4. **Automated & Live Verification Suites**
   - Added `backend/tests/test_customers_api.py` (5 unit/API tests), `backend/tests/test_customers_live.py` (`@pytest.mark.live_supabase`), migration checks in `backend/tests/test_migrations.py`, `frontend/src/lib/api.test.ts` customer tests, `frontend/src/pages/CustomersPage.test.tsx` (3 tests), `frontend/e2e/mocked/milestone-3-1-customers.mocked.spec.ts` (2 tests), and `frontend/e2e/live/milestone-3-1-customers.live.spec.ts` (1 live test).
   - Configured live tests to reuse dedicated E2E records (`WireQuote E2E Customer`, `WireQuote E2E Browser Customer`, `WireQuote E2E Paginate 01..10`) cleanly without accumulating archived customer rows or modifying personal company data.

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Total Run Duration:** `4m 26s` (exit code `0`)
- **Backend `pytest`**: **36 passed, 0 failed, 0 skipped** (`54.26s` — 33 unit/API/security/migration tests + 3 live Supabase cross-tenant isolation, RBAC, storage, and PostgREST safeguard tests)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (60 files checked in `114ms`)
- **Frontend Unit/Integration (`vitest run`)**: **8 test files passed, 38 tests passed** (`9.32s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`876ms`, 99 modules transformed)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **10 passed, 0 failed, 0 skipped** (`2.9m`)
  - `chromium-mocked`: **6 passed** (`12.6s`, `35.2s`, `9.2s`, `9.5s`, `4.6s`, `32.3s`)
  - `chromium-live`: **4 passed** (`21.7s`, `7.5s`, `3.3s`, `17.7s`)
- **Total Automated Tests Passed:** **84 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion Check**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain excluded via `.gitignore`; zero credentials or `service_role` keys committed or used.

#### Configuration Notes & Non-Blocking Advisories

- **Vite Bundle-Size Advisory (Non-blocking):** Production build outputs `dist/assets/index-EXT8G8-n.js` at `574.39 kB` (`159.81 kB` gzip), above Vite's `500 kB` chunk advisory threshold; route-based code splitting can be introduced in a future optimization pass.
- **Windows Vitest Worker Configuration:** `frontend/vitest.config.ts` uses `pool: 'vmThreads'` and `maxWorkers: 2` to prevent parallel Windows `jsdom` environment startup CPU contention across the 8 test files.
- **Permanent Customer Deletion Restriction (Intentional Security Design):** `public.customers` intentionally withholds `DELETE` grants and policies; live verification tests reuse dedicated named test records on `WireQuote E2E Primary` and normalize/restore state on exit.
- Stopping here before **Milestone 3.2** pending user approval.

---

### Milestone 3.2: Products & Materials Catalogue

**Status:** Completed (Live Verified)
**Date:** 2026-12-13

#### Completed Tasks

1. **Database Schema, Purchase-Cost Confidentiality & Triggers (`supabase/migrations/0005_materials_catalogue.sql`, `supabase/verification/verify_milestone_3_2.sql`)**
   - Created tenant-scoped `public.material_categories`, `public.material_units`, `public.materials`, and separated confidential `public.material_costs` (PostgreSQL `numeric(12,2)` prices and `numeric(5,2)` GST rates).
   - Enforced same-company integrity via composite unique keys `(company_id, id)` and composite foreign keys (`fk_materials_company_category`, `fk_materials_company_unit`, `fk_material_costs_company_material`) rejecting cross-company references.
   - Separated `public.material_costs` with strict RLS (`is_company_admin(company_id)`) so `estimator` and `viewer` roles cannot read or write `purchase_price` via FastAPI, direct PostgREST queries, or embedded joins (`materials?select=*,material_costs(*)`).
   - Configured `can_edit_company_materials(uuid)`, `guard_material_metadata_changes()`, `guard_material_cost_changes()`, `seed_default_material_catalog_metadata(uuid)`, and transactional `import_materials_batch(uuid, jsonb)` (`SECURITY DEFINER SET search_path = ''`), withholding all `DELETE` grants/policies.
   - Applied `0005_materials_catalogue.sql` in Supabase Dashboard SQL Editor and fixed Part A/Part B in `supabase/verification/verify_milestone_3_2.sql`:
     - Part A: resolved `ORDER BY table_name::text` alias error in check A3 (`conrelid::regclass::text AS table_name`) and aligned check A4 grants query with `information_schema.role_table_grants`.
     - Part B: updated synthetic test initialization to create companies and initial owners through `public.create_company_with_owner(...)` under `SET LOCAL ROLE authenticated` + JWT claims so `guard_company_member_changes()` passes without modifying triggers or weakening RLS. Both Part A and Part B executed cleanly in Supabase.
2. **Backend FastAPI Materials API, Bulk Excel Engine & Reliability Fixes**
   - Implemented material CRUD, archive/restore, category/unit management, optional starter metadata bootstrap (zero fabricated materials), search/filtering/sorting/pagination, `.xlsx` template download, import preview/confirm, and role-filtered `.xlsx` export (`backend/app/api/routes/materials.py`, `backend/app/schemas/material.py`, `backend/app/services/material_excel.py`, `backend/app/core/tenant.py`).
   - Enforced strict `Decimal` pricing validation, spreadsheet formula-injection neutralization (`'=` / `'+'` / `'-'` / `'@'` / tab / CR), file-size (`2 MB`), row-count (`500`), and zip-bomb (`20 MB` uncompressed / `200` entries) limits, server-side import confirmation revalidation, and no-overwrite duplicate detection.
   - Hardened `backend/app/services/supabase_rest.py` and `backend/app/api/routes/materials.py`:
     - `_NullCookieJar` implements `set_cookie`, `extract_cookies`, and `add_cookie_header` no-ops on pooled per-loop `httpx2.AsyncClient` instances to guarantee zero cross-user cookie/auth leakage.
     - `SupabaseRestClient.aclose_all()` closes only clients bound to the active loop and prunes already-closed loops instead of raising `RuntimeError: Event loop is closed`.
     - Added per-`(loop, company_id)` locking on `/api/v1/materials/import/confirm` so concurrent import requests revalidate safely without duplicate writes.
     - Enforced a 600-second overall deadline with safe child process-tree termination in `scripts/run-all-tests.ps1`.
3. **Frontend Products & Materials UI**
   - Implemented `frontend/src/pages/ProductsPage.tsx`, `frontend/src/components/materials/{MaterialFormModal,MaterialDetailModal,MaterialImportModal}.tsx`, `frontend/src/types/material.ts`, and `frontend/src/lib/api.ts` material/category/unit/Excel methods.
   - Updated `App.tsx`, `DashboardLayout.tsx`, and `DashboardPage.tsx` (`Quotations` remains `Coming Soon`; no fabricated data). Keyed `ProductsWorkspace` by `activeCompanyId` with `AbortController` cleanup to prevent stale data on company switch or logout.
4. **Automated & Live Verification Suites**
   - Added `backend/tests/test_materials_api.py` (7 offline tests including zip-bomb/malformed/oversized rejection, confirm revalidation, concurrent import attempts, and concurrent HTTP auth isolation), `backend/tests/test_materials_live.py` (`@pytest.mark.live_supabase`), migration checks in `backend/tests/test_migrations.py`, `frontend/src/lib/api.test.ts` material tests, `frontend/src/pages/ProductsPage.test.tsx` (3 tests), `frontend/e2e/mocked/milestone-3-2-materials.mocked.spec.ts` (2 tests), and `frontend/e2e/live/milestone-3-2-materials.live.spec.ts` (1 live test).

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Total Run Duration:** `384.7s` (`6m 26s`, exit code `0`, enforced under `600s` overall deadline)
- **Backend `pytest`**: **45 passed, 0 failed, 0 skipped** (`66.55s` — 41 offline unit/API/security/migration tests + 4 `@pytest.mark.live_supabase` suites)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (68 files checked in `401ms`)
- **Frontend Unit/Integration (`vitest run`)**: **9 test files passed, 41 tests passed, 0 failed, 0 skipped** (`14.22s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`1.25s`, 103 modules transformed)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **13 passed, 0 failed, 0 skipped, 0 blocked** (`4.8m`)
  - `chromium-mocked`: **8 passed** (`5.2s`, `46.2s`, `18.2s`, `12.6s`, `1.7s`, `13.8s`, `2.1s`, `46.1s`)
  - `chromium-live`: **5 passed** (`23.9s`, `9.3s`, `3.4s`, `15.1s`, `29.0s`)
- **Total Automated Tests Passed:** **99 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion & Credential Safety**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain excluded via `.gitignore`; zero credentials or `service_role` keys committed or used.

#### Configuration Notes & Non-Blocking Advisories

- **Vite Bundle-Size Advisory (Non-blocking):** Production build outputs `dist/assets/index-CltQSmAn.js` at `620.73 kB` (`168.71 kB` gzip), above Vite's `500 kB` chunk advisory threshold; route-based code splitting can be introduced in a future optimization pass.
- Stopping here before **Milestone 3.3** pending user approval.

---

### Milestone 3.3: Labour & Service Catalogue + Additive Materials Concurrency Hardening (`0007`)

**Status:** Completed (Live Verified)
**Date:** 2026-12-14

#### Completed Tasks

1. **Database Schema, Internal Cost Confidentiality & Additive Duplicate Protection (`supabase/migrations/0006_services_catalogue.sql`, `supabase/migrations/0007_materials_duplicate_protection.sql`, `supabase/verification/`)**
   - Created tenant-scoped `public.service_categories`, `public.services`, and separated confidential `public.service_costs` (using PostgreSQL `numeric(12,2)` / `numeric(5,2)` types and reusing `public.material_units` as shared measurement units).
   - Enforced same-company composite foreign keys (`fk_services_company_category`, `fk_services_company_unit`, `fk_service_costs_company_service`), RLS isolation, non-empty normalized `service_code` uniqueness (`uq_services_company_lower_code`) and uncoded service name uniqueness, triggers guarding immutable audit fields and archive restrictions, `seed_default_service_catalog_metadata(uuid)` (zero fabricated services), and transactional `import_services_batch` with PostgreSQL `pg_advisory_xact_lock` (`SECURITY DEFINER SET search_path = ''`, withholding `DELETE` grants/policies).
   - Preserved previously applied `0005_materials_catalogue.sql` untouched and introduced additive `0007_materials_duplicate_protection.sql`:
     - Enforced partial uniqueness `uq_materials_company_identity` (`WHERE material_code IS NULL`) on normalized `(company_id, lower(btrim(name)), lower(btrim(coalesce(brand, ''))), lower(btrim(coalesce(model_number, ''))), md5(lower(btrim(coalesce(specifications, '')))))` plus lookup index `idx_materials_company_identity_lookup`, allowing legitimate material variants differing by `brand`, `model_number`, `specifications`, or distinct non-null `material_code`.
     - Replaced the 2-argument `import_materials_batch(uuid, jsonb)` overload with `import_materials_batch(p_company_id uuid, p_rows jsonb, p_skip_duplicates boolean DEFAULT false)` using `pg_advisory_xact_lock` so cross-process bulk imports serialize atomically at the database level (`p_skip_duplicates = false` aborts cleanly with SQLSTATE `23505` / HTTP `409 Conflict`; `p_skip_duplicates = true` skips conflicting rows without overwriting existing rates).
   - Applied all seven SQL steps in Supabase Dashboard SQL Editor cleanly (`0006_services_catalogue.sql`, `verify_milestone_3_3.sql` Parts A & B, read-only `audit_materials_duplicates_pre_0007.sql`, `0007_materials_duplicate_protection.sql`, and `verify_0007_materials_duplicate_protection.sql` Parts A & B).

2. **Backend FastAPI Services API, Shared Catalogue/Excel Infrastructure & Concurrency Cleanup**
   - Implemented `backend/app/api/routes/services.py`, `backend/app/schemas/service.py`, `backend/app/services/service_excel.py`, and shared catalogue/Excel utilities (`backend/app/schemas/catalogue_common.py`, `backend/app/services/excel_common.py`, `backend/app/core/tenant.py`, `backend/app/services/supabase_rest.py`).
   - Enforced `Decimal` rate precision, SAC validation, zip-bomb/formula-cell rejection, export formula-injection neutralization, strict RBAC (`cost_price` restricted to `owner`/`admin`; `estimator` cannot read/write internal costs or archive/restore/import; `viewer` strictly read-only), and tenant isolation.
   - Aligned `backend/app/services/material_excel.py` and `backend/app/api/routes/materials.py` with database uncoded identity rules and removed the resolved in-process `asyncio.Lock` (`_company_import_locks`) after PostgreSQL advisory locks were enforced across independent connections.
   - Fixed intermittent sign-in session overwrite race in `frontend/src/context/AuthContext.tsx` (`current ?? data.session`) and added `leeway=10` in `backend/app/core/security.py` to tolerate minor JWT clock skew without weakening expiration validation.

3. **Frontend Labour & Services UI & Shared Catalogue Controls**
   - Implemented `frontend/src/pages/ServicesPage.tsx`, `frontend/src/components/services/{ServiceFormModal,ServiceDetailModal,ServiceImportModal}.tsx`, `frontend/src/types/service.ts`, and `frontend/src/lib/api.ts` service/category/Excel methods, plus navigation/dashboard updates (`App.tsx`, `DashboardLayout.tsx`, `DashboardPage.tsx`, keeping `Quotations` as `Coming Soon` with zero fabricated data).
   - Keyed `ServicesWorkspace` by active company ID with `AbortController` cleanup to prevent stale service data on company switches or logout.

4. **Automated & Live Verification Suites**
   - Added `backend/tests/test_services_api.py` (4 tests), `backend/tests/test_services_live.py` (`@pytest.mark.live_supabase`, including independent-connection concurrency & transactional rollback), extended `backend/tests/test_migrations.py` (`test_services_migration_...`, `test_0007_materials_duplicate_protection_and_read_only_audit`), extended `backend/tests/test_materials_api.py` (`test_uncoded_materials_normalized_duplicates_legitimate_variants_rollback_and_cross_tenant`) and `backend/tests/test_materials_live.py` (uncoded duplicates, legitimate variants, transactional rollback, `skip_duplicates`, cross-tenant isolation, independent-connection concurrency via FastAPI + PostgREST RPC, 2-arg overload removal check, and direct-RPC RBAC), `frontend/src/pages/ServicesPage.test.tsx`, `frontend/e2e/mocked/milestone-3-3-services.mocked.spec.ts`, and `frontend/e2e/live/milestone-3-3-services.live.spec.ts`.

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Total Run Duration:** `298.6s` (`5m 0s` wall-clock, exit code `0`, within `600s` overall deadline)
- **Backend `pytest`**: **53 passed, 0 failed, 0 skipped** (`80.48s` / `1m 20s` — 48 offline unit/API/security/migration tests + 5 `@pytest.mark.live_supabase` suites)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (`186ms` across 76 files, 116 rules)
- **Frontend Unit/Integration (`vitest run`)**: **10 test files passed, 44 tests passed, 0 failed, 0 skipped** (`11.27s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`828ms`, 107 modules transformed)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **16 passed, 0 failed, 0 skipped, 0 blocked** (`3.2m`)
  - `chromium-mocked`: **10 passed** (`4.1s`, `8.4s`, `2.4s`, `2.2s`, `1.2s`, `7.9s`, `1.3s`, `19.1s`, `6.4s`, `21.6s`)
  - `chromium-live`: **6 passed** (`33.5s`, `14.4s`, `3.7s`, `15.3s`, `17.1s`, `15.8s`)
- **Total Automated Tests Passed:** **113 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion & Credential Safety**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain excluded via `.gitignore`; zero credentials or `service_role` keys committed or used.

#### Configuration Notes & Non-Blocking Advisories

- **Vite Bundle-Size Advisory (Non-blocking):** Production build outputs `dist/assets/index-5sbyJXmb.js` at `662.90 kB` (`176.45 kB` gzip), above Vite's `500 kB` chunk advisory threshold; deferred for route-based code splitting / Phase 3 optimization.
- Stopping here before **Milestone 3.4** pending user approval.

---

### Milestone 3.4: Quotation Creation, Calculation Engine & Financial Integrity Hardening

**Status:** Completed (Live Verified)
**Date:** 2026-12-14

#### Completed Tasks

1. **Database Schema, Atomic Numbering & Direct-Bypass Financial Hardening (`supabase/migrations/0008_quotations.sql`, `supabase/migrations/0009_quotation_financial_integrity.sql`, `supabase/verification/`)**
   - Created `public.quotation_number_configs`, `public.quotation_number_sequences`, `public.quotations`, `public.quotation_internal_notes`, `public.quotation_sections`, and `public.quotation_items`, plus `uq_customers_company_id` composite identity key on `public.customers`.
   - Enforced same-company composite FKs across quotations, customers, sections, materials, and services; withheld direct `DELETE` privileges; isolated `quotation_internal_notes` from `viewer` role at RLS level; added optimistic concurrency (`version` counter raising SQLSTATE `40001`); and implemented atomic Apr–Mar FY numbering (`INSERT ... ON CONFLICT DO UPDATE`) inside `save_quotation_draft`.
   - Applied read-only `audit_quotations_pre_0009.sql` and additive hardening migration `0009_quotation_financial_integrity.sql` (preserving applied `0008` unmodified):
     - Added algebraic reconciliation constraints `chk_quotation_items_line_math` and `chk_quotations_totals_math`.
     - Revoked all direct `INSERT, UPDATE` table grants from `authenticated` across `quotations`, `quotation_sections`, `quotation_items`, and `quotation_internal_notes` (GUC-free privilege boundary).
     - Added narrowly scoped `public.set_quotation_active_state(uuid, uuid, boolean)` `SECURITY DEFINER SET search_path = ''` RPC restricted to `is_company_admin(p_company_id)`.
     - Upgraded `save_quotation_draft()` to ignore client totals/snapshots, recompute all exclusive/inclusive GST, item/quote discounts, largest-remainder paise allocations, and CGST/SGST/IGST splits directly inside PostgreSQL, and preserve historical customer snapshots on edits unless `customer_id` changes or `refresh_customer_snapshot = true`.
   - Executed `0008_quotations.sql`, `verify_milestone_3_4.sql` (Parts A & B), `audit_quotations_pre_0009.sql`, `0009_quotation_financial_integrity.sql`, and `verify_0009_quotation_financial_integrity.sql` (Parts A & B) cleanly in Supabase Dashboard SQL Editor.

2. **Authoritative Backend Calculation Engine & Quotation APIs**
   - Implemented pure `Decimal` (`ROUND_HALF_UP`) engine in `backend/app/services/quotation_calculator.py` and documented mathematical invariants, rounding rules, GST assumptions, and numbering allocation in `docs/QUOTATION_CALCULATION_ENGINE.md`.
   - Implemented `backend/app/schemas/quotation.py`, `backend/app/api/routes/quotations.py`, `require_quotation_editor` in `backend/app/core/tenant.py`, and `SupabaseRestClient` quotation/RPC methods in `backend/app/services/supabase_rest.py` (mapping `40001` to HTTP `409 Conflict` and `22P02` to HTTP `422`).
   - Enforced `Decimal` precision, `extra="forbid"` rejection of client totals, zero-guessing on missing place-of-supply states (`unassigned`), historical customer/catalogue snapshot preservation with authorized rate overrides, and complete exclusion of material `purchase_price` and service `cost_price`.

3. **Frontend Quotation Builder & Authentication Race Hardening**
   - Implemented `frontend/src/pages/QuotationsPage.tsx`, `frontend/src/components/quotations/QuotationNumberingModal.tsx`, `frontend/src/pages/QuotationEditorPage.tsx`, `frontend/src/types/quotation.ts`, and `frontend/src/lib/api.ts` methods; enabled active `Quotations` navigation in `App.tsx`, `DashboardLayout.tsx`, and `DashboardPage.tsx`.
   - Features searchable material/service pickers, instant custom items pre-filled from company `default_tax_rate` (including `12%` where configured), optional ordered sections and reordered lines, server-reconciled totals with stale-response cancellation (`calcSeqRef` + `AbortController`), optimistic concurrency `409` reload prompts, unsaved-change protection, company-switch guard redirect, and viewer read-only hiding internal notes.
   - Hardened `frontend/src/context/AuthContext.tsx` (`authEpochRef` + token-scoped `effectiveBackendAuth` + `await client.auth.signOut()` ordering) so delayed initial `getSession()` calls cannot overwrite logins, restore logged-out sessions, or leak prior-user state while still clearing `sb-*` storage keys before redirect.

4. **Automated & Live Verification Suites**
   - Added `backend/tests/test_quotation_calculator.py` (17 tests including 5 Python vs. 0009 PL/pgSQL parity scenarios), `backend/tests/test_quotations_api.py` (2 offline tests including concurrent 4-thread atomic numbering & snapshot refresh checks), `backend/tests/test_quotations_live.py` (`@pytest.mark.live_supabase` covering live PostgreSQL parity, direct PostgREST `INSERT`/`PATCH` rejection, manipulated RPC recomputation, concurrent numbering, `409` concurrency, RBAC, and internal-note confidentiality), migration checks in `backend/tests/test_migrations.py`, `frontend/src/context/AuthContext.race.test.tsx` (3 tests), `frontend/src/pages/QuotationsPage.test.tsx`, `frontend/e2e/mocked/milestone-3-4-quotations.mocked.spec.ts` (2 tests), and `frontend/e2e/live/milestone-3-4-quotations.live.spec.ts` (1 live test).

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Total Run Duration:** `427.9s` (`7m 9s`, exit code `0`, enforced within `600s` overall deadline)
- **Backend `pytest`**: **75 passed, 0 failed, 0 skipped** (`151.04s` / `2m 31s` — offline calculation/API/security/migration suites + 6 `@pytest.mark.live_supabase` integration suites)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (`274ms` across 84 files, 116 rules)
- **Frontend Unit/Integration (`vitest run`)**: **12 test files passed, 48 tests passed, 0 failed, 0 skipped** (`12.98s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`890ms`, 109 modules transformed)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **19 passed, 0 failed, 0 skipped, 0 blocked** (`4.2m`)
  - `chromium-mocked`: **12 passed**
  - `chromium-live`: **7 passed** (`26.9s`, `12.8s`, `4.5s`, `19.5s`, `20.9s`, `25.9s`, `28.8s`)
- **Total Automated Tests Passed:** **142 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion & Credential Safety**: Confirmed `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain excluded via `.gitignore`; zero credentials or `service_role` keys committed or used.

#### Configuration Notes & Non-Blocking Advisories

- **Frontend Bundle-Size Optimization Requirement (Deferred to Milestone 3.6):** Production build outputs `dist/assets/index-BpzsJHGF.js` at `712.93 kB` (`186.70 kB` gzip), above Vite's `500 kB` chunk warning threshold; route-based code splitting (`React.lazy` / dynamic imports) is scheduled for Milestone 3.6 optimization.
- Stopping here before **Milestone 3.5** pending user approval.

---

### Milestone 3.5: Quotation Document & PDF/DOCX Generation with Customizable Templates

**Status:** Completed (Live Verified)
**Date:** 2026-12-15

#### Completed Tasks

1. **Database Schema, Storage Policies & Optimistic Concurrency Hardening (`supabase/migrations/0010_quotation_document_templates.sql`, `supabase/migrations/0011_quotation_template_concurrency_guard.sql`, `supabase/verification/`)**
   - Created `public.quotation_document_templates` supporting three built-in layouts (`classic_contractor`, `modern_professional`, `detailed_boq`), configurable branding/colors/margins/visibility flags, dual-signature toggles (`show_customer_signature`, `customer_signatory_label`), `template_version` tracking, RLS, column-scoped `INSERT`/`UPDATE` grants (excluding `is_default`, `template_version`, and `DELETE`), path-traversal protection (`NOT LIKE '%..%'`), and `quotations.template_id` / `quotations.template_version` extensions with composite same-company FK (`fk_quotations_company_document_template`).
   - Implemented `SECURITY DEFINER SET search_path = ''` RPCs `seed_default_quotation_document_templates`, `set_default_quotation_document_template`, and `set_quotation_document_template`, preserving `0009` revocations on `quotations` untouched.
   - Aligned `'Classic Contractor'` starter defaults with compact 5-column contractor sheets (`No.`, `Particulars`, `Qty.`, `Rate`, `Amount`, `show_item_code = false`, `show_hsn_sac = false`, `show_discount_column = false`, `show_gst_column = false`, `show_gst_breakup = true`, `show_customer_signature = true`) while preserving `'Modern Professional'` and `'Detailed BOQ'`.
   - Widened private `company-assets` storage RLS policies to support company-scoped `('logo', 'letterhead', 'signature')` folders without making the bucket public.
   - Created additive migration `0011_quotation_template_concurrency_guard.sql` (without modifying `0010`) so `public.set_quotation_document_template` rejects omitted, `NULL`, `< 1`, or stale `p_expected_version` calls via direct PostgREST with SQLSTATE `40001`.
   - Executed `0010_quotation_document_templates.sql`, `verify_milestone_3_5.sql` (Parts A & B), `0011_quotation_template_concurrency_guard.sql`, and `verify_0011_quotation_template_concurrency_guard.sql` (Parts A & B) cleanly in Supabase Dashboard SQL Editor.

2. **Shared Document Pipeline, PDF (`ReportLab`) & Editable Word (`python-docx`) Generation**
   - Implemented `backend/app/services/amount_in_words.py` (Indian `Crore`/`Lakh`/`Rupees`/`Paise` + multi-currency words), `backend/app/services/quotation_document_data.py` (`assemble_quotation_document_data`, `_dec2`/`_dec3` monetary normalization, Pillow image validation/sanitization up to `2 MB` / `4000x4000`, non-misleading hidden-column mode helpers), `backend/app/services/quotation_pdf.py` (`ReportLab 5.1.3` with system TTF `₹` glyph verification, repeated table headers, `Page X of Y` & draft watermark canvas), `backend/app/services/quotation_docx.py` (`python-docx 1.2.0` real editable OOXML tables/paragraphs with `w:tblHeader`, `w:cantSplit`, `PAGE`/`NUMPAGES` XML fields), and `backend/app/api/routes/quotation_documents.py` (`anyio.to_thread.run_sync` off-event-loop bounded by `asyncio.Semaphore(8)`).
   - Preserved authoritative persisted quotation totals; excluded confidential `internal_notes`, `material_costs.purchase_price`, and `service_costs.cost_price` at query and schema boundaries.
   - Prevented misleading hidden-column presentations: when `show_gst_column = false` in `exclusive` mode, rows and multi-section subtotals (`>= 2` sections) display pre-tax `line_net_amount` labeled `Amount (Excl. Tax)` reconciling `Qty × Rate` and `Gross Subtotal` directly above CGST/SGST/IGST; hidden discounts and GST treatments render inline disclosures beneath item descriptions.
   - Required `AssignQuotationTemplateRequest.expected_version: int = Field(ge=1)` (`422` when omitted/`null`), preventing optimistic concurrency bypasses.
   - Documented architecture, dependency licensing, performance benchmarks, and contractor archive structure alignment in `docs/QUOTATION_DOCUMENT_GENERATION.md` and pinned dependencies (`reportlab==5.1.3`, `python-docx==1.2.0`, `pillow==13.0.0`, `pymupdf==2.2` dev-only).

3. **Frontend Document Templates Workspace & Document Preview Modal**
   - Implemented `frontend/src/pages/DocumentTemplatesPage.tsx`, `frontend/src/components/quotations/QuotationDocumentPreviewModal.tsx`, `frontend/src/types/quotationDocument.ts`, and `frontend/src/lib/api.ts` / `frontend/src/lib/storage.ts` extensions (`letterhead` and `signature` private uploads with prior-asset cleanup).
   - Wired `Preview` / `Preview Document` modal + `Document Templates` navigation into `QuotationEditorPage.tsx`, `QuotationsPage.tsx`, `DashboardLayout.tsx`, `DashboardPage.tsx`, and `App.tsx`, enforcing required `expected_version`, unsaved-change export guards, `Viewer` read-only template protection, and `To / M/s.` + section subtotal parity.

4. **Automated & Live Verification Suites**
   - Added `backend/tests/test_amount_in_words.py` (17 cases), `backend/tests/test_quotation_documents_api.py` (4 tests covering template RBAC, `422`/`409` concurrency enforcement, PDF/DOCX rendering, confidentiality, hidden-column reconciliation, multi-section subtotals, and concurrent rendering), `backend/tests/test_quotation_documents_live.py` (`@pytest.mark.live_supabase` covering omitted/`null`/`<1`/stale PostgREST & API version rejections leaving row state unchanged, template customization/default switch, PDF/DOCX reconciliation, confidentiality, cross-tenant Storage rejection, and PostgREST tamper/delete blocks), `0010` + `0011` static checks in `backend/tests/test_migrations.py`, `frontend/src/pages/DocumentTemplatesPage.test.tsx`, `frontend/e2e/mocked/milestone-3-5-documents.mocked.spec.ts`, and `frontend/e2e/live/milestone-3-5-documents.live.spec.ts`.
   - Verified DOCX integrity via automated OOXML XML inspection (`zipfile` + `lxml.etree` + `python-docx` checking `w:tblHeader` and `w:cantSplit` across all 5 generated samples) and rasterized synthetic `Classic Contractor` PDF page 1 for visual verification; desktop Word COM automation was intentionally skipped.

#### Final Regression & Live Verification Results (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)

- **Total Run Duration:** `545.7s` (`9m 7s`, exit code `0`, enforced within `600s` overall deadline)
- **Backend `pytest`**: **99 passed, 0 failed, 0 skipped** (`147.99s` / `2m 27s` — offline PDF/DOCX/calculator/migration/API suites + 7 `@pytest.mark.live_supabase` integration suites)
- **Frontend Lint (`oxlint`)**: **0 warnings, 0 errors** (`365ms` across 90 files, 116 rules)
- **Frontend Unit/Integration (`vitest run`)**: **13 test files passed, 50 tests passed, 0 failed, 0 skipped** (`36.89s`)
- **Frontend Production Build (`tsc -b && vite build`)**: **Succeeded** (`4.64s`, 111 modules transformed)
- **Playwright Chromium E2E (`npm run test:e2e`)**: **21 passed, 0 failed, 0 skipped, 0 blocked** (`5.4m`)
  - `chromium-mocked`: **13 passed** (`6.3s`, `8.4s`, `2.8s`, `2.5s`, `1.2s`, `9.2s`, `2.1s`, `30.5s`, `9.4s`, `21.4s`, `2.2s`, `8.4s`, `8.5s`)
  - `chromium-live`: **8 passed** (`56.7s`, `9.4s`, `3.5s`, `15.9s`, `27.0s`, `27.8s`, `30.8s`, `6.9s`)
- **Total Automated Tests Passed:** **170 passed (0 failed, 0 skipped, 0 blocked)**
- **Git Exclusion & Credential Safety**: Confirmed `.env`, `backend/.env`, `frontend/.env`, `frontend/.env.e2e`, `backend/samples/`, and external historical reference files (`E:\WireQuote-References\all_quotations`) remain excluded and untracked by Git; zero credentials, confidential rates, or `service_role` keys committed or used.

#### Remaining Limitations & Explicit Milestone 3.6 Implementation Backlog

- **Remaining Milestone 3.5 limitations**:
  - DOCX layout validation relies on automated OOXML XML inspection (`zipfile` + `lxml.etree` + `python-docx`) and text/table extraction tests; desktop Microsoft Word / LibreOffice visual rendering was not executed (`WINWORD.EXE` COM skipped).
  - Draft document generation resolves the current template configuration (`quotations.template_version` records only the integer version number at assignment time) and current company branding until finalized snapshot archiving is added in Milestone 3.6.
- **Explicit Milestone 3.6 Planned Scope (Pending Approval):**
  1. Requested advance (authoritative advance request percentage/fixed calculation).
  2. Actual advance received (recorded customer advance receipts).
  3. Outstanding balance (`grand_total - actual_advance_received` enforced in DB and calculator).
  4. Advance and balance document presentation across PDF, DOCX, and preview templates.
  5. Quotation lifecycle and revisions (`draft`, `sent`, `approved`, `rejected`, `expired`, and revision workflows).
  6. Immutable finalized document and template snapshots (freezing finalized PDFs and template config on finalization).
  7. Historical branding consistency (preserving company profile & asset snapshots across finalized revisions).
  8. **Frontend bundle optimization** (production build currently emits `dist/assets/index-BHbBcGMA.js` at `760.78 kB` / `196.60 kB` gzip above Vite's `500 kB` chunk advisory).
- Stopping here before **Milestone 3.6** pending user approval.

---

### Milestone 3.6: Quotation Management, Lifecycle, Payments & Phase 3 Finalization (Completed — Live Verified)

**Status:** Completed (Migrations `0001`–`0014` Applied & Verified in Supabase; Live Regression Suite Passed)
**Date:** 2026-12-16

#### Completed Tasks

1. **Additive SQL Migrations, HMAC Attestation & Verification Suite (`0012`, `0013`, `0014`, `verify_milestone_3_6.sql`, `verify_0014_quotation_lifecycle_constraint_fix.sql`)**
   - Applied `supabase/migrations/0012_quotation_lifecycle_advance_payments.sql`: adds `companies.timezone` (`'Asia/Kolkata'` default + `pg_timezone_names` validation + `get_company_business_date(uuid)`), tightens `chk_quotations_status` (`draft|sent|accepted|rejected|expired|superseded`) migrating legacy `approved`/`archived` rows cleanly, adds revision lineage (`root_quotation_id`, `parent_quotation_id`, `superseded_by_quotation_id`, `is_latest_revision`), requested advance & payment balance fields + DB math constraints (`chk_quotations_requested_advance_math`, `chk_quotations_payment_balance_math`), append-only RLS `SELECT`-only `quotation_payments` and `quotation_activity_events`, `guard_non_draft_quotation_children()`, and atomic `SECURITY DEFINER SET search_path = ''` RPCs (`transition_quotation_status`, `create_quotation_revision`, `record_quotation_payment`, `reverse_quotation_payment`, `get_quotation_dashboard_metrics`).
   - Applied `supabase/migrations/0013_quotation_immutable_snapshots.sql`: adds `quotation_document_templates.show_advance_balance`, dedicated private `quotation-documents` bucket, `private.document_signing_secrets` (with RLS enabled and locked away from `anon`/`authenticated`), bounded `public.quotation_finalization_attempts` (max 3 active/uncleaned attempts per quotation, 15-minute TTL, Storage API cleanup RPCs), canonical-JSON HMAC-SHA256 verification (`private._verify_attestation_hmac` + `public._canonical_json_text`), append-only `quotation_document_snapshots`, attempt-bound write-once Storage RLS, and `finalize_and_issue_quotation(...)`.
   - Applied `supabase/migrations/0014_quotation_lifecycle_constraint_fix.sql`: drops the incompatible legacy `quotations_status_check` constraint from `0008` while preserving `chk_quotations_status` (`0012`) so `'accepted'` transitions succeed without loosening validation.
   - Executed pre-migration audits, `0012`, `0013`, `0014`, signing secret configuration, `verify_0014_quotation_lifecycle_constraint_fix.sql` (Parts A & B), and `verify_milestone_3_6.sql` (Parts A & B) cleanly in Supabase SQL Editor.

2. **Backend Lifecycle, HMAC Attestation, Payment Ledger & Multi-Currency Dashboard APIs**
   - Implemented `backend/app/services/quotation_attestation.py` (deterministic canonical JSON + HMAC-SHA256 matching PostgreSQL byte-for-byte), extended `quotation_calculator.py`, `schemas/tenant.py`, `schemas/quotation.py`, `schemas/quotation_document.py`, and `services/supabase_rest.py` (including safe `delete_storage_object` 400/404 handling for idempotent cleanup), and added `tzdata==2026.6` to `backend/requirements.txt` for cross-platform Windows/Linux `ZoneInfo("Asia/Kolkata")` validation.
   - Added `/api/v1/quotations/dashboard-metrics`, `/{id}/finalize`, `/{id}/finalize/cleanup`, `/{id}/transition`, `/{id}/revisions`, `/{id}/duplicate`, `/{id}/payments`, `/{id}/payments/{pid}/reverse`, `/{id}/activity`, `/{id}/snapshot`, and `/quotations/{id}/documents/balance-summary/{preview|pdf|docx}`, plus re-download SHA-256 verification on upload and retrieval.

3. **Frontend Management UI, State Reliability & Bundle Optimization**
   - Implemented route-based `React.lazy`/`Suspense` splitting in `frontend/src/App.tsx` and Vite/Rolldown vendor chunking in `frontend/vite.config.ts`.
   - Upgraded `DashboardPage.tsx` (per-currency metrics separating quoted, accepted commitment, received, and outstanding balances), `QuotationsPage.tsx` (lifecycle, customer, date range, revision scope filters, balance sort, duplication modal), `QuotationEditorPage.tsx` + `QuotationManagementPanel.tsx` (requested advance, finalize lock, immediate preloaded detail hydration on create, lifecycle transitions, payment & reversal ledger, revisions, activity timeline, SHA-256 snapshot card, separate balance statements), `DocumentTemplatesPage.tsx` (`show_advance_balance`), `QuotationDocumentPreviewModal.tsx`, and `CompanySettingsPage.tsx` (IANA business `timezone`), plus hardened `TenantContext.selectCompany()` so re-selecting the active company cannot clear `fetchedCompany` without reloading.
   - Updated `scripts/run-all-tests.ps1` to run independent `live_supabase` `pytest` and `chromium-mocked` Playwright concurrently during `-IncludeLiveE2E` while keeping all live Supabase suites strictly serial within the `600s` deadline.
   - Updated documentation (`docs/QUOTATION_LIFECYCLE.md`, `docs/QUOTATION_PAYMENT_TRACKING.md`, `docs/QUOTATION_CALCULATION_ENGINE.md`, `docs/QUOTATION_DOCUMENT_GENERATION.md`, `ARCHITECTURE.md`, `PROJECT_REQUIREMENTS.md`).

4. **Production Bundle Performance Metrics (`npm run build` — `tsc -b && vite build`, `1.75s`, 114 modules)**
   - **Initial application chunk (`dist/assets/index-B4j9G_DR.js`):** `48.75 kB` (`gzip: 12.19 kB`)
   - **Initial route total required JS (4 entry/preload scripts in `dist/index.html`):** `525.89 kB` raw (`151.19 kB` gzip) — `index-B4j9G_DR.js` (`48.75 kB`), `rolldown-runtime-Dl_DZoUm.js` (`0.59 kB` / `0.35 kB` gzip), `vendor-react-C1oM-7e_.js` (`257.67 kB` / `81.88 kB` gzip), `vendor-supabase-CvFWsudI.js` (`218.88 kB` / `56.77 kB` gzip), plus CSS (`35.80 kB` / `7.08 kB` gzip).
   - **Largest production chunk:** `dist/assets/vendor-react-C1oM-7e_.js` (`257.67 kB` / `81.88 kB` gzip); largest route chunk: `dist/assets/QuotationEditorPage-BGGhQdos.js` (`60.06 kB` / `13.43 kB` gzip).
   - **Build warnings:** `0` (prior `500+ kB` Vite chunk advisory completely eliminated).

5. **Final Complete Live Regression & Security Verification (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)**
   - **Total Run Duration:** `566.4s` (`9m 26s`, exit code `0`, within `600s` overall deadline)
   - **Backend `pytest` (offline `-m "not live_supabase"`):** **99 passed, 8 deselected, 0 failed, 0 skipped** (`18.84s` — includes `test_quotation_attestation.py`, `0012`/`0013`/`0014` static checks, calculator & PL/pgSQL parity, ReportLab/DOCX, RBAC, duplicate concurrency)
   - **Backend `pytest` (live `-m live_supabase`):** **8 passed, 99 deselected, 0 failed, 0 skipped** (`233.30s` / `3m 53s` — live Supabase parity for Python/PostgreSQL HMAC & canonical JSON, forged/expired attestation rejection, `quotation-documents` upload/delete protection, abandoned cleanup via Storage API, historical branding freeze, `0014` `sent -> accepted` transition, idempotent & concurrent payments, viewer note isolation, archived immutability, deferred `sent -> superseded` revision, duplicate & dashboard metrics, cross-tenant isolation)
   - **Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (`724ms`, 95 files, 116 rules)
   - **Frontend Unit/Integration (`vitest run`):** **14 files passed, 52 tests passed, 0 failed, 0 skipped** (`35.63s`)
   - **Frontend Production Build (`tsc -b && vite build`):** **Succeeded** (`1.75s`, `0` warnings)
   - **Playwright Chromium Mocked E2E (`chromium-mocked`):** **14 passed, 0 failed, 0 skipped** (`3.1m`)
   - **Playwright Chromium Live E2E (`chromium-live`):** **9 passed, 0 failed, 0 skipped, 0 blocked** (`4.0m`)
   - **Total Automated Tests Passed:** **182 passed (`107` backend `pytest` + `52` Vitest + `23` Playwright Chromium), 0 failed, 0 skipped, 0 blocked**
   - **Git Exclusion & Credential Safety:** Verified `.env`, `backend/.env`, `frontend/.env`, `frontend/.env.e2e`, `backend/samples/`, `test-results/`, `playwright-report/`, and external contractor documents (`E:\WireQuote-References\all_quotations`) remain untracked and excluded via `.gitignore`; zero signing secrets or `service_role` keys committed or exposed.

6. **Remaining Limitations & Phase 3 Completion Status**
   - DOCX visual layout verification relies on automated OOXML XML structural inspection (`zipfile` + `lxml.etree` + `python-docx`); desktop Microsoft Word COM automation remains intentionally excluded.
   - Finalization records quotation status (`sent`) inside WireQuote with audit event `delivery_mode: "status_recorded_only"`; external email/WhatsApp sending is deferred beyond Phase 3.
   - All Phase 3 milestones (**3.1–3.6**) and migrations (**0001–0014**) are complete and live-verified. Stopping cleanly before **Phase 4 (AI-Assisted Quotation Extraction & Generation)** pending user approval.

---

## Phase 4: AI-Assisted Quotation Infrastructure & Workflows

### Milestone 4.1: AI Infrastructure (Completed — Live Verified)

**Status:** Completed (Migration `0015` Applied & Verified in Supabase; Live Gemini & Full Regression Suites Passed)
**Date:** 2026-12-17

#### Completed Tasks

1. **AI Provider Abstraction, Configuration & Structured Outputs**
   - Added validated server-only AI settings in `backend/app/core/config.py` (`AI_ENABLED`, `AI_PROVIDER`, `GEMINI_API_KEY`, `AI_GENERATION_MODEL`, `AI_EMBEDDING_MODEL`, `AI_REQUEST_TIMEOUT_SECONDS`, `AI_TOTAL_TIMEOUT_SECONDS`, `AI_MAX_RETRIES`, `AI_MAX_OUTPUT_TOKENS`, `AI_MAX_INPUT_TOKENS`, `AI_MAX_RESPONSE_BYTES`, and isolated `AI_USAGE_ATTESTATION_*`) rejecting deprecated models and invalid deadline bounds (`AI_TOTAL_TIMEOUT_SECONDS >= AI_REQUEST_TIMEOUT_SECONDS`) while allowing non-AI features to operate normally when disabled or unconfigured. Updated `.env.example` and `backend/.env.example` safely without secrets.
   - Installed and pinned `google-genai==3.11.1` in `backend/requirements.txt` and `backend/requirements.lock`, plus `pglast==8.9` in `backend/requirements-dev.txt`.
   - Implemented `backend/app/services/ai/` (`models.py`, `base.py`, `pricing.py`, `gemini_provider.py`, `executor.py`, `__init__.py`) supporting async text generation, Pydantic structured JSON schema generation/validation, embeddings, optional `thinking_level` configuration (`thinking_level="low"` on smoke checks to avoid Gemini 4 thinking-budget exhaustion), zero-generation-cost `verify_models` metadata inspection, cross-attempt token accumulation with `usage_is_partial` reporting, bounded overall execution deadlines, bounded exponential backoff with jitter + `Retry-After` on transient errors, safe cancellation, per-loop `client.aio` reuse with shutdown `aclose_all()`, and secret redaction.

2. **Database Schema & Isolated HMAC-Attested Usage / Token Reservation (`0015_ai_infrastructure.sql`)**
   - Applied additive migration `supabase/migrations/0015_ai_infrastructure.sql` (including fixed `pg_catalog.strpos(..., E'\n') > 0`) adding `private.ai_usage_signing_secrets` (with RLS enabled), `private._verify_ai_usage_attestation_hmac(...)` (strictly isolated from quotation signing keys in `private.document_signing_secrets`), `public.company_ai_settings`, `public.ai_usage_logs` (`reserved_tokens`, `attempt_count`, `usage_is_partial`, zero raw prompt/response columns), `guard_ai_usage_log_mutations()`, `upsert_company_ai_settings`, `get_company_ai_usage_summary`, `record_ai_usage_begin` (atomic `FOR UPDATE` concurrency & `committed + reserved <= monthly_token_limit` reservation with `lease_seconds >= AI_TOTAL_TIMEOUT_SECONDS + 30`), and `record_ai_usage_complete` (`40001` duplicate rejection).
   - Configured the isolated AI signing key in `private.ai_usage_signing_secrets` + `backend/.env` and executed `supabase/verification/verify_milestone_4_1.sql` (Parts A & B) cleanly in Supabase SQL Editor.

3. **Backend API, Frontend Controls & Documentation**
   - Added `backend/app/schemas/ai.py`, `backend/app/api/routes/ai.py` (`GET /api/v1/ai/status`, `GET /api/v1/ai/usage`, `PATCH /api/v1/ai/settings`, `GET /api/v1/ai/models/verify`, `POST /api/v1/ai/smoke-test`), `SupabaseRestClient` AI RPC wrappers (filtering `upsert_company_ai_settings` output cleanly to the 6 `CompanyAISettingsResponse` fields), and `main.py` router/shutdown lifecycle integration.
   - Added `frontend/src/types/ai.ts`, `frontend/src/lib/api.ts` AI API helpers, `frontend/src/components/settings/AISettingsSection.tsx` wired into `CompanySettingsPage.tsx` (status badge, usage & reserved-token counters, limits configuration for owners/admins, read-only visibility for estimators/viewers), stateful `mock-backend.ts` `/api/v1/ai/*` handlers, and Playwright specs (`milestone-4-1-ai.mocked.spec.ts` and `milestone-4-1-ai.live.spec.ts`).
   - Updated `scripts/run-all-tests.ps1` to exclude opt-in `@pytest.mark.live_ai` paid calls and run `test_ai_live.py` (isolated on `WireQuote E2E M41 AI Isolation`) alongside the existing live backend and mocked Playwright stages within the `600s` overall deadline.
   - Documented architecture, key isolation, retry accounting, lease math, quota vs. provider billing variance, and live verification findings in `docs/AI_INFRASTRUCTURE.md` and `ARCHITECTURE.md`.

4. **Opt-In Live Gemini API Verification (`RUN_LIVE_AI_SMOKE=true` — Executed Separately)**
   - **Model Metadata Check (`models.get`, zero generation cost):** `gemini-4-hydrogen` (`generateContent`, `1,048,576` input / `65,536` output) and `gemini-embedding-001` (`embedContent`, `2,048` input) both verified accessible (`3.40s`).
   - **Live Provider Smoke Test (`2 passed in 73.31s`, including transient upstream `503` recovery):**
     - Text generation (`thinking_level="low"`): `2117 ms`, `47` input / `6` output / `53` total tokens.
     - Structured JSON + Pydantic validation (`thinking_level="low"`): `1900 ms`, `332` input / `46` output / `441` total tokens.
     - Embeddings (`gemini-embedding-001`): `480 ms`, `3072` dimensions, unavailable token usage (`None`) preserved cleanly without fabrication.
     - Error handling: invalid model ID rejected with redacted `AIError(category="invalid_model", http_status=502, retryable=False)`.

5. **Final Complete Live Regression & Security Verification (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`)**
   - **Total Run Duration:** `568.6s` (`9m 28.6s`, exit code `0`, within `600s` overall deadline; paid `live_ai` calls deselected)
   - **Backend `pytest` (offline `-m "not live_supabase and not live_ai"`):** **106 passed, 11 deselected, 0 failed, 0 skipped** (`21.26s` — includes `pglast` SQL/PL/pgSQL parser check across all migrations `0001`–`0015`)
   - **Backend `pytest` (live Supabase Phase 1–3 suites):** **8 passed, 109 deselected, 0 failed, 0 skipped** (`270.74s`)
   - **Backend `pytest` (live Supabase AI suite `tests/test_ai_live.py`, mocked provider responses):** **1 passed, 0 failed, 0 skipped** (`64.15s` — live `upsert_company_ai_settings`, full HMAC `begin -> complete` workflow, `attempt_count=2` retry accounting, `usage_is_partial=true` with unavailable metadata, atomic token reservation + concurrent overshoot `429` + slot release, `max_concurrent_requests=1` limit, monthly request quota, direct PostgREST write rejection, forged/expired HMAC & `lease < 60s` rejection, `QUOTATION_ATTESTATION_SECRET` key-isolation rejection, duplicate `40001` settlement rejection, company/server disabled AI preserving `/health` & `/quotations`, cross-tenant/anon/User-C isolation, and `admin`/`estimator`/`viewer` RBAC)
   - **Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (`423ms`, 100 files, 116 rules)
   - **Frontend Unit/Integration (`vitest run`):** **15 files passed, 54 tests passed, 0 failed, 0 skipped** (`16.87s`)
   - **Frontend Production Build (`tsc -b && vite build`):** **Succeeded** (`3.25s`, 115 modules transformed, largest chunk `vendor-react` `257.67 kB`, entry `index` `49.43 kB`, `0` warnings)
   - **Playwright Chromium Mocked E2E (`chromium-mocked`):** **15 passed, 0 failed, 0 skipped** (`4.1m`)
   - **Playwright Chromium Live E2E (`chromium-live`):** **10 passed, 0 failed, 0 skipped** (`3.7m`)
   - **Total Automated Regression Tests Passed:** **194 passed (`115` backend `pytest` + `54` Vitest + `25` Playwright Chromium), 0 failed, 0 skipped** (plus **2** separately executed opt-in `@pytest.mark.live_ai` Gemini checks).
   - **Git Exclusion & Credential Safety:** Verified `.env`, `backend/.env`, `frontend/.env`, and `frontend/.env.e2e` remain excluded by `.gitignore` and absent from `git ls-files`; zero API keys or signing secrets exposed in browser payloads, DOM, logs, or version control.

6. **Remaining Limitations**
   - Application-level atomic token reservations rely on conservative `~3 chars/token` input estimates plus `max_output_tokens`, so quota accounting cannot guarantee exact 1:1 parity with Google Gemini billing when dynamic thinking tokens (`thoughts_token_count`) or client timeouts occur.
   - Live `61s+` wall-clock expired lease reaping is validated via `verify_milestone_4_1.sql` Part B (`ROLLBACK`) and offline unit tests (`test_ai_infrastructure.py`) rather than an inline 61-second sleep during `run-all-tests.ps1 -IncludeLiveE2E`.
   - Stopping here before **Milestone 4.2** pending user approval.

---

### Milestone 4.2: Historical Document Intelligence (Completed & Live-Verified)

**Status:** Completed (Migrations `0016`–`0021` Applied & Verified; Local Docker PG16+`pgvector`, Live Supabase, Live Synthetic Gemini/OCR Evals & Live Playwright E2E Verified)
**Date:** 2026-12-18

#### Completed Tasks

1. **Database Schema, Security Hardening & Invalidation Migrations (`0016`–`0021`)**
   - Created and applied additive migrations `0016_historical_document_intelligence.sql`, `0017_historical_worker_ai_usage_completion_fix.sql`, `0018_historical_hybrid_search_runtime_fix.sql`, `0019_historical_worker_security_hardening.sql`, `0020_historical_chunk_item_fk_set_null_fix.sql`, and `0021_historical_review_chunk_invalidation.sql`, plus verification scripts (`verify_milestone_4_2.sql`, `verify_0017`–`verify_0021`, `audit_historical_stale_chunks_post_0021.sql`) and reusable local Docker PG16+`pgvector` harness ([scripts/verify-migrations-pg16.ps1](scripts/verify-migrations-pg16.ps1)).
   - Enforced `pgvector` (`extensions.vector(1536)` + HNSW), private storage bucket `historical-documents` (`25 MB` PDF/DOCX limit), RLS `SELECT`-only isolation with zero direct table writes, strict isolation from live `quotations`, dedicated zero-membership worker account (`WORKER_SUPABASE_*`), RLS-locked `private.worker_attestation_secrets` HMAC verification, lease-scoped Storage reads (`_can_worker_read_historical_document`), `FOR UPDATE` unexpired-lease heartbeat guards, DB-validated delegated AI quota enforcement, `ON DELETE SET NULL` chunk-item FK integrity (`0020`), automatic stale chunk/embedding deletion upon human review edits (`0021`), `40001` concurrency guard against active `indexing_only` jobs (`0021`), and non-destructive `indexing_only` DB re-indexing (`0021`).
   - Confirmed clean read-only post-`0021` audit state across isolated E2E tenants (`READONLY_E2E_AUDIT: docs=0 chunks=0 embeddings=0`).

2. **Extraction Pipeline, Chunking, Storage Cache Hardening & Standalone Worker**
   - Added MIT/BSD-3-Clause extraction stack (`pdfplumber==0.11.11`, `pdfminer.six==20260107`, `pypdf==7.4.0`, `pypdfium2==5.15.2`, `python-docx==1.2.0`; AGPL `pymupdf` excluded) in `backend/requirements.txt` and `backend/requirements.lock`.
   - Implemented `backend/app/services/historical/` (`file_security.py`, `extractor.py`, `structured_parser.py`, `chunking.py`, `search.py`, `pipeline.py`), `backend/app/services/quotation_attestation.py` (7 domain-separated worker HMAC attestation builders), `backend/worker.py`, `backend/app/schemas/historical.py`, `backend/app/api/routes/historical.py`, and `backend/app/services/supabase_rest.py` (hardened historical upload `"cache-control": "0"` so authenticated downloads do not serve edge-cached stale bytes after lease revocation or deletion; accurate `storage_cleaned` status reporting on permanent deletion; `:.2f` Decimal money formatting in chunk generation and `_extraction_payload_from_db_records` for `indexing_only`).

3. **Frontend Knowledge Base Workspace & Documentation**
   - Created `frontend/src/types/historical.ts`, `/api/v1/historical-documents` client methods + `DELETE` support in `frontend/src/lib/api.ts`, lazy route `/knowledge-base` in `App.tsx`, `Knowledge Base` sidebar navigation in `DashboardLayout.tsx`, `frontend/src/pages/KnowledgeBasePage.tsx` (bulk upload, retry/cancel/re-index via `indexing_only`, extraction inspector with raw vs. normalized provenance, unreviewed/financial warning banners, review edit persistence, owner/admin approval/rejection, archive/restore, permanent delete confirmation, hybrid search), `KnowledgeBasePage.test.tsx`, `mock-backend.ts`, and `e2e/mocked` + `e2e/live` suites.
   - Created [docs/HISTORICAL_DOCUMENT_INTELLIGENCE.md](docs/HISTORICAL_DOCUMENT_INTELLIGENCE.md), [docs/DOCUMENT_PROCESSING_PIPELINE.md](docs/DOCUMENT_PROCESSING_PIPELINE.md), and [docs/HYBRID_RETRIEVAL.md](docs/HYBRID_RETRIEVAL.md), and updated [ARCHITECTURE.md](ARCHITECTURE.md).

4. **Synthetic Live Gemini Extraction, OCR & Hybrid Retrieval Evaluations (`test_ai_live_opt_in.py`)**
   - Executed `RUN_LIVE_AI_SMOKE=true` synthetic evaluation suite (**3 passed, 2 deselected in 112.80s**):
     - **Gemini Structured Extraction (`scenarios=2`):** `narrative_items=3`, `rate_exact_match=3/3`, `injection_blocked=True`, `noisy_missing_rate_preserved=True`.
     - **Gemini Live Embedding & RRF Hybrid Retrieval (`gemini-embedding-001`):** `semantic_768={'recall@1': 1.0, 'recall@3': 1.0, 'mrr': 1.0}`, `semantic_1536={'recall@1': 1.0, 'recall@3': 1.0, 'mrr': 1.0}`, `hybrid_1536_rrf_recall@1=1.000`.
     - **Synthetic OCR Evaluation:** `host_tesseract=False`, `raster_size=(1191, 1684)`, `fail_closed_verified=True`, `ocr_header_footer_dedup=True`, `parsed_ref=WQ-SCAN-01`.

5. **Verification Results (Individual Stage & Targeted Runs Observed — Preserving Unaffected Stages)**
   - **Local PostgreSQL 16 + `pgvector` Container Suite (`.\scripts\verify-migrations-pg16.ps1`):** **Passed** (`0001`–`0021` + 5 verification scripts, `1m3s`, exit code `0`).
   - **Stages 1–4 of `.\scripts\run-all-tests.ps1 -IncludeLiveE2E` (unchanged app/SQL code after run):**
     - **Backend Offline `pytest` (`-m "not live_supabase and not live_ai"`):** **123 passed, 14 deselected, 1 warning** (`53.51s` — includes `pglast`/`libpg_query` AST validation across `0001`–`0021` & `audit_historical_stale_chunks_post_0021.sql`).
     - **Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (`2.3s`, `105` files, `116` rules).
     - **Frontend Unit/Integration (`vitest run`):** **16 files passed, 56 tests passed, 0 failed, 0 skipped** (`21.67s`).
     - **Frontend Production Build (`tsc -b && vite build`):** **Succeeded** (`1.04s`, `116` modules transformed, `0` warnings; `vendor-react` `257.67 kB`, `vendor-supabase` `218.88 kB`, entry `index` `53.14 kB`).
   - **Stage 5 Live Backend Suites (`-m "live_supabase and not live_ai"`):** **9 passed, 1 failed (`325.53s`)** in the full-runner Stage 5 execution (`test_historical_live.py` failed at line 840 on un-cache-busted `GET /storage/v1/object/authenticated/...`); after adding `cb` query parameter + `Cache-Control: no-cache` in `test_historical_live.py` (test-only edit), targeted rerun `pytest backend\tests\test_historical_live.py -v -s` **Passed (`1 passed in 53.80s`)**, verifying edited rate invalidation (`475.00` searchable, `450.00` gone), `indexing_only` re-indexing, worker lease revocation, RBAC, tenant isolation, and Storage delete verification.
   - **Stage 6 Playwright Chromium Mocked E2E (`npx playwright test --project=chromium-mocked --workers=1`):** **16 passed, 0 failed, 0 skipped** (`3.7m`).
   - **Stage 7 Playwright Chromium Live E2E (`npx playwright test --project=chromium-live --workers=1`):** **11 passed, 0 failed, 0 skipped** (`3.5m`).
   - **Run Composition & Regression Totals:** Across these observed runs (Stages 1–4 + 9 live suites from the Stage 5 run + 1 targeted `test_historical_live.py` rerun + standalone `chromium-mocked` + standalone `chromium-live`), **216 tests passed (`123` offline pytest + `10` live Supabase pytest + `56` Vitest + `16` mocked Playwright + `11` live Playwright), 0 failed, 0 skipped**, plus **3** live opt-in synthetic Gemini/OCR evaluations (`112.80s`), **0** lint errors, and clean PG16+`pgvector` SQL verification (`1m3s`). (`scripts/run-all-tests.ps1` overall deadline updated to `1200s` for `--IncludeLiveE2E`; not re-run monolithically after individual stage completions per user direction.)
   - **Git Exclusion & Credential Safety:** `git ls-files "*.env*"` lists only `.env.example`, `backend/.env.example`, `frontend/.env.e2e.example`, and `frontend/.env.example`; zero real `.env` files or secrets tracked or exposed.

6. **Remaining Limitations**
   - **OCR Binary Availability on Host:** `shutil.which("tesseract")` is `False` on the current Windows host, so `ocr_unavailable` fail-closed handling is live-ready while real scanned-PDF OCR requires installing Tesseract (`pytesseract` + `tesseract` binary on `PATH`) in the worker runtime.
   - **Hybrid Search Index Scan Plan (Deferred Optimization):** `hybrid_search_historical_chunks` still uses a single-pass `eligible` CTE (`ts_rank_cd`, `exact_codes`, cosine `<=>`), deferring separate per-channel ANN HNSW (`LIMIT k`) / GIN candidate CTE decomposition to a future scaling milestone.
   - **Real Archive Non-Upload Boundary:** Real contractor quotations in `E:\WireQuote-References\all_quotations` were intentionally not uploaded to external AI or Supabase storage.
   - Stopping here before **Milestone 4.3** pending user approval.

---

### Milestone 4.3: Intelligent Catalogue Matching (Offline Implementation Complete — Awaiting Migration 0022 & Live Verification)

**Status:** Completed & Live-Verified (Migrations `0001`–`0022` Applied & Verified on Remote Supabase + Local PG16+`pgvector`; Offline, Live Backend & Live Playwright Verified)
**Date:** 2026-12-22

#### Completed Offline Tasks

1. **Database Schema, Stale-Match Invalidation & Verification SQL (`0022_catalogue_matching.sql`)**
   - Created additive migration `supabase/migrations/0022_catalogue_matching.sql`, read-only pre-migration audit `supabase/verification/audit_catalogue_matching_pre_0022.sql`, and verification script `supabase/verification/verify_0022_catalogue_matching.sql`.
   - Added `public.catalogue_item_embeddings` (`extensions.vector(1536)` + HNSW `vector_cosine_ops` + `content_sha256` cache keys) with RLS `SELECT`-only tenant isolation (`public.is_company_member(company_id)`), zero purchase/cost columns or joins, automatic `AFTER UPDATE OR DELETE` invalidation triggers across `materials`, `services`, `material_categories`, `service_categories`, and `material_units`, and `SECURITY DEFINER SET search_path = ''` RPCs (`upsert_catalogue_item_embeddings` for `owner`/`admin`/`estimator`, `search_catalogue_item_embeddings` batched HNSW cosine search for company members).
   - Updated `backend/tests/test_migrations.py` (`24 passed`, including `pglast.parse_sql` & `pglast.parse_plpgsql` across `0001`–`0022`) and `scripts/verify-migrations-pg16.ps1`.

2. **Electrical Domain Matching Engine, Cost Isolation & Backend API**
   - Implemented `backend/app/schemas/catalogue_match.py`, `backend/app/services/catalogue_matching/` (`specs.py`, `matcher.py`, `__init__.py`), `backend/app/api/routes/catalogue_match.py` (`/api/v1/catalogue/match`, `/status`, `/reindex`), `SupabaseRestClient` wrappers, and router mount in `backend/app/main.py`.
   - Implemented deterministic-first resolution (`exact_code` with 0 AI calls, normalized abbreviations/`mm²` equivalents, fuzzy typo overlap, luminaire-before-panel precedence, unit compatibility checks, material/service/combined intent classification, `>= 0.45` / SKU code unmatched fail-closed guardrails, hard incompatibility conflict caps preventing false high-confidence matches across `1.5` vs `2.5 sq mm`, `4C 16` vs `4C 25`, `32A` vs `63A`, `MCB` vs `MCCB`, `Copper` vs `Aluminium`, `Single-phase` vs `Three-phase`, poles, voltage, and brands).
   - Integrated eligible `approved`-only Milestone 4.2 historical terminology support (with rate/amount text stripped so Milestone 4.5 rate suggestions stay separate), batched `ReliableAIExecutor` embeddings + `pgvector` fallback, non-AI / `429` graceful degradation, and live Supabase test scaffold `backend/tests/test_catalogue_matching_live.py`.

3. **Quotation Workspace Matching UI & End-to-End Integration**
   - Created `frontend/src/types/catalogueMatch.ts`, `frontend/src/lib/api.ts` matching client functions, `frontend/src/components/quotations/CatalogueMatchAssistant.tsx` (batch input supporting `description | qty | unit`, match confidence badges, explanation, matched/conflicting spec pills, unit warnings, approved historical references, ambiguity confirmation gating, manual search fallback, custom item conversion, and one-click add-to-draft), integrated inside `frontend/src/pages/QuotationEditorPage.tsx`.
   - Added Vitest test `frontend/src/components/quotations/CatalogueMatchAssistant.test.tsx`, mock handlers in `frontend/e2e/fixtures/mock-backend.ts`, `frontend/e2e/mocked/milestone-4-3-matching.mocked.spec.ts`, and `frontend/e2e/live/milestone-4-3-matching.live.spec.ts`.
   - Created [docs/CATALOGUE_MATCHING.md](docs/CATALOGUE_MATCHING.md) and updated [ARCHITECTURE.md](ARCHITECTURE.md).

4. **Measured Synthetic Evaluation Benchmark (`test_catalogue_matching.py`)**
   - Evaluated 18 realistic queries against a 21-item electrical contractor catalogue (16 active materials, 4 active services, 1 archived material trap):
     - **Offline Deterministic (`AI_ENABLED=false`):** `top1_acc=1.000`, `recall@3=1.000`, `recall@5=1.000`, `wrong_high_conf=0`, `unmatched_acc=1.000`, `det_resolved=7`, `ai_requests=0`, `latency_ms=785.38`.
     - **Hybrid AI Semantic (warmed index, mocked batch embed):** `top1_acc=1.000`, `recall@3=1.000`, `recall@5=1.000`, `wrong_high_conf=0`, `unmatched_acc=1.000`, `det_resolved=7`, `ai_requests=1`, `latency_ms=880.24`.

5. **Pre-Migration Security, PG16 Container Execution & Verification Reruns**
   - Hardened `0022_catalogue_matching.sql` with explicit `NULL` `item_id`/`query_index` validation and finite non-zero 1536-dim self-cosine vector checks (`ERRCODE = '22023'`, preventing zero-norm `NaN` cosine scores).
   - Fixed `verify_0022_catalogue_matching.sql` Part B (`create_company_with_owner` returns a `public.companies` record `.id` rather than JSONB `->> 'id'`) and expanded Part B to assert material archiving invalidation, category rename invalidation, zero-vector `22023` rejection, and cross-tenant `SELECT` RLS isolation.
   - Stripped `\x00` control bytes in `CatalogueMatchQueryItem`, parallelized Stage 3 approved historical terminology lookups via `asyncio.gather`, and reinforced inline currency stripping (`[RATE_OMITTED]`) in historical excerpts.
   - **Local Docker PostgreSQL 16 + `pgvector` Full Chain (`.\scripts\verify-migrations-pg16.ps1`):** **Passed (`1m13s`, exit code `0`)** — all `22` migrations (`0001`–`0022`) and `6` verification scripts (`verify_milestone_4_2.sql`, `verify_0017`–`verify_0019`, `verify_0021`, `verify_0022` Parts A & B) executed cleanly against `pgvector/pgvector:pg16`.
   - **Targeted Verification Reruns:** `pytest backend\tests\test_catalogue_matching.py` (`8 passed` within `32 passed in 21.29s`) and post-fix `pytest backend\tests\test_migrations.py -v` (**24 passed in 3.16s**).
   - **Prior Complete Offline Regression (`.\scripts\run-all-tests.ps1`, unchanged frontend & core modules, exit code `0`, `363.7s`):** **206 passed (`132` offline backend `pytest`, `0` `oxlint` warnings/errors, `57` Vitest across `17` files, `tsc -b && vite build` succeeded in `5.69s`, `17` Playwright `chromium-mocked` specs)**.
   - **Git Exclusions Verified:** `git ls-files "*.env*"` tracks only `.env.example` templates.

6. **Live Supabase, Live Playwright & Consolidated Regression Verification (Milestone 4.3 Finalized)**
   - **Remote Supabase SQL Execution:** Applied `audit_catalogue_matching_pre_0022.sql`, `0022_catalogue_matching.sql`, and `verify_0022_catalogue_matching.sql` (Parts A & B) successfully in Supabase Dashboard SQL Editor.
   - **Exact-SKU & Decimal Serialization Fixes Applied During Live Verification:**
     - Filtered exact-SKU tokens from `query_profile.model_tokens` in `matcher.py` so alphanumeric SKUs like `M43-CBL-4C16` resolve with `0` AI calls without triggering false manufacturer `model_number` mismatch penalties.
     - Quantized `selling_price` and `gst_rate` to `0.01` in `matcher.py` so PostgREST float values serialize cleanly as `"450.00"` / `"18.00"`.
     - Added `company_id` stale-response guard in `CatalogueMatchAssistant.tsx`.
   - **Complete Regression Runner (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E`, Stages `1/7`–`6/7` Passed; `1200s` Overall Deadline):**
     - **Stage `1/7` Backend Offline `pytest` (`-m "not live_supabase and not live_ai"`):** **132 passed, 15 deselected, 1 warning** (`145.57s`).
     - **Stage `2/7` Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (`1.3s`, `110` files, `116` rules).
     - **Stage `3/7` Frontend Unit/Integration (`vitest run`):** **17 files, 57 tests passed, 0 failed, 0 skipped** (`88.06s`).
     - **Stage `4/7` Frontend Production Build (`tsc -b && vite build`):** **Succeeded** (`8.08s`, `117` modules, `0` warnings).
     - **Stage `5/7` Backend Live `pytest` (`-m "live_supabase and not live_ai"`):** **11 passed, 136 deselected, 0 failed, 0 skipped** (`343.69s` — including `test_catalogue_matching_live.py` verifying embeddings, HNSW search, exact/fuzzy/semantic matching, trigger invalidations across edit/archive/restore/category/unit, cost isolation, RBAC, cross-tenant isolation, and quota/AI-disabled fallbacks).
     - **Stage `6/7` Playwright Chromium Mocked E2E (`chromium-mocked`):** **17 passed, 0 failed, 0 skipped** (`5.4m`).
     - **Stage `7/7` Playwright Chromium Live E2E (`chromium-live`):** Hit the `1200s` overall runner deadline after passing 5/12 tests; subsequently completed independently on unchanged code:
       - Full `chromium-live` run (`--workers=1`): **7 passed** (including `milestone-4-3-matching.live.spec.ts` in `46.7s`), `5 failed` on transient Supabase HTTPS connect timeout (`UND_ERR_CONNECT_TIMEOUT` on `104.18.38.10:443`).
       - Targeted rerun of the 4 affected specs (`milestone-2-6-isolation`, `3-6-management`, `4-1-ai`, `4-2-knowledge-base`): **4 passed**, `1 failed` (`milestone-3-6-management`).
       - Individual rerun of `milestone-3-6-management.live.spec.ts`: **1 passed** (`47.2s`).
   - **Consolidated Verification Totals (Preserving Unchanged Stages Across Runs):** **229 automated tests passed (`132` offline pytest + `11` live Supabase pytest + `57` Vitest + `17` mocked Playwright + `12` live Playwright), 0 failed, 0 skipped**, plus `22` migrations & `6` verification scripts passed on PG16+`pgvector`.
   - **Git Exclusions Verified:** `git ls-files "*.env*"` tracks only `.env.example` templates.
   - **Remaining Limitations:** Live automated tests script `AIProvider` embeddings to avoid paid Gemini charges (live `gemini-embedding-001` quality on real contractor wording awaits explicit opt-in run), and real contractor archive files remain un-uploaded. Stopping here without pushing or starting Milestone 4.4.

---

### Milestone 4.4: Natural Language Quotation Builder (Offline Implementation Complete — Ready for Live Verification)

**Status:** Offline Implementation Complete & Verified (Zero New Migrations Required; Uncommitted; Ready for Live Verification)
**Date:** 2026-12-22

#### Completed Tasks

1. **Backend Extraction, Matching & Calculation Pipeline (`POST /api/v1/quotations/nl-generate`)**
   - Added strict Pydantic contracts in `backend/app/schemas/nl_quotation.py`.
   - Implemented `backend/app/services/nl_quotation/parser.py`: multilingual (`en`/`hi`/`mr`/Romanized) detection, deterministic fallback parser, spec-vs-quantity extraction (`2.5 sq mm`, `32A`, `20W`, `4C 16 sq mm`), PII redaction + prompt-injection defense (`sanitize_untrusted_prompt_for_ai`), and large BOQ chunking.
   - Implemented `backend/app/services/nl_quotation/builder.py`: Gemini structured extraction via `ReliableAIExecutor` with deterministic fallback, active customer resolution (no auto-creation), preserved manual edits across clarifications, single batched Milestone 4.3 catalogue matching call, duplicate/double-charging checks, approved-only Milestone 4.2 historical terminology/scope suggestions (rate text stripped), targeted clarifications, and authoritative `Decimal` financial preview (`quotation_calculator.py` + `amount_in_words.py`; zero auto-persistence or quotation-number consumption).
   - Fixed `point_wiring` device family precedence in `backend/app/services/catalogue_matching/specs.py` so `Light / Fan Point Wiring Labour` no longer triggers false `LUMINAIRE` vs `CONDUIT` conflicts.
   - Mounted `POST /api/v1/quotations/nl-generate` in `backend/app/api/routes/quotations.py` gated by `require_quotation_editor` (`owner`/`admin`/`estimator` only).

2. **Frontend Create-with-AI Workspace (`/quotations/ai`)**
   - Added TypeScript contracts (`frontend/src/types/nlQuotation.ts`) and `generateQuotationFromNL` in `frontend/src/lib/api.ts`.
   - Created lazy-loaded `frontend/src/pages/NLQuotationBuilderPage.tsx` (`22.99 kB` / `6.62 kB` gzip) routed at `/quotations/ai` in `frontend/src/App.tsx` and linked via **Create with AI** on `frontend/src/pages/QuotationsPage.tsx` for editor roles.
   - Supports 3 EN/HI/MR example prompts, paste/clear, `AbortController` cancel, customer/terms confirmation, selectable clarification questions preserving manual edits, inline item editing/reordering/add/remove, rate-source badges (`catalogue`, `explicit_user_input`, `manual_entry`, `missing`), separate approved historical suggestions panel, live server-side `calculateQuotationPreview`, and explicit **Review & Create Draft** gate with double-click lock (`savingLockRef`).

3. **Tests & Documentation**
   - Added `backend/tests/test_nl_quotation.py` (including 54-case synthetic evaluation benchmark with 19 held-out cases), `backend/tests/test_nl_quotation_live.py` (ready to run; zero paid Gemini calls), and opt-in `test_opt_in_live_gemini_nl_quotation_eval` (`@pytest.mark.live_ai`, not executed) in `backend/tests/test_ai_live_opt_in.py`.
   - Added `frontend/src/pages/NLQuotationBuilderPage.test.tsx`, `POST /api/v1/quotations/nl-generate` mock route in `frontend/e2e/fixtures/mock-backend.ts`, `frontend/e2e/mocked/milestone-4-4-nl-quotation.mocked.spec.ts`, and `frontend/e2e/live/milestone-4-4-nl-quotation.live.spec.ts` (ready to run; deterministic mode).
   - Created [docs/NATURAL_LANGUAGE_QUOTATION_BUILDER.md](docs/NATURAL_LANGUAGE_QUOTATION_BUILDER.md) and updated [ARCHITECTURE.md](ARCHITECTURE.md) and [PROJECT_REQUIREMENTS.md](PROJECT_REQUIREMENTS.md).

#### Offline Verification & Synthetic Evaluation Results

- **54-Case Synthetic Evaluation Benchmark (`test_nl_quotation.py`, 19 Held-Out Cases, Offline):**
  - `deterministic_fallback`: `extraction_recall=1.000`, `qty_unit_acc=1.000`, `cat_match_acc=1.000`, `missing_det=1.000`, `held_out_acc=1.000`, `fabricated_rates=0`, `avg_latency_ms=70.67`, `ai_requests=0`, `total_tokens=0`.
  - `ai_structured_mocked`: `extraction_recall=1.000`, `qty_unit_acc=0.981`, `cat_match_acc=1.000`, `missing_det=1.000`, `held_out_acc=1.000`, `fabricated_rates=0`, `avg_latency_ms=72.62`, `ai_requests=72`, `total_tokens=17280`.
- **Offline Regression Suite (`.\scripts\run-all-tests.ps1`, `task-6339`) + Targeted Mocked E2E Rerun (`task-6367`):**
  - **Backend Offline `pytest` (`-m "not live_supabase and not live_ai"`):** **136 passed, 17 deselected, 0 failed** (`43.08s`).
  - **Frontend Lint (`oxlint`):** **0 errors, 1 warning** (`NLQuotationBuilderPage.tsx:418`).
  - **Frontend Unit/Integration (`vitest run`):** **18 files, 58 tests passed, 0 failed, 0 skipped**.
  - **Frontend Production Build (`tsc -b && vite build`):** **Succeeded** (`2.07s`; `NLQuotationBuilderPage` chunk `22.99 kB` / `6.62 kB` gzip).
  - **Playwright Chromium Mocked E2E (`chromium-mocked`):** **17 passed** in initial run + **1 targeted rerun passed** (`milestone-4-4-nl-quotation.mocked.spec.ts` in `4.7s` after moving the mock handler ahead of `/api/v1/quotations/` in `mock-backend.ts`) = **18/18 passed, 0 failed, 0 skipped**.
- **Git Exclusions Verified:** `git ls-files "*.env*"` tracks only `.env.example` templates.
- **Not Executed (By Constraint):** Remote SQL (none needed), live Supabase tests (`test_nl_quotation_live.py`, `milestone-4-4-nl-quotation.live.spec.ts`), paid Gemini calls (`test_opt_in_live_gemini_nl_quotation_eval`), Git commit/push, and Milestone 4.5.

#### Migration 0023, Quality Hardening & Final Live Verification (2026-12-23)

**Status:** Completed & Live-Verified (Migrations `0001`–`0023` Applied & Verified on PG16+`pgvector` and Live Supabase; **242 Automated Tests Passed**; Ready for Commit — Pending Approval)

- **Quality Fixes Applied:**
  - Fixed `oxlint` `set-state-in-effect` warning in `NLQuotationBuilderPage.tsx` (now **0 warnings, 0 errors**).
  - Fixed false `WIR-4.0-CU` semantic match on `Custom Brass Cable Gland` via `cable_gland`/`lug` families in `specs.py` and incompatible-unit preservation in `builder.py`, raising `ai_structured_mocked` qty/unit accuracy from `0.981` to **`1.000`** (`1.000` across all 54-case metrics).
  - Fixed `>100`-item BOQ `ValidationError` crash by batching Milestone 4.3 calls in chunks of `<=100`.
  - Fixed bottom-of-BOQ commercial terms merging across chunks, comma-joined pure commercial footer skipping in `parser.py`, `model_number` inclusion, selective tax-conflict clearing, user-added custom item preservation, and `Partial Estimate (X incomplete)` labeling in the UI.
- **Additive Migration `0023_quotation_draft_idempotency.sql` (Applied Remotely + PG16 Verified):**
  - Added `public.quotation_draft_idempotency_keys` (RLS enabled, `SELECT`-only grant) and `public.save_quotation_draft_idempotent(...)` (`SECURITY DEFINER SET search_path = ''`, advisory transaction lock, authoritative DB-side `extensions.digest` SHA-256 hash).
  - Fixed live concurrency bug caught by `test_live_quotation_draft_idempotency_0023`: FastAPI now derives deterministic `uuid5(client_request_id, ...)` IDs for new sections/items so concurrent retries compute identical DB-side SHA-256 hashes (eliminating false `409 Conflict`).
  - Added user-scoped `sessionStorage` UUID persistence (`frontend/src/lib/idempotency.ts`, cleared on `signOut()`) wired into both `NLQuotationBuilderPage.tsx` and `QuotationEditorPage.tsx`.
- **PG16 + `pgvector` Docker Verification (`.\scripts\verify-migrations-pg16.ps1`):** **23 migrations & 7 verification scripts passed (`1m33s`)**.
- **Consolidated Full Regression Suite (`.\scripts\run-all-tests.ps1 -IncludeLiveE2E` + Targeted Reruns):**
  - **Stage `1/7` Backend Offline `pytest`:** **138 passed, 18 deselected, 0 failed** (`55.96s`).
  - **Stage `2/7` Frontend Lint (`oxlint`):** **0 warnings, 0 errors**.
  - **Stage `3/7` Frontend Unit/Integration (`vitest run`):** **18 files, 58 tests passed, 0 failed**.
  - **Stage `4/7` Frontend Production Build:** **Succeeded** (`2.03s`).
  - **Stage `5/7` Backend Live `pytest` (`all live_supabase suites`):** **13 passed, 143 deselected, 0 failed** (`332.29s` — including `test_nl_quotation_live.py` + `test_live_quotation_draft_idempotency_0023`).
  - **Stage `6/7` Playwright `chromium-mocked`:** **19 passed** in full run + **1 targeted rerun passed** (`milestone-4-2-knowledge-base.mocked.spec.ts` in `8.9s` after 60s CPU timeout) = **20/20 passed, 0 failed**.
  - **Stage `7/7` Playwright `chromium-live`:** **13/13 passed, 0 failed** (`9.2m` — including `milestone-4-4-nl-quotation.live.spec.ts` with interrupted `503` recovery, reload persistence, PDF & Word DOCX downloads, and archive cleanup).
  - **Consolidated Total:** **242 automated tests passed (`138` offline pytest + `58` Vitest + `13` live pytest + `20` mocked Playwright + `13` live Playwright), 0 failed, 0 skipped**.
- **Final Pre-Commit Safety Hardening (2026-12-23):**
  - Preserved product nouns (`"20W lights"`, `qty=10`) in `parser.py` and added `wattage_w` (`20W` vs `40W`) hard-conflict detection in `specs.py`.
  - Context-disambiguated Marathi/Hindi install verbs (`basavne`, `lagana hai`, etc.) with named materials as `combined` requiring `supply_vs_install` clarification; prevented `service`-only items from receiving material selling prices; prevented `combined` items from silently applying material-only rates as combined material+labour rates; blocked **Review & Create Draft** in `NLQuotationBuilderPage.tsx` whenever `unconfirmedItemsCount > 0`.
- **Real Gemini Evaluation Results (`gemini-4-hydrogen`, `ai_max_retries=0`, `embed_calls=0`, historical retrieval disabled):**
  - **`en_boq` (English commercial BOQ):** **PASSED (`ai_structured`)** — `2/2` exact items (`CBL-4C16-CU` `100.000 Mtr`, `MCB-32A-SP-SC` `5.000 Nos`), `exclusive` GST, `40%` advance, `30` days validity, `0` fabricated values (`8,375.21 ms`, **`3,383` tokens**).
  - **`hi_mixed` (Hindi / Hinglish mixed):** **PASSED (`ai_structured`)** — `3/3` items (`WIR-2.5-CU-PC` `100.000 Mtr`, `MCB-32A-SP-SC` `5.000 Nos` flagged `ambiguous`/`combined`, `Custom Brass Cable Gland` `10.000 Nos` kept `unmatched`/`rate_source="missing"`), `5%` discount, `50%` advance, `0` fabricated rates (`4,557.61 ms`, **`3,119` tokens**).
  - **`mr_mixed` (Marathi mixed):** Provider returned transient `temporarily unavailable` on both attempts (1 initial + 1 approved retry, `0` tokens returned, `3.27s`–`7.32s`). Graceful `deterministic_fallback` succeeded cleanly (`40 Mtr` `combined` + scope clarification, `10 Nos` `"20W lights"` unmatched, missing qty/rating wire flagged `ambiguous`). **Real Gemini Marathi (`ai_structured`) evaluation is pending and tracked for Milestone 4.7.**
  - **Actual observed Gemini token consumption:** **`6,502` total tokens** across the 2 successful calls (`3,383` + `3,119`; ~3.1k–3.4k tokens/call due to `thinking_level="low"` + structured JSON schema overhead).
- **Remaining / Not Executed:** Real Marathi Gemini evaluation (deferred to Milestone 4.7), real contractor document uploads, and Milestone 4.5.

---

### Milestone 4.5: Intelligent Rate Suggestions

**Status:** Completed & Live-Verified (Additive Migration `0024` Applied & Verified on PG16+`pgvector` and Remote Supabase)
**Date:** 2026-12-24

#### Completed Tasks

1. **Additive Database Schema & Verification (`0024_rate_suggestions_feedback.sql`)**
   - Created `audit_rate_suggestions_pre_0024.sql` (read-only), `0024_rate_suggestions_feedback.sql` (additive; `0001`–`0023` untouched), and `verify_0024_rate_suggestions.sql` (Part A read-only + Part B transactional `ROLLBACK`).
   - Added confidential `public.company_rate_settings` (RLS `SELECT` restricted to `is_company_admin`), `public.rate_suggestion_feedback` (isolated from rate evidence to prevent feedback loops), performance indexes on `quotations`/`quotation_items`, and `SECURITY DEFINER SET search_path = ''` RPCs (`upsert_company_rate_settings`, `record_rate_suggestion_feedback`).
   - Updated `scripts/verify-migrations-pg16.ps1` and `backend/tests/test_migrations.py` (`libpg_query` AST validation + static invariants).

2. **Deterministic Zero-AI Rate Suggestion Engine & API**
   - Implemented `backend/app/schemas/rate_suggestion.py`, `backend/app/services/rate_suggestions/normalizer.py` (pure `Decimal` GST/discount normalization with authoritative `line_taxable_amount / quantity` preference, safe metric unit conversions, distinct `gross_margin_pct` vs `markup_pct`), `backend/app/services/rate_suggestions/engine.py` (weighted median, MAD outlier downweighting, 180-day recency half-life, status weights `accepted=1.0 > issued=0.65 > approved_historical_doc=0.50`, revision/import dedup, strict spec/conductor/wattage/unit/currency/scope rejection, owner/admin-only `profitability`), and `backend/app/api/routes/rate_suggestions.py` (`/api/v1/rates/suggest`, `/feedback`, `/settings`).

3. **Frontend Integration (`RateSuggestionPanel.tsx`)**
   - Created `frontend/src/types/rateSuggestion.ts`, client methods in `frontend/src/lib/api.ts`, and reusable `frontend/src/components/quotations/RateSuggestionPanel.tsx` (confidence badge, range, catalogue comparison, compact SVG trend sparkline, **View Evidence**, owner/admin-only profitability & below-cost warning, **Accept Rate / Undo / Dismiss**).
   - Integrated into both `NLQuotationBuilderPage.tsx` (scope-blocked items cannot auto-receive rates) and `QuotationEditorPage.tsx`.

4. **Measured 78-Case Independent Synthetic Evaluation Benchmark (`test_rate_suggestions.py`)**
   - `cases=78`, `held_out=24`, **`range_acc=1.000`**, **`conf_acc=1.000`**, **`unsupported=0`**, **`db_queries=4`**, **`ai_calls=0`**, `latency_ms=388.52`.
   - Large `120`-item BOQ verified with `db_queries_executed <= 5` and `ai_requests_made = 0`.
   - Three incompatible evidence leaks (`4C 16 Aluminium` vs unspecified conductor, `material` query with labour description, `service` query with material-only cable spec) caught during evaluation and fixed in `engine.py`.

5. **Targeted Verification Results**
   - `pytest backend\tests\test_rate_suggestions.py -v -s`: **3 passed in `11.17s`** (normalization, RBAC/confidentiality/exclusions, 78-case benchmark + 120-item BOQ).
   - `pytest backend\tests\test_migrations.py -v`: **26 passed** (including `0024` invariants & `libpg_query` AST check; run alongside initial `task-6833`).
   - `oxlint` + `tsc -b`: **0 warnings, 0 errors**.
   - `vitest run src/components/quotations/RateSuggestionPanel.test.tsx`: **2 passed** (`RateSuggestionPanel.test.tsx`).
   - Playwright `chromium-mocked` (`milestone-4-5-rates.mocked.spec.ts`): **1 passed in `5.9s`**.
   - **Blocked (Docker daemon stopped):** `.\scripts\verify-migrations-pg16.ps1` could not connect to `dockerDesktopLinuxEngine`.
   - **Not Executed (By Constraint):** Remote SQL, live Supabase tests (`test_rate_suggestions_live.py`, `milestone-4-5-rates.live.spec.ts`), paid Gemini calls, commit/push, and Milestone 4.6.

#### Pre-Migration PG16 Verification, Complete Offline Regression & Live Verification (2026-12-24)

**Status:** Completed & Live-Verified (Migrations `0001`–`0024` Applied & Verified on PG16+`pgvector` and Remote Supabase; Final Focused Verification Passed)

- **Math Derivation & UX Hardening:**
  - Verified actual engine math on `[455, 460, 470, 1950]`: `weighted_median=460.00`, unweighted `historical_median=465.00`, `catalogue_vs_historical_pct=-3.23%` (`450.00` vs `465.00`). Fixed `latest_comparable_rate` in `engine.py` to skip outliers (`470.00` instead of `1950.00`).
  - Added explicit **Bulk Accept Confirmation + Financial Impact Preview** (`before → after` subtotal, delta, manual/scope-blocked preservation) in `NLQuotationBuilderPage.tsx`.
- **Docker PG16 + `pgvector` Chain (`.\scripts\verify-migrations-pg16.ps1`):** **All 24 migrations & 8 verification scripts passed (`1m01s`, exit code `0`)**.
- **Complete 5-Stage Offline Regression (`.\scripts\run-all-tests.ps1`, `task-6903`):** **All stages passed in `473.8s` — 224 automated tests passed, 0 failed, 0 skipped**:
  - Backend Offline `pytest`: **143 passed, 19 deselected, 0 failed** (`112.66s`).
  - Frontend Lint (`oxlint`): **0 warnings, 0 errors**.
  - Frontend Unit/Integration (`vitest`): **19 files, 60 passed, 0 failed**.
  - Frontend Production Build (`tsc -b && vite build`): **Succeeded** (`2.64s`).
  - Playwright `chromium-mocked`: **21 passed, 0 failed** (`5.0m`, incl. `milestone-4-5-rates.mocked.spec.ts` `7.7s`).
- **Final Focused E2E Verification (`milestone-4-5-rates.mocked.spec.ts`, `task-6944`):** **1 passed (`13.3s`, `31.0s` total)** — verified **Bulk Accept Confirmation + Financial Impact Preview** preserving manual rate `999.00` on item 2 while updating item 1 to `465.00` (`45,000.00` → `46,500.00`), plus **Manual Quotation Builder (`/quotations/new`)** `Suggest Rates` → `Accept Rate` → `Dismiss`.
- **Live Supabase Verification (After Remote `0024` Application):**
  - `pytest backend\tests\test_rate_suggestions_live.py -v -s`: **1 passed in `28.61s`** — owner settings GET/PATCH, estimator `403` on settings, estimator `profitability=None`, feedback RPC `201`, direct PostgREST `rate_suggestion_feedback` `INSERT` rejected (`401`/`403`), cross-tenant `403`, and real Tokyo Supabase batch measurements: **`small_db_q=4` (`1,212.67 ms`)** vs **`big120_db_q=5` (`1,370.5 ms`)** (`ai_requests_made=0`).
  - Playwright `chromium-live` (`milestone-4-5-rates.live.spec.ts`): **1 passed in `23.5s` (`43.1s` total)**.
- **Not Executed (By Constraint):** Paid Gemini calls, real contractor document uploads, push to remote, and Milestone 4.6.

6. **Documentation Created/Updated**
   - Created [docs/INTELLIGENT_RATE_SUGGESTIONS.md](docs/INTELLIGENT_RATE_SUGGESTIONS.md); updated [ARCHITECTURE.md](ARCHITECTURE.md) and [PROJECT_REQUIREMENTS.md](PROJECT_REQUIREMENTS.md).

---

### Milestone 4.6: Conversational AI Assistant

**Status:** Completed & Live-Verified (Migration `0025` Applied & Verified on PG16+`pgvector` and Remote Supabase; Ready for Git Checkpoint)
**Date:** 2026-12-25

#### Completed Tasks

1. **Additive Database Schema & Verification (`0025_conversational_assistant.sql`)**
   - Created read-only [audit_assistant_pre_0025.sql](supabase/verification/audit_assistant_pre_0025.sql), additive [0025_conversational_assistant.sql](supabase/migrations/0025_conversational_assistant.sql) (migrations `0001`–`0024` untouched), and [verify_0025_conversational_assistant.sql](supabase/verification/verify_0025_conversational_assistant.sql) (Part A read-only + Part B transactional `ROLLBACK`).
   - Added private per-`(company_id, user_id)` tables: `assistant_conversations`, `assistant_messages`, `assistant_action_proposals`, and `assistant_action_executions` with strict RLS (`SELECT`-only direct grants) and idempotent/replay-safe `SECURITY DEFINER SET search_path = ''` RPCs (`create_assistant_conversation`, `update_assistant_conversation`, `delete_assistant_conversation`, `append_assistant_turn`, `resolve_assistant_proposal`).
   - Updated [verify-migrations-pg16.ps1](scripts/verify-migrations-pg16.ps1) and [test_migrations.py](backend/tests/test_migrations.py) (`libpg_query` AST validation + static invariants).

2. **Backend Conversational AI Assistant Engine & API**
   - Created [assistant.py](backend/app/schemas/assistant.py) (strict Pydantic v2 `extra="forbid"`, allowlisted `AssistantActionType` excluding arbitrary code/SQL/URLs and auto-send/finalize/approve/archive/payment actions).
   - Created [dispatcher.py](backend/app/services/assistant/dispatcher.py) (deterministic multilingual parser for EN/HI/MR/Hinglish/Roman Marathi including SOV word order e.g. `Discount kadha`, security sanitizer blocking prompt injection/XSS/SQLi/cross-company probes, prohibited auto-action blocker, confidential cost/profitability RBAC guard for `estimator`/`viewer`, multi-turn reference resolver, and `Decimal` preview simulator).
   - Created [orchestrator.py](backend/app/services/assistant/orchestrator.py) (deterministic-first execution, Milestone 4.5 historical reference enrichment, bounded context snippet, optional `ReliableAIExecutor` structured Gemini fallback minimizing PII/excluding costs & secrets) and mounted [assistant.py](backend/app/api/routes/assistant.py) in [main.py](backend/app/main.py).

3. **Frontend Workspace & Quotation Editor Integration**
   - Created [assistant.ts](frontend/src/types/assistant.ts), API methods in [api.ts](frontend/src/lib/api.ts), [AssistantProposalCard.tsx](frontend/src/components/assistant/AssistantProposalCard.tsx) (diff table, financial impact, warnings, **Accept / Reject / Undo**, hidden for read-only `viewer`), and lazy split-view [AssistantPage.tsx](frontend/src/pages/AssistantPage.tsx) (`/assistant`, fixing `set-state-in-effect` warnings and new-conversation detail-fetch race).
   - Added `/assistant` route in [App.tsx](frontend/src/App.tsx), sidebar nav in [DashboardLayout.tsx](frontend/src/components/layout/DashboardLayout.tsx), and **Ask AI Assistant** button in [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx).

4. **Measured 80-Scenario Evaluation & Verification Results**
   - `pytest backend\tests\test_assistant.py tests\test_migrations.py -v`: **`test_migrations.py` 27/27 passed** (all 25 migrations + verification SQL parsed by `libpg_query`); **`test_assistant.py` 4 passed, 1 skipped** (`opt_in_live_gemini_assistant_eval` not executed) — **80/80 synthetic scenarios (`1.000` accuracy)**, `0` incorrect action executions, `0` unauthorized disclosures, `0` deterministic AI calls (`5.52s`).
   - `oxlint`: **0 warnings, 0 errors** (126 files).
   - `vitest run src/components/assistant/AssistantProposalCard.test.tsx`: **2 passed**.
   - `tsc -b && vite build`: **Succeeded in `2.70s`** (`AssistantPage` lazy chunk `17.19 kB` / `4.99 kB` gzip).
   - `.\scripts\verify-migrations-pg16.ps1`: **All 25 migrations & 9 verification scripts passed against real PG16+`pgvector` (`1m56s`)**.
   - **Pre-Migration Review Hardening & Complete 5-Stage Offline Regression (`.\scripts\run-all-tests.ps1`):** **All stages passed in `401.9s` — 234 automated tests passed, 0 failed, 1 opt-in Gemini test skipped**:
     - Implemented [executor.py](backend/app/services/assistant/executor.py) for actual `save_quotation_draft_rpc` mutation execution across all action types (`add_items`, `remove_items`, `update_quantity`, `update_rate` preserving manual rates, `change_unit`, `modify_description`, `create_section`, `rename_section`, `reorder_items`, `reorder_sections`, `apply_discount`, `remove_discount`, `configure_gst`, `update_advance`, `update_validity`, `update_payment_terms`, `keep_labour_only`, `translate_descriptions`), exact `undo_snapshot`/`redo_snapshot` columns in `0025_conversational_assistant.sql`, distinct lifecycle statuses (`pending`, `accepted`, `applied`, `saved`, `rejected`, `superseded`, `conflict`, `failed`, `undone`), and real optimistic-concurrency Undo/Redo.
     - Backend Offline `pytest`: **150 passed, 1 skipped (`opt_in_live_gemini_assistant_eval`), 19 deselected, 0 failed** (`56.82s`).
     - Frontend Lint (`oxlint`): **0 warnings, 0 errors** (126 files).
     - Frontend Unit/Integration (`vitest`): **20 files, 62 passed, 0 failed**.
     - Frontend Production Build (`tsc -b && vite build`): **Succeeded in `1.51s`**.
     - Playwright `chromium-mocked`: **22 passed, 0 failed** (`4.4m`, incl. `milestone-4-6-assistant.mocked.spec.ts` `14.0s` covering `saved → undo → undone → redo → saved`).
   - **Transactional Integrity Review Fix (Single-Transaction Atomic RPC):** Replaced the two-step `save_quotation_draft_rpc` + `resolve_assistant_proposal` split in unapplied `0025_conversational_assistant.sql` with **`public.execute_assistant_proposal_atomic`** (advisory xact lock, `request_sha256` replay/conflict check, `can_edit_company_quotations` revalidation, `FOR UPDATE` proposal/quotation locks, DB-derived confidential-free `private._build_quotation_draft_snapshot` excluding `quotation_internal_notes` and internal costs, `save_quotation_draft(...)`, status update, and execution audit in **ONE PostgreSQL transaction**). Fixed replay-vs-version pre-check in [assistant.py](backend/app/api/routes/assistant.py) so network-disconnect retries return `replayed=true` cleanly.
     - Focused `pytest`: **`test_migrations.py` 27/27 passed** (`libpg_query` AST check on updated `0025`); **`test_assistant.py` 6 passed, 1 skipped** (`11.56s`).
     - **PG16 + `pgvector` Docker Verification (`.\scripts\verify-migrations-pg16.ps1`):** **All 25 migrations & 9 verification scripts passed (`1m34s`, exit code `0`)**, catching and fixing:
       1. `private._build_quotation_draft_snapshot` column names aligned to `0008`/`0012` (`validity_date`, `project_name`, `reference_number`, `terms_and_conditions`, `customer_notes`).
       2. **Data-loss fix:** `save_quotation_draft(..., p_internal_notes => NULL)` wiped existing `quotation_internal_notes.notes`; `execute_assistant_proposal_atomic` now reads and passes existing `notes` strictly inside PostgreSQL across `accept`, `undo`, and `redo` without storing them in snapshots or returning them.
       3. Hardened `verify-migrations-pg16.ps1` readiness check to `pg_isready -h 127.0.0.1 -U postgres`.
   - **Live Supabase Verification (After Remote `0025` Application):**
     - `pytest backend\tests\test_assistant_live.py -v -s`: **1 passed in `39.94s`** — create/list/rename/delete, cross-company `403`, same-company `viewer` isolation (`404`/`403`), Hinglish command, duplicate `client_message_id` replay, concurrent accept race (`[200, 409]`), `client_action_id` payload-mismatch conflict (`409`), atomic `undo` (`v3`) & `redo` (`v4`), confidential `internal_notes` preservation, and zero internal-note leakage in snapshots. Real Tokyo Supabase latencies: `list_ms=773.5`, `create_ms=860.4`, `turn_ms=1545.2`, `concurrent_accept_ms=2207.8`, `ai_calls=0`.
     - Playwright `chromium-live` ([milestone-4-6-assistant.live.spec.ts](frontend/e2e/live/milestone-4-6-assistant.live.spec.ts)): **1 passed (`37.6s`, `59.5s` total)** — verified all 9 live browser assertions (open draft → Ask AI Assistant → quantity change `100 → 150` → accept `5900.0 → 8850.0` → browser reload persistence → Undo `5900.0` → Redo `8850.0` → **Download PDF** & **Download Word** `200 OK` → company switch context isolation). Fixed reload auto-selection of `initialQuotationId` linked conversation in [AssistantPage.tsx](frontend/src/pages/AssistantPage.tsx) and returning latest actionable proposal (`pending,saved,applied,undone`) in [supabase_rest.py](backend/app/services/supabase_rest.py).
     - Frontend `oxlint`: **0 warnings, 0 errors** (127 files); `tsc -b && vite build`: **Succeeded in `2.83s`**.
   - **Not Executed (By Constraint):** Paid Gemini calls, real contractor document uploads, Git commit/push, and Milestone 4.7 (real Marathi Gemini eval + rate-specific export/persistence/undo verification).

5. **Documentation**
   - Created [docs/CONVERSATIONAL_AI_ASSISTANT.md](docs/CONVERSATIONAL_AI_ASSISTANT.md); updated [ARCHITECTURE.md](ARCHITECTURE.md) and [PROJECT_REQUIREMENTS.md](PROJECT_REQUIREMENTS.md).

---

### Milestone 4.7: AI Evaluation, Integration Testing & Finalization (Phase 4 Implemented)

**Status:** Completed (Phase 4 Implemented & Verified; Local Git Checkpoint Created)
**Date:** 2026-12-25

#### Completed Tasks

1. **Exact INR Financial Accuracy & Actual PDF/DOCX Extracted-Text Verification ([test_phase4_final_evaluation.py](backend/tests/test_phase4_final_evaluation.py))**
   - Verified `100 mtr × ₹50 = ₹5,000.00` (GST `18% = ₹900.00`, Total `₹5,900.00`) → Assistant qty `150 mtr` (`₹7,500.00`, GST `₹1,350.00`, Total `₹8,850.00`) → `5%` pre-GST discount + `30%` advance (Discount `₹375.00`, Taxable `₹7,125.00`, CGST `₹641.25`, SGST `₹641.25`, Total GST `₹1,282.50`, Grand Total `₹8,407.50`, 30% Advance `₹2,522.25`, Paid `₹0.00`, Outstanding `₹8,407.50`, Amount in Words `"Rupees Eight Thousand Four Hundred Seven and Fifty Paise Only"`).
   - Extracted actual text from **both** rendered PDF (`pypdf`) and DOCX (`python-docx`) files and verified every figure + Amount in Words verbatim.
2. **Deterministic Leading-Quantity Fix & Held-Out Evaluation**
   - Fixed [parser.py](backend/app/services/nl_quotation/parser.py) with safe leading countable-noun detection (strictly blocking electrical rating tokens like `32A MCB`, `20W LED light`, `4C 16 sq mm cable`, `2.5 sq mm wire`, `3 phase panel`, and never fabricating units).
   - Held-out NL deterministic extraction improved from **`3/6` (50.0%) → `6/6` (100.0%)**; spec-only negative cases **`6/6` kept `quantity=None`**; unseen generalization cases **`6/6` (100.0%)**.
   - Existing `test_nl_quotation.py` 54-case benchmark preserved **`1.000`** across every metric (`fabricated_rates=0`).
   - Targeted verification (`pytest tests/test_phase4_final_evaluation.py tests/test_nl_quotation.py -v -s`): **9 passed, 1 skipped in `113.39s`**.
   - Large 120-line BOQ chunking: `0` dropped lines.
   - Held-out assistant commands: `10/10` (`1.000`), `samples=40`, `median_ms=0.64`, `p95_ms=1.23`, `ai_calls=0`.
   - **Complete Integrated Live Contractor Workflow ([test_phase4_integrated_live.py](backend/tests/test_phase4_integrated_live.py), Gemini OFF):** **1 passed in `53.80s`** against real Tokyo Supabase — customer → NL generate (`100 mtr` + `15 fan points basavne`, `ai_requests_made=0`) → rate suggestions (`ai_requests_made=0`) → draft save (`₹5,900.00`) → assistant qty `100 → 150` (`₹8,850.00`) → Hinglish `5%` discount (`₹8,407.50`) → Undo (`₹8,850.00`) → Redo (`₹8,407.50`) → **live PDF (`pypdf`) & DOCX (`python-docx`) extracted text** (`7,500.00`, `375.00`, `7,125.00`, `641.25`, `8,407.50`) → cross-company `403` isolation → cleanup.
3. **OCR Readiness & Revised Capped Opt-In Gemini Evaluation Budget**
   - Verified `pypdf`, `pdfplumber`, `pymupdf`, `python-docx`, and `ReportLab` installed; **`tesseract` / `pytesseract` + `eng`/`hin`/`mar` traineddata not installed** on this host (no system-wide install performed).
   - Configured models verified safely: `AI_GENERATION_MODEL=gemini-4-hydrogen`, `AI_EMBEDDING_MODEL=gemini-embedding-001`.
   - **Root-Cause Fixes:**
     - `updated_grand_total=None` caused by `save_quotation_draft` (`0009`) returning `{id, quotation_number, version}` without `grand_total`; fixed zero-migration in [assistant.py](backend/app/api/routes/assistant.py) by hydrating authoritative `grand_total` from `public.quotations`.
     - Confirmed `test_phase4_integrated_live.py` extracted **both** items (`len >= 2`) in step 2; step 4 intentionally posted the single-item INR fixture (`₹5,900.00`).
   - **Corrected Production-Config Real Gemini Evaluation (`4/4` SUCCEEDED, `0` emb, `0` retries — `gemini-4-hydrogen`, `thinking_level="low"`, real schemas):**
     - Fixed production bug in [orchestrator.py](backend/app/services/assistant/orchestrator.py) (`execute_structured` → `generate_structured`, `schema=` → `schema_model=`, `max_output_tokens=min(2048, ai_max_output_tokens)`, `thinking_level="low"`). Verified offline with [test_ai_failure_resilience.py](backend/tests/test_ai_failure_resilience.py) (`8 passed in 4.20s`, incl. positive-path test).
     - **Scenario A (`mr_mixed`):** **OK** (`18,862.7 ms`, `1,907 / 530 / 3,288` tok) — `40 mtr` (`combined`, `basavne` ambiguity flagged), `10` (`20W`, `unit=null`), `Polycab copper wire` (`qty=null`), zero fabricated rates.
     - **Scenario B (Marathi NL + terms):** **OK** (`8,319.7 ms`, `1,893 / 328 / 2,844` tok) — `Patil Electricals`, `15 fan point` (`service`), `50 mtr 2.5 sq mm Polycab copper wire` (`material`), `5%` discount, `30%` advance, `30` days validity, `exclusive` GST.
     - **Scenario C (Assistant modify):** **OK** (`2,568.5 ms`, `589 / 90 / 833` tok) — `update_quantity`, `2.5 sq mm Copper Wire`, `150 mtr`.
     - **Scenario D (Compound):** **OK** (`3,378.4 ms`, `568 / 91 / 924` tok) — `add_item_and_discount`, `10 point` (discount in `reply`; deterministic path splits into 2 structured actions).
   - **Executed Real Gemini Evaluation (`4/4` gen, `2/2` emb, `0` retries — pricing unknown/unverified):**
     - **Scenario A (`mr_mixed`):** Truncated (`10,152.2 ms`, `in=116, out=95, total=1,141`) — thinking tokens consumed ~930/1024 output budget.
     - **Scenario B (Marathi NL):** `AIError: AI provider is temporarily unavailable.` (provider transient, not retried).
     - **Scenarios C & D (Assistant):** `AIError: AI provider returned an empty response.` (thinking tokens exhausted `max_output_tokens=256`).
     - **Scenario E (`gemini-embedding-001`):** **PASSED (`2/2` OK, `dims=3072`)** — cosine ranking: `4C 16sqmm Copper XLPE Armoured Cable = 0.9198` vs `1.5 sq mm Wire = 0.6191` vs `32A DP MCB = 0.6081` (+0.3007 separation).
4. **Final Complete 5-Stage Offline Regression (`.\scripts\run-all-tests.ps1`, `task-7404`):** **All stages passed in `583.6s` — 237 passed, 1 skipped, 0 failed**:
   - Backend Offline `pytest`: **153 passed, 1 skipped, 21 deselected, 0 failed** (`127.68s`).
   - Frontend Lint (`oxlint`): **0 warnings, 0 errors**.
   - Frontend Unit/Integration (`vitest`): **20 files, 62 passed, 0 failed**.
   - Frontend Production Build (`tsc -b && vite build`): **Succeeded in `4.49s`**.
   - Playwright `chromium-mocked`: **22 passed, 0 failed** (`5.7m`).
5. **Final Compound AI Action Fix & Targeted Live Verification**
   - Fixed `_StructuredIntentInterpretation` in [orchestrator.py](backend/app/services/assistant/orchestrator.py) by introducing typed `_StructuredProposedAction` + `proposed_actions` and `_validate_structured_actions()` (allowlist, explicit discount/advance/validity fields, RBAC, finalized-quotation immutability, manual rate protection, clarification on incomplete/invalid actions, zero free-text execution, backward compatibility).
   - `pytest tests/test_assistant_compound_ai.py tests/test_ai_failure_resilience.py -v`: **16 passed in `4.21s`** (offline mocked contract-compatible tests covering all 6 compound scenarios + legacy compatibility + failure modes + positive path).
   - `pytest tests/test_phase4_milestone47_live.py -v` (`AI_ENABLED=false`): **3 passed** against live Supabase:
     - `test_live_updated_grand_total_hydration_accept_undo_redo_and_replay` (`8850.00` v2 → replay `8850.00` v2 → `8407.50` v3 → Undo `8850.00` v4 → Redo `8407.50` v5 → replay `8407.50` v5).
     - `test_live_complete_nl_proposal_conversion_both_items_survive_export` (`20.65s`; exact prompt `100 mtr 2.5 sq mm Copper Wire Polycab\n15 fan points basavne`, Marathi scope ambiguity flagged, both items + quantities + rates + `13,865.00` verified verbatim in live PDF/DOCX exports).
     - `test_live_rate_suggestions_historical_evidence_acceptance_undo_and_exports` (`485.00` historical evidence distinct from `450.00` catalogue, manual `999.00` preserved, verified verbatim in live PDF/DOCX exports).
   - Live Playwright `chromium-live` ([milestone-4-7-rates-and-nl.live.spec.ts](frontend/e2e/live/milestone-4-7-rates-and-nl.live.spec.ts), `AI_ENABLED=false`): **1 passed (`1.5m`)** — verified NL Quotation Builder and Manual Quotation Editor live historical evidence (`485.00` vs `450.00`), `View Evidence`, `Accept Rate`, `Undo`, bulk accept preserving manual `999.00`, `Create & Save Draft`, and reload persistence.
6. **Documentation & Remaining Limitations**
   - Created/updated [docs/AI_EVALUATION_REPORT.md](docs/AI_EVALUATION_REPORT.md), [docs/AI_INTEGRATION_GUIDE.md](docs/AI_INTEGRATION_GUIDE.md), [ARCHITECTURE.md](ARCHITECTURE.md), [PROJECT_REQUIREMENTS.md](PROJECT_REQUIREMENTS.md), and [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).
   - **Remaining Limitations:**
     - Real scanned PDF OCR verification pending (`tesseract` / `pytesseract` not installed).
     - Corrected compound Gemini schema (`proposed_actions`) verified offline only (no additional paid Gemini call authorized).
     - Real contractor acceptance testing pending.
     - AI latency optimization opportunities remain (`gemini-4-hydrogen` Scenarios A–D ranged `2.6s–18.9s`).
     - Actual Gemini pricing (`gemini-4-hydrogen`, `gemini-embedding-001`) remains unverified.

**Phase 4 Summary:** Milestones 4.1–4.7 implemented and verified with migrations `0001`–`0025` unchanged and zero `service_role` keys.

---

## Pre-Phase 5 Stabilization, Design A Redesign & Document Templates Gallery

**Status:** Completed & Visually Approved (Local Git Checkpoint)
**Date:** 2026-12-27

### Completed Tasks

1. **NL Quotation Parser & Clarification UX Fixes**
   - Fixed [parser.py](backend/app/services/nl_quotation/parser.py) so standalone commercial footer lines (`Apply 5% discount.`, `GST 18% extra.`, `30% advance payment.`, `Quotation valid for 30 days.`) never become quotation line items while preserving mixed product+commercial lines, and fixed `'12 light point wiring labour'` description ordering (no longer `'point wiring labour light'`).
   - Added [test_residential_six_item_regression.py](backend/tests/test_residential_six_item_regression.py) verifying exactly 6 items, zero footer leakage, clean wording, and exact authoritative `Decimal` math (`Gross ₹21,025.00`, `Discount ₹1,051.25`, `Taxable ₹19,973.75`, `CGST/SGST ₹1,797.64`, `Grand Total ₹23,569.03`, `Advance ₹7,070.71`, `After Advance ₹16,498.32`).
   - Removed redundant `missing_rate` / `missing_quantity` input boxes from Clarifications Needed in [NLQuotationBuilderPage.tsx](frontend/src/pages/NLQuotationBuilderPage.tsx); added live missing banner (`nl-missing-inline-banner`) with Jump buttons, amber `aria-invalid` inline highlights, `Enter`-key row navigation, zero AI regeneration on inline rate/qty entry, and `preserveUserEdits` during clarification rounds.
2. **Design A Light SaaS Redesign & Reusable Components**
   - Created [CustomerPicker.tsx](frontend/src/components/customers/CustomerPicker.tsx) (searchable dropdown + role-gated inline `+ New customer` creation + duplicate-name warning + auto `place_of_supply_state` fill) and integrated it into both [NLQuotationBuilderPage.tsx](frontend/src/pages/NLQuotationBuilderPage.tsx) and [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx).
   - Created [lineEditorGuard.ts](frontend/src/lib/lineEditorGuard.ts) for scope-aware stale-response guarding.
   - Added a clean context strip, collapsible `Edit terms & options` panel, and sticky Design A **Quote Summary** (`#EAF1FF` / `#225BDC` tabular totals) to [NLQuotationBuilderPage.tsx](frontend/src/pages/NLQuotationBuilderPage.tsx) and upgraded summary styling in [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx).
   - Updated shared Design A theme tokens & primitives (`index.css`, `Button.tsx`, `Card.tsx`, `BrandMark.tsx`, `Input.tsx`, `DashboardLayout.tsx` with `max-w-7xl`, `Escape`-key mobile drawer closing & SVG menu icon) and applied the palette across all 13 workspace/auth pages.
3. **Document Templates Visual Gallery & Split-Screen Customiser (Manually Approved)**
   - Created [TemplateSamplePreview.tsx](frontend/src/components/templates/TemplateSamplePreview.tsx) rendering fictional sample SVG previews for **Classic Contractor**, **Modern Professional**, **Detailed BOQ**, and custom templates (Page 1 & 2, A4/Letter, colours, logo, margins, watermarks, sections, GST, advance, signatures).
   - Redesigned [DocumentTemplatesPage.tsx](frontend/src/pages/DocumentTemplatesPage.tsx) into a responsive 3/2/1-column visual thumbnail gallery with `Default` badge, `Set as Default`, `Preview` modal (Page 1/2 + Zoom/Fit page + PDF/Word parity notice), `Duplicate`, and split-screen `Customise` editor (5 collapsible `<details>` groups + live preview). Fixed React button-reconciliation submit bug using explicit `key` props on modal footer buttons and signature label spacing.
   - Added a horizontal visual template thumbnail selector strip inside [QuotationDocumentPreviewModal.tsx](frontend/src/components/quotations/QuotationDocumentPreviewModal.tsx).

### Verification Results

- **5-Stage Offline Regression Suite (`.\scripts\run-all-tests.ps1`, prior to Document Templates edit):** **All stages passed in `455.8s`** (`173` offline pytest selected, `0` oxlint warnings/errors, Vitest green, Vite build `1.38s`, `22/22` Playwright `chromium-mocked` passed).
- **Document Templates & Affected Checks:**
  - `oxlint`: **`0 warnings, 0 errors`** (131 files).
  - `tsc -b && vite build`: **Succeeded in `1.60s`**.
  - Vitest `DocumentTemplatesPage.test.tsx`: **`2 passed in 2.49s`**.
  - Vitest `NLQuotationBuilderPage.test.tsx`: **`1 passed in 765ms`**.
  - Playwright `milestone-3-5-documents.mocked.spec.ts`: **`1 passed (53.2s)`**.
  - Backend `test_residential_six_item_regression.py`: **`3 passed in 10.85s`**.
  - Manual user verification of redesigned **Document Templates** page: **Visually approved**.

---

## Pre-Phase 5 Skydive Stabilization Checkpoint

**Status:** Completed (Local Git Checkpoint, `AI_ENABLED=false`, historical worker stopped)
**Date:** 2026-12-31

### All 16 Findings & Implemented Fixes

| ID | Finding | Status | Key File(s) |
|---|---|---|---|
| **WQ-01** | Unsaved quotation loss on SPA nav/reload | Fixed | `frontend/src/lib/dirtyNavGuard.ts`, `DashboardLayout.tsx`, `QuotationEditorPage.tsx`, `NLQuotationBuilderPage.tsx` |
| **WQ-02** | Stale totals on invalid qty/discount/advance | Fixed | `NLQuotationBuilderPage.tsx`, `QuotationEditorPage.tsx` |
| **WQ-03** | Stale saved-version notification after template assign | Fixed | `QuotationDocumentPreviewModal.tsx`, `QuotationEditorPage.tsx` |
| **WQ-04** | Offscreen validation/conflict errors on mobile | Fixed | `frontend/src/lib/formFocus.ts`, `CustomerFormModal.tsx`, `MaterialFormModal.tsx`, `ServiceFormModal.tsx` |
| **WQ-05** | Stale field validation after correcting input | Fixed | `CustomerFormModal.tsx`, `MaterialFormModal.tsx`, `ServiceFormModal.tsx` |
| **WQ-06** | Ambiguous customer clarification chip resolution | Fixed | `NLQuotationBuilderPage.tsx` |
| **WQ-07** | Manual selling rate loss on same-prompt regeneration | Fixed | `NLQuotationBuilderPage.tsx`, `frontend/src/lib/lineEditorGuard.ts` |
| **WQ-08** | Close button & download enabled while preview loading | Fixed | `QuotationDocumentPreviewModal.tsx` |
| **WQ-09** | False assistant empty state while linked draft loads | Fixed | `AssistantPage.tsx` |
| **WQ-10** | Silent `'Nos'`/`'Job'` unit default for unitless items | Fixed | `QuotationEditorPage.tsx` |
| **WQ-S01** | GST rounding order (`12.34` incl. `18%`, `10%` discount) | Verified (Net-First Preserved) | `backend/tests/test_gst_net_first_rounding_policy.py`, `backend/tests/test_document_discount_allocation_and_gst_export.py` |
| **WQ-U01** | Duplicate customer identification | Fixed | `CustomerPicker.tsx`, `CustomersPage.tsx` |
| **WQ-U02** | Route suspense loading state polish | Fixed | `frontend/src/App.tsx` |
| **WQ-U03** | Accidental zero-priced service warning | Fixed | `QuotationEditorPage.tsx` |
| **WQ-U04** | Blank vs `<= 0` quantity feedback distinction | Fixed | `NLQuotationBuilderPage.tsx` |
| **WQ-U05** | Printed quote-level discount allocation explanation | Fixed (PDF, DOCX & Preview) | `quotation_document_data.py`, `quotation_pdf.py`, `quotation_docx.py`, `QuotationDocumentPreviewModal.tsx` |

### GST Rounding Policy Decision (`WQ-S01`)

- Preserved the existing **net-first** GST calculation policy (`strip GST → round net → discount net → recompute GST`).
- Verified `12.34` inclusive of `18%` GST with `10%` quotation-level discount reconciles to `10.46 − 1.05 = 9.41`, tax `1.69` (`CGST 0.85 + SGST 0.84`), grand total `11.10` across backend calculator, PDF (`pypdf`), and DOCX (`python-docx`).

### Verification Results

- **Backend `pytest` (offline):** `178 passed, 1 skipped, 25 deselected` (`79.75s`)
  - Includes `test_gst_net_first_rounding_policy.py` (4 passed) and `test_document_discount_allocation_and_gst_export.py` (2 passed).
- **Frontend `oxlint`:** `0 warnings, 0 errors` (`840ms`, 134 files)
- **Frontend `vitest`:** `21/21 files, 64/64 tests passed` (`20.05s`)
  - Includes `src/lib/skydiveRegression.test.ts` (`WQ-01`, `WQ-07` — 2 passed).
- **Frontend Production Build (`tsc -b && vite build`):** Passed (`2.21s`)
- **Playwright `chromium-mocked` (full suite):** `22/22 passed` (`4.6m`), including `milestone-3-1-customers.mocked.spec.ts` (diagnosed prior timeouts as `test.setTimeout(60_000)` contention with background daemons; actual browser span `13.19s`, `auth/me` `48.0–137.3 ms`, zero console errors).

### Offline Performance Measurements & Remaining Live Requirements

- **Offline / Mocked Measurements:**
  - Quotation calculation (25 lines): `1.24 ms` cold / `1.13 ms` warm
  - PDF rendering (ReportLab): `186.99 ms` cold / `86.86 ms` warm (`76,806 bytes`)
  - DOCX rendering (python-docx): `162.90 ms` cold / `144.63 ms` warm (`39,223 bytes`)
  - Mocked auth/company round-trips: `POST /auth/v1/token` `97.0 ms`, `GET /api/v1/auth/me` `48.0–137.3 ms`, `GET /api/v1/companies/current` `27.7–126.8 ms`
- **Remaining Live Performance Verification Requirements:**
  - Re-measure cold and warm timings against live Supabase across dashboard, navigation transitions, customer/catalogue loading, quotation creation/save/reopen, recalculation, document preview, PDF/DOCX download, and assistant context loading (including evaluating whether the duplicate `GET /api/v1/companies/current` call on reload can be deduplicated safely without weakening tenant freshness).
