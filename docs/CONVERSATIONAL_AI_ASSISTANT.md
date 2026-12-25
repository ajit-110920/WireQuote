# WireQuote — Conversational AI Assistant (Milestone 4.6)

## Overview

The WireQuote Conversational AI Assistant enables electrical contractors to create, review, understand, and propose modifications to quotations through natural conversation across **English, Hindi, Marathi, Hinglish, and Romanized Marathi** — while preserving strict multi-tenant security, financial integrity, and explicit human confirmation before any quotation change is applied.

It reuses verified Milestones 4.1–4.5:
- **4.1 AI Infrastructure:** `ReliableAIExecutor`, bounded retries, token reservations, and HMAC-attested usage logs.
- **4.2 Historical Document Intelligence:** Approved historical extraction items and source references.
- **4.3 Intelligent Catalogue Matching:** Electrical specification preservation and catalogue lookups.
- **4.4 Natural Language Quotation Builder:** Multilingual extraction & sanitizer utilities.
- **4.5 Intelligent Rate Suggestions:** Weighted median historical rate recommendations and owner/admin-only profitability separation.

## Architecture

### Additive Database Migration (`0025_conversational_assistant.sql`)
Does **not** modify applied migrations `0001`–`0024`.
- `public.assistant_conversations`: Private per `(company_id, user_id)` conversations storing `preferred_language`, optional `active_quotation_id`, separate structured `context_state` (references, undo/redo stacks, last intent), bounded `context_summary`, and `message_count`.
- `public.assistant_messages`: Turn messages with `role`, `content`, `detected_language`, `structured_payload`, `orchestration_mode`, and unique partial index on `client_message_id` for idempotent retry safety.
- `public.assistant_action_proposals`: Structured pending/accepted/rejected/superseded/conflict/undone proposals bound to `target_quotation_id` and `expected_quotation_version`.
- `public.assistant_action_executions`: Immutable audit & request-hash replay-protection log with unique `(company_id, user_id, client_action_id)` and `request_sha256`.
- **Strict RLS:** Every table enforces `user_id = auth.uid() AND public.is_company_member(company_id)` with `SELECT`-only direct grants. All mutations go through `SECURITY DEFINER SET search_path = ''` RPCs (`create_assistant_conversation`, `update_assistant_conversation`, `delete_assistant_conversation`, `append_assistant_turn`, **`execute_assistant_proposal_atomic`**).
- **Single-Transaction Atomicity:** `execute_assistant_proposal_atomic` executes advisory locking, `can_edit_company_quotations` revalidation, `request_sha256` replay/conflict checking, `FOR UPDATE` locks on proposal & quotation, server-derived confidential-free `undo_snapshot`/`redo_snapshot` capture (`private._build_quotation_draft_snapshot`, excluding `quotation_internal_notes` and internal costs), `save_quotation_draft(...)`, proposal status transition, and audit insert inside **one PostgreSQL transaction**. No client can forge snapshots or fake `'saved'` outcomes.

### Backend Engine (`backend/app/services/assistant/`)
- `dispatcher.py`: Deterministic multilingual intent parser, security sanitizer (blocks prompt injection, XSS, SQLi, cross-company probes), prohibited-action blocker (never auto-sends, finalizes, approves, archives, or records payments), confidential cost/profitability RBAC guard (`owner`/`admin` only), multi-turn reference resolver, and pure `Decimal` preview simulator using `calculate_quotation_totals`.
- `orchestrator.py`: Deterministic-first orchestration (zero unnecessary AI calls). Enriches historical rate lookups with authorized approved references. Invokes `ReliableAIExecutor` structured Gemini fallback only when explicitly requested and AI is enabled/configured, sending minimal sanitized context without secrets, internal costs, or unnecessary customer PII.
- API Router (`backend/app/api/routes/assistant.py`):
  - `GET /api/v1/assistant/suggested-prompts`
  - `GET / POST /api/v1/assistant/conversations`
  - `GET / PATCH / DELETE /api/v1/assistant/conversations/{id}`
  - `POST /api/v1/assistant/conversations/{id}/messages` (idempotent on `client_message_id`)
  - `POST /api/v1/assistant/proposals/{id}/resolve` (`accept`, `reject`, `undo`; replay-safe via `client_action_id`; optimistic concurrency `version` check returning HTTP `409` on stale quotation)

### Frontend Workspace (`frontend/src/`)
- [AssistantPage.tsx](file:///e:/WireQuote/frontend/src/pages/AssistantPage.tsx) (`/assistant`): Split-view desktop & responsive mobile layout with New Chat, Conversation History, Rename/Delete, Language selector, Contextual Suggested Prompts, Multiline Input (`Ctrl+Enter`), Cancel Generation (`AbortController`), Retry Failed Message (preserving `client_message_id`), Copy Response, Reference Cards, Clarification Buttons, and Active Quotation Context preview.
- [AssistantProposalCard.tsx](file:///e:/WireQuote/frontend/src/components/assistant/AssistantProposalCard.tsx): Review card displaying Current vs Proposed values, Previous Total → Updated Total, Financial Difference, Warnings/Assumptions, **Accept Changes**, **Reject**, and **Undo Change** (hidden for read-only `viewer` role).
- Editor entry point: **Ask AI Assistant** button in [QuotationEditorPage.tsx](file:///e:/WireQuote/frontend/src/pages/QuotationEditorPage.tsx) linking straight to `/assistant?quotationId=<id>`.

## Action System & Financial Safeguards
- Strictly allowlisted `AssistantActionType` enum validated via Pydantic v2 (`extra="forbid"`).
- Zero arbitrary code, SQL, URLs, or dynamic API execution.
- Finalized quotations (`sent`, `accepted`, `rejected`, `expired`, `superseded`) are immutable; mutation commands propose creating a new editable revision instead.
- Internal purchase costs, margins, and profitability are strictly denied for `estimator` and `viewer` roles.
- Manual rates remain preserved; zero rates are never invented silently.

## Quality Evaluation (80 Synthetic Scenarios)
Run in [test_assistant.py](file:///e:/WireQuote/backend/tests/test_assistant.py):
- **Scenarios:** `80` (English, Hindi/Hinglish, Marathi/Roman Marathi, follow-ups, compound commands, BI queries, RBAC, finalized immutability, prohibited actions, prompt injection, large 55-item quotation)
- **Intent Accuracy:** `1.000` (`80/80`)
- **Incorrect Action Executions:** `0`
- **Unauthorized Disclosures:** `0`
- **Deterministic AI Calls:** `0`
- **Opt-in Real Gemini Eval:** `@pytest.mark.skip` placeholder preserved — **not executed** without explicit approval.

## Live Supabase Verification (`0025` Applied Remotely)
- **Live Backend ([test_assistant_live.py](file:///e:/WireQuote/backend/tests/test_assistant_live.py)):** **1 passed in `39.94s`** against real Tokyo Supabase (`list_ms=773.5`, `create_ms=860.4`, `turn_ms=1545.2`, `concurrent_accept_ms=2207.8`, `ai_calls=0`) — verified create/list/rename/delete, cross-company `403`, same-company `viewer` isolation (`404`/`403`), Hinglish command, duplicate `client_message_id` replay, concurrent accept race (`[200, 409]`), `client_action_id` payload-mismatch conflict (`409`), atomic `undo` (`v3`) & `redo` (`v4`), confidential `internal_notes` preservation, and zero internal-note leakage in snapshots.
- **Live Playwright E2E ([milestone-4-6-assistant.live.spec.ts](file:///e:/WireQuote/frontend/e2e/live/milestone-4-6-assistant.live.spec.ts)):** **1 passed (`37.6s`, `59.5s` total)** — verified all 9 end-to-end assertions: open draft quotation → Ask AI Assistant → quantity change (`100 → 150`) → accept (`saved`, `USD 5900.0 → USD 8850.0`) → browser reload persistence (auto-selects linked conversation & retains Undo/Redo) → Undo (`undone`, `USD 5900.0`) → Redo (`saved`, `USD 8850.0`) → Quotation Editor **Download PDF** & **Download Word** (`200 OK`, non-empty) → company switch clearing quotation context.

## Known Limitations & Milestone 4.7 Backlog
- Real Marathi Gemini live evaluation remains queued for Milestone 4.7 (alongside rate-specific export, persistence, and undo verification).
