# WireQuote — Project Requirements

## 1. Product Vision & Objective

WireQuote is a multi-tenant AI-powered quotation automation SaaS platform built for electrical contractors. Its core goal is to reduce manual quotation preparation time from **1–2 hours** down to **a few minutes**, while maintaining accurate pricing, consistent branding, and strict isolation between contracting companies.

## 2. Target Users & Multi-Tenancy Model

WireQuote serves multiple independent electrical contracting companies (tenants) on a shared platform. Each company operates in an isolated workspace with its own:

- Company profile and branding (logo, contact details, terms, styling — never hardcoded)
- Customers and project contacts
- Quotation templates and reusable sections
- Electrical work items catalog and labor/material unit definitions
- Historical pricing rates and markup rules
- Quotation records, revisions, and generated documents (PDF / Word)

## 3. Core Functional Scope (Across Phases)

1. **Multi-Tenant Foundation & Authentication**
   - User sign-up, login, session management, and company membership via Supabase Auth.
   - Strict tenant context enforcement on every API request and database query.
2. **Company Branding & Configuration**
   - Per-tenant branding assets stored in Supabase Storage and referenced dynamically.
3. **Catalog, Historical Rates & Customers**
   - CRUD management for customers, work items, templates, and historical unit rates.
4. **AI-Assisted Quotation Generation**
   - Transform contractor project notes, scope descriptions, or uploaded specifications into structured line-item quotations using company-specific items and historical rates.
5. **Quotation Review, Export & Versioning**
   - Review/edit AI-generated drafts, apply calculations/taxes/margins, and export branded **PDF** (`ReportLab`) and **Word `.docx`** (`python-docx`) documents.

## 4. Non-Functional & Engineering Requirements

- **Strict Multi-Tenant Isolation:** No tenant may read, write, or infer another tenant's data, templates, rates, or files. Enforce isolation at both the database (PostgreSQL Row-Level Security) and backend API layers.
- **No Hardcoded Tenant Data:** Zero company names, logos, addresses, tax rates, or pricing rules in source code.
- **Secret Management:** All keys, database URLs, and environment settings must be supplied via environment variables and excluded from version control.
- **Modular Architecture:** Clean separation between frontend UI, API client, FastAPI routers, domain services, and persistence adapters.
- **Dependency Stability:** Pin dependency versions and maintain lockfiles (`package-lock.json`, `requirements.lock`).
- **Verification Discipline:** Every implemented module must be covered by automated tests and verified end-to-end before advancing phases.

## 5. Phased Delivery Plan

- **Phase 1 — Foundation (Completed):** Repository structure, Git initialization, `.gitignore` & `.env.example`, React/TypeScript/Vite/Tailwind setup, FastAPI backend with `backend/.venv`, `/api/v1/health` endpoint, frontend-to-backend health verification, documentation, and initial test suites.
- **Phase 2 — Multi-Tenant Auth, Companies, Onboarding & Security (Completed):** Supabase Auth (PKCE), PostgreSQL schema & RLS (`0001`–`0003`), company onboarding, private logo storage, RBAC, and live multi-tenant isolation tests.
- **Phase 3 — Core Quotation & Business Modules (Completed — Live Verified):** Customers (`0004`), Materials Catalogue & confidential costs (`0005`/`0007`), Labour & Services Catalogue (`0006`), Quotation Creation & Calculation Engine (`0008`/`0009`), Document Templates & ReportLab PDF / `python-docx` DOCX generation (`0010`/`0011`), Quotation Lifecycle, Revisions, Requested Advance, Payment/Reversal Ledger, Immutable HMAC-Attested Finalized Snapshots (`quotation-documents`), Multi-Currency Dashboard Metrics, Lifecycle Constraint Alignment, and Frontend Bundle Code-Splitting (`0012`–`0014`).
- **Phase 4 — AI-Assisted Quotation Extraction & Generation (In Progress):** Milestones 4.1 (`0015`), 4.2 (`0016`–`0021`), 4.3 (`0022`), 4.4 (`0023`, committed at `fb97adf`), and 4.5 (`0024`, committed at `3e290dd`) are completed and live-verified. Milestone 4.6 Conversational AI Assistant (`0025`, multilingual deterministic-first workspace with strict action previews, RBAC, and replay-safe persistence) is offline-implemented and PG16+`pgvector` verified — ready for remote Supabase migration `0025` and live verification. Milestone 4.7 (real Marathi Gemini evaluation + rate-specific export/persistence/undo verification) remains queued.

