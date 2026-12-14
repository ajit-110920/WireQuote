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
