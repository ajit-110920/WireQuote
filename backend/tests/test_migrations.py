"""Static integrity checks for Milestone 2.2 SQL migration and verification files."""

from pathlib import Path
import re
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
VERIFICATION_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_2_2.sql"
VERIFICATION_3_1_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_1.sql"
VERIFICATION_3_2_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_2.sql"
VERIFICATION_3_3_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_3.sql"
AUDIT_0007_FILE = REPO_ROOT / "supabase" / "verification" / "audit_materials_duplicates_pre_0007.sql"
VERIFICATION_0007_FILE = REPO_ROOT / "supabase" / "verification" / "verify_0007_materials_duplicate_protection.sql"
VERIFICATION_3_4_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_4.sql"
AUDIT_0009_FILE = REPO_ROOT / "supabase" / "verification" / "audit_quotations_pre_0009.sql"
VERIFICATION_0009_FILE = REPO_ROOT / "supabase" / "verification" / "verify_0009_quotation_financial_integrity.sql"
VERIFICATION_3_5_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_5.sql"
VERIFICATION_0011_FILE = REPO_ROOT / "supabase" / "verification" / "verify_0011_quotation_template_concurrency_guard.sql"
AUDIT_0012_FILE = REPO_ROOT / "supabase" / "verification" / "audit_quotations_pre_0012.sql"
VERIFICATION_3_6_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_3_6.sql"
AUDIT_0014_FILE = REPO_ROOT / "supabase" / "verification" / "audit_quotations_constraints_pre_0014.sql"
VERIFICATION_0014_FILE = REPO_ROOT / "supabase" / "verification" / "verify_0014_quotation_lifecycle_constraint_fix.sql"
VERIFICATION_4_1_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_4_1.sql"
VERIFICATION_4_2_FILE = REPO_ROOT / "supabase" / "verification" / "verify_milestone_4_2.sql"
VERIFICATION_0017_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0017_historical_worker_ai_usage_completion_fix.sql"
)
VERIFICATION_0018_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0018_historical_hybrid_search_runtime_fix.sql"
)
VERIFICATION_0019_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0019_historical_worker_security_hardening.sql"
)
VERIFICATION_0020_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0020_historical_chunk_item_fk_set_null_fix.sql"
)
VERIFICATION_0021_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0021_historical_review_chunk_invalidation.sql"
)
AUDIT_0022_FILE = (
    REPO_ROOT / "supabase" / "verification" / "audit_catalogue_matching_pre_0022.sql"
)
VERIFICATION_0022_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0022_catalogue_matching.sql"
)
AUDIT_0023_FILE = (
    REPO_ROOT / "supabase" / "verification" / "audit_quotation_idempotency_pre_0023.sql"
)
VERIFICATION_0023_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0023_quotation_draft_idempotency.sql"
)
AUDIT_0024_FILE = (
    REPO_ROOT / "supabase" / "verification" / "audit_rate_suggestions_pre_0024.sql"
)
VERIFICATION_0024_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0024_rate_suggestions.sql"
)
AUDIT_0025_FILE = (
    REPO_ROOT / "supabase" / "verification" / "audit_assistant_pre_0025.sql"
)
VERIFICATION_0025_FILE = (
    REPO_ROOT / "supabase" / "verification" / "verify_0025_conversational_assistant.sql"
)


def test_migration_files_exist_in_order() -> None:
    expected = [
        "0001_initial_schema.sql",
        "0002_grants_rls_and_functions.sql",
        "0003_storage_company_assets.sql",
        "0004_customers.sql",
        "0005_materials_catalogue.sql",
        "0006_services_catalogue.sql",
        "0007_materials_duplicate_protection.sql",
        "0008_quotations.sql",
        "0009_quotation_financial_integrity.sql",
        "0010_quotation_document_templates.sql",
        "0011_quotation_template_concurrency_guard.sql",
        "0012_quotation_lifecycle_advance_payments.sql",
        "0013_quotation_immutable_snapshots.sql",
        "0014_quotation_lifecycle_constraint_fix.sql",
        "0015_ai_infrastructure.sql",
        "0016_historical_document_intelligence.sql",
        "0017_historical_worker_ai_usage_completion_fix.sql",
        "0018_historical_hybrid_search_runtime_fix.sql",
        "0019_historical_worker_security_hardening.sql",
        "0020_historical_chunk_item_fk_set_null_fix.sql",
        "0021_historical_review_chunk_invalidation.sql",
        "0022_catalogue_matching.sql",
        "0023_quotation_draft_idempotency.sql",
        "0024_rate_suggestions_feedback.sql",
        "0025_conversational_assistant.sql",
    ]
    for filename in expected:
        assert (MIGRATIONS_DIR / filename).is_file(), f"Missing {filename}"
    assert VERIFICATION_FILE.is_file()
    assert VERIFICATION_3_1_FILE.is_file()
    assert VERIFICATION_3_2_FILE.is_file()
    assert VERIFICATION_3_3_FILE.is_file()
    assert AUDIT_0007_FILE.is_file()
    assert VERIFICATION_0007_FILE.is_file()
    assert VERIFICATION_3_4_FILE.is_file()
    assert AUDIT_0009_FILE.is_file()
    assert VERIFICATION_0009_FILE.is_file()
    assert VERIFICATION_3_5_FILE.is_file()
    assert VERIFICATION_0011_FILE.is_file()
    assert AUDIT_0012_FILE.is_file()
    assert VERIFICATION_3_6_FILE.is_file()
    assert AUDIT_0014_FILE.is_file()
    assert VERIFICATION_0014_FILE.is_file()
    assert VERIFICATION_4_1_FILE.is_file()
    assert VERIFICATION_4_2_FILE.is_file()
    assert VERIFICATION_0017_FILE.is_file()
    assert VERIFICATION_0018_FILE.is_file()
    assert VERIFICATION_0019_FILE.is_file()
    assert VERIFICATION_0020_FILE.is_file()
    assert VERIFICATION_0021_FILE.is_file()
    assert AUDIT_0022_FILE.is_file()
    assert VERIFICATION_0022_FILE.is_file()


def test_all_public_tables_have_rls_enabled_and_explicit_grants() -> None:
    schema_sql = (MIGRATIONS_DIR / "0001_initial_schema.sql").read_text(encoding="utf-8")
    rls_sql = (MIGRATIONS_DIR / "0002_grants_rls_and_functions.sql").read_text(encoding="utf-8")

    created_tables = re.findall(r"CREATE TABLE IF NOT EXISTS public\.(\w+)", schema_sql)
    assert set(created_tables) == {"profiles", "companies", "company_members"}

    for table in created_tables:
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in rls_sql
        assert f"REVOKE ALL ON TABLE public.{table} FROM PUBLIC, anon, authenticated;" in rls_sql


def test_security_definer_functions_lock_search_path() -> None:
    for sql_file in MIGRATIONS_DIR.glob("*.sql"):
        raw_content = sql_file.read_text(encoding="utf-8")
        content = re.sub(r"--.*", "", raw_content)
        # Every SECURITY DEFINER declaration must be paired closely with SET search_path = ''
        matches = list(re.finditer(r"SECURITY DEFINER", content))
        assert all(
            "SET search_path = ''" in content[m.start() : m.start() + 120]
            for m in matches
        ), f"SECURITY DEFINER without fixed search_path in {sql_file.name}"


def test_storage_bucket_is_private_and_tenant_scoped() -> None:
    storage_sql = (MIGRATIONS_DIR / "0003_storage_company_assets.sql").read_text(encoding="utf-8")
    assert "'company-assets'" in storage_sql
    assert "false" in storage_sql
    assert "public.is_company_member" in storage_sql
    assert "public.is_company_admin" in storage_sql


def test_customers_migration_enforces_rls_no_delete_and_archive_guard() -> None:
    customers_sql = (MIGRATIONS_DIR / "0004_customers.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE public.customers ENABLE ROW LEVEL SECURITY;" in customers_sql
    assert "REVOKE ALL ON TABLE public.customers FROM PUBLIC, anon, authenticated;" in customers_sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.customers TO authenticated;" in customers_sql
    assert "GRANT DELETE ON TABLE public.customers" not in customers_sql
    assert "is_company_admin(OLD.company_id)" in customers_sql
    assert "DEFAULT 'India'" in customers_sql


def test_materials_migration_enforces_cost_isolation_composite_fks_and_no_delete() -> None:
    materials_sql = (MIGRATIONS_DIR / "0005_materials_catalogue.sql").read_text(encoding="utf-8")
    for tbl in ("material_categories", "material_units", "materials", "material_costs"):
        assert f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;" in materials_sql
        assert f"GRANT DELETE ON TABLE public.{tbl}" not in materials_sql
    assert "REFERENCES public.material_categories(company_id, id)" in materials_sql
    assert "REFERENCES public.material_units(company_id, id)" in materials_sql
    assert "REFERENCES public.materials(company_id, id)" in materials_sql
    assert "numeric(12, 2)" in materials_sql
    assert "numeric(5, 2)" in materials_sql
    assert "USING (public.is_company_admin(company_id))" in materials_sql
    assert "import_materials_batch" in materials_sql


def test_services_migration_enforces_cost_isolation_composite_fks_db_uniques_and_no_delete() -> None:
    services_sql = (MIGRATIONS_DIR / "0006_services_catalogue.sql").read_text(encoding="utf-8")
    for tbl in ("service_categories", "services", "service_costs"):
        assert f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;" in services_sql
        assert f"GRANT DELETE ON TABLE public.{tbl}" not in services_sql
    assert "REFERENCES public.service_categories(company_id, id)" in services_sql
    assert "REFERENCES public.material_units(company_id, id)" in services_sql
    assert "REFERENCES public.services(company_id, id)" in services_sql
    assert "uq_services_company_lower_code" in services_sql
    assert "uq_services_company_lower_name" in services_sql
    assert "pg_advisory_xact_lock" in services_sql
    assert "numeric(12, 2)" in services_sql
    assert "numeric(5, 2)" in services_sql
    assert "USING (public.is_company_admin(company_id))" in services_sql
    assert "import_services_batch" in services_sql


def test_0007_materials_duplicate_protection_and_read_only_audit() -> None:
    audit_sql = AUDIT_0007_FILE.read_text(encoding="utf-8")
    upper_audit = re.sub(r"--.*", "", audit_sql).upper()
    for dml in ("INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "TRUNCATE"):
        assert not re.search(rf"\b{dml}\b", upper_audit), f"Audit script must be read-only; found {dml}"

    m0007_sql = (MIGRATIONS_DIR / "0007_materials_duplicate_protection.sql").read_text(encoding="utf-8")
    assert "uq_materials_company_identity" in m0007_sql
    assert "WHERE material_code IS NULL" in m0007_sql
    assert "pg_advisory_xact_lock" in m0007_sql
    assert "DROP FUNCTION IF EXISTS public.import_materials_batch(uuid, jsonb);" in m0007_sql
    assert "p_skip_duplicates boolean DEFAULT false" in m0007_sql
    assert "REVOKE ALL ON FUNCTION public.import_materials_batch(uuid, jsonb, boolean) FROM PUBLIC, anon;" in m0007_sql
    assert "GRANT EXECUTE ON FUNCTION public.import_materials_batch(uuid, jsonb, boolean) TO authenticated;" in m0007_sql


def test_quotations_migration_enforces_rls_snapshots_atomic_numbering_and_concurrency() -> None:
    m0008_sql = (MIGRATIONS_DIR / "0008_quotations.sql").read_text(encoding="utf-8")
    verify_sql = VERIFICATION_3_4_FILE.read_text(encoding="utf-8")

    for table in (
        "quotation_number_configs",
        "quotation_number_sequences",
        "quotations",
        "quotation_internal_notes",
        "quotation_sections",
        "quotation_items",
    ):
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in m0008_sql
        assert table in verify_sql

    assert "REVOKE ALL ON TABLE" in m0008_sql
    assert "GRANT SELECT ON TABLE public.quotation_number_sequences TO authenticated;" in m0008_sql
    assert "uq_customers_company_id UNIQUE (company_id, id)" in m0008_sql
    assert "fk_quotations_company_customer" in m0008_sql
    assert "fk_quotation_items_company_material" in m0008_sql
    assert "fk_quotation_items_company_service" in m0008_sql
    assert "ON CONFLICT (company_id, financial_year_key) DO UPDATE" in m0008_sql
    assert "USING ERRCODE = '40001'" in m0008_sql
    assert "public.can_edit_company_quotations(company_id)" in m0008_sql
    assert "GRANT EXECUTE ON FUNCTION public.save_quotation_draft(" in m0008_sql
    assert "ROLLBACK;" in verify_sql


def test_0009_quotation_financial_integrity_and_verification() -> None:
    m0009_sql = (MIGRATIONS_DIR / "0009_quotation_financial_integrity.sql").read_text(encoding="utf-8")
    audit_sql = AUDIT_0009_FILE.read_text(encoding="utf-8")
    verify_sql = VERIFICATION_0009_FILE.read_text(encoding="utf-8")

    # Pre-0009 audit must remain strictly read-only
    for keyword in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP "):
        assert keyword not in audit_sql.upper()

    assert "chk_quotation_items_line_math" in m0009_sql
    assert "chk_quotations_totals_math" in m0009_sql
    assert "REVOKE INSERT, UPDATE ON TABLE" in m0009_sql
    assert "public.quotations," in m0009_sql
    assert "wirequote.in_save_quotation_draft" not in m0009_sql
    assert "CREATE OR REPLACE FUNCTION public.set_quotation_active_state(" in m0009_sql
    assert "GRANT EXECUTE ON FUNCTION public.set_quotation_active_state(uuid, uuid, boolean) TO authenticated;" in m0009_sql
    assert "public.is_company_admin(p_company_id)" in m0009_sql
    assert "refresh_customer_snapshot" in m0009_sql
    assert "SECURITY DEFINER" in m0009_sql
    assert "SET search_path = ''" in m0009_sql
    assert "ROLLBACK;" in verify_sql
    assert "Direct UPDATE on quotations must be denied by PostgreSQL privileges" in verify_sql
    assert "Original Snapshot Name" in verify_sql


def test_0010_quotation_document_templates_and_verification() -> None:
    m0010_sql = (MIGRATIONS_DIR / "0010_quotation_document_templates.sql").read_text(encoding="utf-8")
    verify_sql = VERIFICATION_3_5_FILE.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS public.quotation_document_templates" in m0010_sql
    assert "ALTER TABLE public.quotation_document_templates ENABLE ROW LEVEL SECURITY;" in m0010_sql
    assert "REVOKE ALL ON TABLE public.quotation_document_templates FROM PUBLIC, anon, authenticated;" in m0010_sql
    assert "GRANT SELECT ON TABLE public.quotation_document_templates TO authenticated;" in m0010_sql
    assert "GRANT INSERT (" in m0010_sql
    assert "GRANT UPDATE (" in m0010_sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.quotation_document_templates" not in m0010_sql
    assert "is_default" in verify_sql
    assert "NOT LIKE '%..%'" in m0010_sql
    assert "v_existing.status <> 'draft'" in m0010_sql
    assert "ERRCODE = '40001'" in m0010_sql
    assert "show_customer_signature" in m0010_sql
    assert "fk_quotations_company_document_template" in m0010_sql
    assert "seed_default_quotation_document_templates" in m0010_sql
    assert "set_default_quotation_document_template" in m0010_sql
    assert "set_quotation_document_template" in m0010_sql
    assert "IN ('logo', 'letterhead', 'signature')" in m0010_sql
    assert "SECURITY DEFINER" in m0010_sql
    assert "SET search_path = ''" in m0010_sql
    assert "ROLLBACK;" in verify_sql
    assert "Verify M35 Co A" in verify_sql


def test_0011_template_concurrency_guard_and_verification() -> None:
    m0011_sql = (MIGRATIONS_DIR / "0011_quotation_template_concurrency_guard.sql").read_text(encoding="utf-8")
    verify_sql = VERIFICATION_0011_FILE.read_text(encoding="utf-8")

    assert "CREATE OR REPLACE FUNCTION public.set_quotation_document_template(" in m0011_sql
    assert "SECURITY DEFINER" in m0011_sql
    assert "SET search_path = ''" in m0011_sql
    assert "IF p_expected_version IS NULL OR p_expected_version < 1 OR v_existing.version <> p_expected_version THEN" in m0011_sql
    assert "USING ERRCODE = '40001';" in m0011_sql
    assert "ROLLBACK;" in verify_sql
    assert "Verify 0011 Co" in verify_sql


def test_0012_and_0013_lifecycle_payments_snapshots_and_verification() -> None:
    m0012_sql = (MIGRATIONS_DIR / "0012_quotation_lifecycle_advance_payments.sql").read_text(encoding="utf-8")
    m0013_sql = (MIGRATIONS_DIR / "0013_quotation_immutable_snapshots.sql").read_text(encoding="utf-8")
    audit_sql = AUDIT_0012_FILE.read_text(encoding="utf-8")
    verify_sql = VERIFICATION_3_6_FILE.read_text(encoding="utf-8")

    # Pre-0012 audit must remain strictly read-only
    for keyword in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP "):
        assert keyword not in audit_sql.upper()

    # 0012 checks: tables, RLS, append-only triggers, company timezone, payment notes & RPCs
    for tbl in ("quotation_payments", "quotation_payment_notes", "quotation_activity_events"):
        assert f"CREATE TABLE IF NOT EXISTS public.{tbl}" in m0012_sql
        assert f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;" in m0012_sql
        assert f"REVOKE ALL ON TABLE public.{tbl} FROM PUBLIC, anon, authenticated;" in m0012_sql
        assert f"GRANT SELECT ON TABLE public.{tbl} TO authenticated;" in m0012_sql
        assert f"GRANT INSERT" not in m0012_sql.split(f"GRANT SELECT ON TABLE public.{tbl}")[1].splitlines()[0]

    assert "ADD COLUMN IF NOT EXISTS timezone text NOT NULL DEFAULT 'Asia/Kolkata'" in m0012_sql
    assert "chk_quotations_status" in m0012_sql
    assert "chk_quotations_requested_advance_math" in m0012_sql
    assert "chk_quotations_payment_balance_math" in m0012_sql
    assert "uq_quotations_company_root_revision" in m0012_sql
    assert "uq_quotations_one_latest_revision" in m0012_sql
    assert "'balance'" in m0012_sql
    assert "v_existing_notes IS NOT DISTINCT FROM v_clean_notes" in m0012_sql
    assert "COALESCE(updated_at, created_at)" not in m0012_sql
    assert "WHEN status = 'archived' THEN 'draft'" in m0012_sql
    for rpc_name in (
        "transition_quotation_status",
        "create_quotation_revision",
        "record_quotation_payment",
        "reverse_quotation_payment",
        "get_quotation_dashboard_metrics",
    ):
        assert f"CREATE OR REPLACE FUNCTION public.{rpc_name}(" in m0012_sql
        assert f"GRANT EXECUTE ON FUNCTION public.{rpc_name}(" in m0012_sql
    assert "SECURITY DEFINER" in m0012_sql
    assert "SET search_path = ''" in m0012_sql

    # 0013 checks: private HMAC secrets, bounded attempts, immutable snapshots, quotation-documents bucket preserving company-assets 2 MB
    assert "CREATE SCHEMA IF NOT EXISTS private;" in m0013_sql
    assert "CREATE TABLE IF NOT EXISTS private.document_signing_secrets" in m0013_sql
    assert "ALTER TABLE private.document_signing_secrets ENABLE ROW LEVEL SECURITY;" in m0013_sql
    assert "REVOKE ALL ON TABLE private.document_signing_secrets FROM PUBLIC, anon, authenticated, service_role;" in m0013_sql
    assert "private._verify_attestation_hmac" in m0013_sql
    assert "public._canonical_json_text" in m0013_sql
    assert "CREATE TABLE IF NOT EXISTS public.quotation_finalization_attempts" in m0013_sql
    assert "CREATE TABLE IF NOT EXISTS public.quotation_document_snapshots" in m0013_sql
    assert "ALTER TABLE public.quotation_document_snapshots ENABLE ROW LEVEL SECURITY;" in m0013_sql
    assert "REVOKE ALL ON TABLE public.quotation_document_snapshots FROM PUBLIC, anon, authenticated;" in m0013_sql
    assert "GRANT SELECT ON TABLE public.quotation_document_snapshots TO authenticated;" in m0013_sql
    assert "show_advance_balance" in m0013_sql
    assert "quotation-documents" in m0013_sql
    assert "quotation_documents_insert_final" in m0013_sql
    assert "quotation_documents_delete_abandoned_attempt" in m0013_sql
    assert "UPDATE storage.buckets" not in m0013_sql
    assert "Snapshot payload financial totals or identifiers do not match" in m0013_sql
    for rpc_name in (
        "begin_quotation_finalization_attempt",
        "abandon_quotation_finalization_attempt",
        "list_cleanable_finalization_attempts",
        "mark_finalization_attempt_cleaned",
        "finalize_and_issue_quotation",
    ):
        assert f"CREATE OR REPLACE FUNCTION public.{rpc_name}(" in m0013_sql
        assert f"GRANT EXECUTE ON FUNCTION public.{rpc_name}(" in m0013_sql
    assert "SET search_path = ''" in m0013_sql
    assert "26214400" in m0013_sql

    # Verification script preserves rollback transaction and asserts Milestone 3.6 security invariants
    assert "ROLLBACK;" in verify_sql
    assert "Verify M36 Co A" in verify_sql
    assert "quotation_document_snapshots" in verify_sql
    assert "quotation_payment_notes" in verify_sql
    assert "private.document_signing_secrets" in verify_sql
    assert "finalize_and_issue_quotation" in verify_sql
    assert "DELETE FROM storage.objects" not in verify_sql


def test_0014_quotation_lifecycle_constraint_fix_compatibility_and_verification() -> None:
    m0008_sql = (MIGRATIONS_DIR / "0008_quotations.sql").read_text(encoding="utf-8")
    m0012_sql = (MIGRATIONS_DIR / "0012_quotation_lifecycle_advance_payments.sql").read_text(encoding="utf-8")
    m0014_sql = (MIGRATIONS_DIR / "0014_quotation_lifecycle_constraint_fix.sql").read_text(encoding="utf-8")
    audit_0014_sql = AUDIT_0014_FILE.read_text(encoding="utf-8")
    verify_0014_sql = VERIFICATION_0014_FILE.read_text(encoding="utf-8")

    # Root cause check: 0008 created inline status CHECK without naming it; 0012 added chk_quotations_status
    assert "CHECK (status IN ('draft', 'sent', 'approved', 'rejected', 'expired', 'archived'))" in m0008_sql
    assert "ADD CONSTRAINT chk_quotations_status" in m0012_sql

    # Pre-0014 audit must remain strictly read-only
    for keyword in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP "):
        assert keyword not in audit_0014_sql.upper()
    assert "contype = 'c'" in audit_0014_sql

    # 0014 drops only quotations_status_check and preserves chk_quotations_status cleanly
    assert "DROP CONSTRAINT IF EXISTS quotations_status_check;" in m0014_sql
    assert "chk_quotations_status" in m0014_sql
    for expected_status in ("'draft'", "'sent'", "'accepted'", "'rejected'", "'expired'", "'superseded'"):
        assert expected_status in m0014_sql
    assert "DISABLE TRIGGER" not in m0014_sql.upper()
    assert "GRANT INSERT" not in m0014_sql.upper()
    assert "GRANT UPDATE" not in m0014_sql.upper()

    # Verify script checks all 6 lifecycle statuses, invalid rejections, and rolls back cleanly
    assert "ROLLBACK;" in verify_0014_sql
    assert "quotations_status_check" in verify_0014_sql
    assert "chk_quotations_status" in verify_0014_sql
    assert "DELETE FROM storage.objects" not in verify_0014_sql
    for expected_status in ("accepted", "rejected", "superseded", "expired"):
        assert expected_status in verify_0014_sql


def test_0015_ai_infrastructure_rls_attestation_and_verification() -> None:
    m0015_sql = (MIGRATIONS_DIR / "0015_ai_infrastructure.sql").read_text(encoding="utf-8")
    verify_4_1_sql = VERIFICATION_4_1_FILE.read_text(encoding="utf-8")

    for table in ("company_ai_settings", "ai_usage_logs"):
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in m0015_sql
        assert f"REVOKE ALL ON TABLE public.{table} FROM PUBLIC, anon, authenticated;" in m0015_sql
        assert f"GRANT SELECT ON TABLE public.{table} TO authenticated;" in m0015_sql

    # Never store raw prompts or responses in usage logs
    lowered = m0015_sql.lower()
    assert "raw_prompt" not in lowered
    assert "raw_response" not in lowered
    assert "private.ai_usage_signing_secrets" in m0015_sql
    assert "ALTER TABLE private.ai_usage_signing_secrets ENABLE ROW LEVEL SECURITY;" in m0015_sql
    assert "private._verify_ai_usage_attestation_hmac" in m0015_sql
    assert "reserved_tokens" in m0015_sql
    assert "attempt_count" in m0015_sql
    assert "usage_is_partial" in m0015_sql
    assert "uq_ai_usage_logs_company_request UNIQUE (company_id, request_id)" in m0015_sql
    assert "SET search_path = ''" in m0015_sql
    assert "42901" in m0015_sql
    assert "40001" in m0015_sql

    assert "ROLLBACK;" in verify_4_1_sql
    assert "private.ai_usage_signing_secrets" in verify_4_1_sql
    assert "record_ai_usage_begin" in verify_4_1_sql
    assert "record_ai_usage_complete" in verify_4_1_sql
    assert "Verify 4.1 Tenant A" in verify_4_1_sql
    assert "pg_catalog.strpos(" in m0015_sql
    assert "pg_catalog.position" not in m0015_sql


def test_0016_historical_document_intelligence_and_verification() -> None:
    m0016_sql = (MIGRATIONS_DIR / "0016_historical_document_intelligence.sql").read_text(encoding="utf-8")
    verify_4_2_sql = VERIFICATION_4_2_FILE.read_text(encoding="utf-8")

    for table in (
        "historical_documents",
        "historical_quotation_extractions",
        "historical_quotation_items",
        "historical_processing_jobs",
        "historical_document_chunks",
        "historical_chunk_embeddings",
    ):
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in m0016_sql
        assert f"REVOKE ALL ON TABLE public.{table} FROM PUBLIC, anon, authenticated;" in m0016_sql
        assert f"GRANT SELECT ON TABLE public.{table} TO authenticated;" in m0016_sql

    assert "CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;" in m0016_sql
    assert "extensions.vector(1536)" in m0016_sql
    assert "USING hnsw (embedding extensions.vector_cosine_ops)" in m0016_sql
    assert "private.worker_attestation_secrets" in m0016_sql
    assert "ALTER TABLE private.worker_attestation_secrets ENABLE ROW LEVEL SECURITY;" in m0016_sql
    assert "FOR UPDATE OF j SKIP LOCKED" in m0016_sql
    assert "'historical-documents'" in m0016_sql
    assert "ROLLBACK;" in verify_4_2_sql
    assert "claim_historical_processing_job" in verify_4_2_sql
    assert "hybrid_search_historical_chunks" in verify_4_2_sql


def test_0017_worker_ai_usage_completion_fix_and_verification() -> None:
    m0016_sql = (MIGRATIONS_DIR / "0016_historical_document_intelligence.sql").read_text(encoding="utf-8")
    m0017_sql = (MIGRATIONS_DIR / "0017_historical_worker_ai_usage_completion_fix.sql").read_text(
        encoding="utf-8"
    )
    verify_0017_sql = VERIFICATION_0017_FILE.read_text(encoding="utf-8")

    # Preserve exact 18-parameter signature & return type from 0016
    sig_re = re.compile(
        r"CREATE OR REPLACE FUNCTION public\.worker_record_ai_usage_complete\((.*?)\)\s+RETURNS\s+public\.ai_usage_logs",
        re.DOTALL,
    )
    sig_0016 = sig_re.search(m0016_sql)
    sig_0017 = sig_re.search(m0017_sql)
    assert sig_0016 is not None and sig_0017 is not None
    assert re.sub(r"\s+", " ", sig_0016.group(1).strip()) == re.sub(
        r"\s+", " ", sig_0017.group(1).strip()
    )

    fn_body = m0017_sql[sig_0017.end() :]
    assert "lease_expires_at = NULL" not in fn_body
    assert "SET search_path = ''" in m0017_sql
    assert "SECURITY DEFINER" in m0017_sql
    assert "j.status = 'processing'" in m0017_sql
    assert "j.lease_expires_at > pg_catalog.now()" in m0017_sql
    assert "private._verify_worker_attestation_hmac" in m0017_sql
    assert "private._verify_ai_usage_attestation_hmac" in m0017_sql
    assert "FOR UPDATE" in m0017_sql
    assert "P0002" in m0017_sql
    assert "40001" in m0017_sql
    assert "22023" in m0017_sql
    assert "42501" in m0017_sql
    assert "REVOKE ALL ON FUNCTION public.worker_record_ai_usage_complete" in m0017_sql
    assert "GRANT EXECUTE ON FUNCTION public.worker_record_ai_usage_complete" in m0017_sql

    assert "ROLLBACK;" in verify_0017_sql
    assert "worker_record_ai_usage_complete" in verify_0017_sql
    assert "record_ai_usage_complete" in verify_0017_sql
    assert "Verify 0017 Tenant A" in verify_0017_sql


def test_ai_usage_logs_updates_never_assign_null_to_not_null_columns() -> None:
    """Use libpg_query (pglast) to detect UPDATE ... SET <not_null_col> = NULL on ai_usage_logs."""
    import pglast
    from pglast import ast
    from pglast.enums import ConstrType

    m0015_sql = (MIGRATIONS_DIR / "0015_ai_infrastructure.sql").read_text(encoding="utf-8")
    tree_0015 = pglast.parse_sql(m0015_sql)
    not_null_cols: set[str] = set()
    for raw_stmt in tree_0015:
        stmt = raw_stmt.stmt
        if isinstance(stmt, ast.CreateStmt) and stmt.relation and stmt.relation.relname == "ai_usage_logs":
            for elt in stmt.tableElts or ():
                if isinstance(elt, ast.ColumnDef):
                    has_not_null = any(
                        isinstance(c, ast.Constraint) and c.contype == ConstrType.CONSTR_NOTNULL
                        for c in (elt.constraints or ())
                    )
                    if has_not_null and elt.colname:
                        not_null_cols.add(elt.colname.lower())
    assert "lease_expires_at" in not_null_cols

    def _collect_null_updates(sql_text: str) -> dict[str, list[tuple[str, str]]]:
        """Parse PL/pgSQL functions via libpg_query and record any ai_usage_logs NULL SET targets."""
        parsed_funcs = pglast.parse_plpgsql(sql_text)
        # Map function name -> list of (table, col) where UPDATE sets col = NULL
        fn_headers = re.findall(
            r"CREATE OR REPLACE FUNCTION\s+([a-zA-Z0-9_.]+)\s*\(",
            sql_text,
        )
        violations_by_fn: dict[str, list[tuple[str, str]]] = {}

        def _walk_plpgsql(node: Any, out_sqls: list[str]) -> None:
            if isinstance(node, dict):
                if "PLpgSQL_expr" in node and isinstance(node["PLpgSQL_expr"], dict):
                    q = node["PLpgSQL_expr"].get("query")
                    if isinstance(q, str):
                        out_sqls.append(q)
                for v in node.values():
                    _walk_plpgsql(v, out_sqls)
            elif isinstance(node, list):
                for item in node:
                    _walk_plpgsql(item, out_sqls)

        for idx, fn_ast in enumerate(parsed_funcs):
            fn_name = fn_headers[idx] if idx < len(fn_headers) else f"fn_{idx}"
            expr_sqls: list[str] = []
            _walk_plpgsql(fn_ast, expr_sqls)
            fn_violations: list[tuple[str, str]] = []
            for expr in expr_sqls:
                if "update " not in expr.lower() or "ai_usage_logs" not in expr.lower():
                    continue
                for raw in pglast.parse_sql(expr):
                    u = raw.stmt
                    if isinstance(u, ast.UpdateStmt) and u.relation and u.relation.relname == "ai_usage_logs":
                        for target in u.targetList or ():
                            if (
                                isinstance(target, ast.ResTarget)
                                and target.name
                                and isinstance(target.val, ast.A_Const)
                                and bool(getattr(target.val, "isnull", False))
                            ):
                                fn_violations.append(("ai_usage_logs", target.name.lower()))
            violations_by_fn[fn_name] = fn_violations
        return violations_by_fn

    active_violations: dict[str, list[tuple[str, str]]] = {}
    for mig in ("0015_ai_infrastructure.sql", "0016_historical_document_intelligence.sql", "0017_historical_worker_ai_usage_completion_fix.sql"):
        sql_text = (MIGRATIONS_DIR / mig).read_text(encoding="utf-8")
        per_fn = _collect_null_updates(sql_text)
        if mig == "0016_historical_document_intelligence.sql":
            assert ("ai_usage_logs", "lease_expires_at") in per_fn.get(
                "public.worker_record_ai_usage_complete", []
            )
        active_violations.update(per_fn)

    for fn_name, pairs in active_violations.items():
        for _tbl, col in pairs:
            assert col not in not_null_cols, (
                f"{fn_name} assigns NULL to NOT NULL column ai_usage_logs.{col}"
            )


def test_0018_hybrid_search_runtime_fix_and_sql_audit() -> None:
    """Validate 0018 signature preservation, libpg_query ORDER BY column resolution, and verification SQL."""
    import pglast
    from pglast import ast
    from pglast.enums import SortByNulls

    m0016_sql = (MIGRATIONS_DIR / "0016_historical_document_intelligence.sql").read_text(encoding="utf-8")
    m0018_sql = (MIGRATIONS_DIR / "0018_historical_hybrid_search_runtime_fix.sql").read_text(encoding="utf-8")
    verify_0018_sql = VERIFICATION_0018_FILE.read_text(encoding="utf-8")

    # Preserve exact 11-parameter signature and jsonb return type from 0016
    sig_re = re.compile(
        r"CREATE OR REPLACE FUNCTION public\.hybrid_search_historical_chunks\((.*?)\)\s+RETURNS\s+jsonb",
        re.DOTALL,
    )
    sig_0016 = sig_re.search(m0016_sql)
    sig_0018 = sig_re.search(m0018_sql)
    assert sig_0016 is not None and sig_0018 is not None
    assert re.sub(r"\s+", " ", sig_0016.group(1).strip()) == re.sub(
        r"\s+", " ", sig_0018.group(1).strip()
    )

    def _collect_sort_columns(sql_text: str) -> tuple[list[tuple[str, SortByNulls | None]], list[str]]:
        fn_headers = re.findall(r"CREATE OR REPLACE FUNCTION\s+([a-zA-Z0-9_.]+)\s*\(", sql_text)
        parsed_funcs = pglast.parse_plpgsql(sql_text)
        hs_idx = fn_headers.index("public.hybrid_search_historical_chunks")
        hs_ast = parsed_funcs[hs_idx]

        exprs: list[str] = []

        def _walk_plpgsql(node: Any) -> None:
            if isinstance(node, dict):
                if "PLpgSQL_expr" in node and isinstance(node["PLpgSQL_expr"], dict):
                    q = node["PLpgSQL_expr"].get("query")
                    if isinstance(q, str):
                        exprs.append(q)
                for v in node.values():
                    _walk_plpgsql(v)
            elif isinstance(node, list):
                for item in node:
                    _walk_plpgsql(item)

        _walk_plpgsql(hs_ast)
        sort_cols: list[tuple[str, Any]] = []
        cte_and_output_cols: set[str] = set()

        def _walk_ast(node: Any) -> None:
            if isinstance(node, ast.ResTarget) and node.name:
                cte_and_output_cols.add(node.name.lower())
            if isinstance(node, ast.SortBy):
                if isinstance(node.node, ast.ColumnRef) and node.node.fields:
                    last = node.node.fields[-1]
                    if hasattr(last, "sval") and last.sval:
                        sort_cols.append((last.sval.lower(), node.sortby_nulls))
            if isinstance(node, ast.Node):
                for attr in node:
                    val = getattr(node, attr, None)
                    if isinstance(val, (ast.Node, tuple, list)):
                        _walk_ast(val)
            elif isinstance(node, (tuple, list)):
                for item in node:
                    _walk_ast(item)

        for expr in exprs:
            if "eligible" not in expr.lower():
                continue
            for raw in pglast.parse_sql(expr):
                _walk_ast(raw.stmt)

        return sort_cols, sorted(cte_and_output_cols)

    sort_0016, _cols_0016 = _collect_sort_columns(m0016_sql)
    sort_0018, cols_0018 = _collect_sort_columns(m0018_sql)

    # Confirm AST check catches the broken `vector_similarity` ORDER BY references in 0016
    assert any(col == "vector_similarity" for col, _nulls in sort_0016)
    # Confirm 0018 fixes all ORDER BY identifiers to valid `vec_similarity` / CTE columns
    assert all(col != "vector_similarity" for col, _nulls in sort_0018)
    valid_sort_names = set(cols_0018) | {"chunk_id", "fts_score", "exact_score", "vec_similarity", "rrf_score"}
    for col, nulls in sort_0018:
        assert col in valid_sort_names, f"Unresolved SortBy column '{col}' in 0018 hybrid search"
        if col == "vec_similarity":
            assert nulls == SortByNulls.SORTBY_NULLS_LAST

    assert "'vector_similarity', s.vec_similarity" in m0018_sql
    assert "SECURITY DEFINER" in m0018_sql
    assert "SET search_path = ''" in m0018_sql
    assert "REVOKE ALL ON FUNCTION public.hybrid_search_historical_chunks" in m0018_sql
    assert "GRANT EXECUTE ON FUNCTION public.hybrid_search_historical_chunks" in m0018_sql

    assert "ROLLBACK;" in verify_0018_sql
    assert "hybrid_search_historical_chunks" in verify_0018_sql
    assert "Verify 0018 Tenant A" in verify_0018_sql


def test_0019_worker_security_hardening_and_verification() -> None:
    """Validate 0019 signature preservation, lease/AI/date hardening guards, and verification SQL."""
    m0016_sql = (MIGRATIONS_DIR / "0016_historical_document_intelligence.sql").read_text(encoding="utf-8")
    m0019_sql = (MIGRATIONS_DIR / "0019_historical_worker_security_hardening.sql").read_text(encoding="utf-8")
    verify_0019_sql = VERIFICATION_0019_FILE.read_text(encoding="utf-8")

    for fn_name, ret_type in (
        ("heartbeat_historical_processing_job", "jsonb"),
        ("worker_record_ai_usage_begin", "public\\.ai_usage_logs"),
        ("save_historical_extraction_review", "jsonb"),
    ):
        sig_re = re.compile(
            rf"CREATE OR REPLACE FUNCTION public\.{fn_name}\((.*?)\)\s+RETURNS\s+{ret_type}",
            re.DOTALL,
        )
        sig_16 = sig_re.search(m0016_sql)
        sig_19 = sig_re.search(m0019_sql)
        assert sig_16 is not None and sig_19 is not None, f"Missing signature for {fn_name}"
        assert re.sub(r"\s+", " ", sig_16.group(1).strip()) == re.sub(
            r"\s+", " ", sig_19.group(1).strip()
        ), f"Signature drift detected for {fn_name}"
        assert f"REVOKE ALL ON FUNCTION public.{fn_name}" in m0019_sql
        assert f"GRANT EXECUTE ON FUNCTION public.{fn_name}" in m0019_sql

    assert "v_job.worker_id IS DISTINCT FROM v_worker_id" in m0019_sql
    assert "v_job.lease_expires_at IS NULL OR v_job.lease_expires_at <= v_now" in m0019_sql
    assert "v_job.status <> 'processing'" in m0019_sql
    assert "p_lease_seconds < 60 OR p_lease_seconds > 600" in m0019_sql
    assert "p_reserved_tokens < 0" in m0019_sql
    assert "Unsupported AI operation type." in m0019_sql
    assert "Duplicate AI request identifier." in m0019_sql
    assert "Invalid quotation_date_normalized format" in m0019_sql
    assert "SECURITY DEFINER" in m0019_sql
    assert "SET search_path = ''" in m0019_sql

    assert "ROLLBACK;" in verify_0019_sql
    assert "heartbeat_historical_processing_job" in verify_0019_sql
    assert "worker_record_ai_usage_begin" in verify_0019_sql
    assert "save_historical_extraction_review" in verify_0019_sql


def test_0020_historical_chunk_item_fk_fix_and_verification() -> None:
    """Ensure composite FK fk_hist_chunk_item_company only nulls nullable item_id, never NOT NULL company_id."""
    m0020_sql = (MIGRATIONS_DIR / "0020_historical_chunk_item_fk_set_null_fix.sql").read_text(encoding="utf-8")
    verify_0020_sql = VERIFICATION_0020_FILE.read_text(encoding="utf-8")

    assert "DROP CONSTRAINT IF EXISTS fk_hist_chunk_item_company" in m0020_sql
    assert "FOREIGN KEY (company_id, item_id)" in m0020_sql
    assert "ON DELETE SET NULL (item_id)" in m0020_sql
    assert "ROLLBACK;" in verify_0020_sql
    assert "save_historical_extraction_review" in verify_0020_sql
    assert "persist_historical_chunks_and_embeddings" in verify_0020_sql


def test_0021_review_chunk_invalidation_and_verification() -> None:
    """Ensure review edits invalidate outdated chunks/embeddings and support edited indexing_only worker claims."""
    m0021_sql = (MIGRATIONS_DIR / "0021_historical_review_chunk_invalidation.sql").read_text(encoding="utf-8")
    verify_0021_sql = VERIFICATION_0021_FILE.read_text(encoding="utf-8")

    assert "DELETE FROM public.historical_document_chunks c" in m0021_sql
    assert "indexing_status = 'pending'" in m0021_sql
    assert "v_job.stage = 'indexing_only'" in m0021_sql
    assert "Cannot save extraction edits while a processing or re-indexing job is active or queued." in m0021_sql
    assert "SECURITY DEFINER" in m0021_sql
    assert "SET search_path = ''" in m0021_sql
    assert "ROLLBACK;" in verify_0021_sql
    assert "hybrid_search_historical_chunks" in verify_0021_sql


def test_0022_catalogue_matching_rls_invalidation_and_verification() -> None:
    """Ensure 0022 protects catalogue embeddings with RLS, triggers invalidation on updates, and excludes cost tables."""
    m0022_sql = (MIGRATIONS_DIR / "0022_catalogue_matching.sql").read_text(encoding="utf-8")
    audit_0022_sql = AUDIT_0022_FILE.read_text(encoding="utf-8")
    verify_0022_sql = VERIFICATION_0022_FILE.read_text(encoding="utf-8")

    assert "ALTER TABLE public.catalogue_item_embeddings ENABLE ROW LEVEL SECURITY;" in m0022_sql
    assert "REVOKE ALL ON TABLE public.catalogue_item_embeddings FROM PUBLIC, anon, authenticated;" in m0022_sql
    assert "GRANT SELECT ON TABLE public.catalogue_item_embeddings TO authenticated;" in m0022_sql
    assert "USING (public.is_company_member(company_id))" in m0022_sql
    m0022_no_comments = re.sub(r"--.*", "", m0022_sql)
    assert "material_costs" not in m0022_no_comments
    assert "service_costs" not in m0022_no_comments
    assert "trg_materials_invalidate_catalogue_embeddings" in m0022_sql
    assert "trg_services_invalidate_catalogue_embeddings" in m0022_sql
    assert "trg_material_units_invalidate_embeddings" in m0022_sql
    assert "upsert_catalogue_item_embeddings" in m0022_sql
    assert "search_catalogue_item_embeddings" in m0022_sql
    assert "ROLLBACK;" in verify_0022_sql
    assert "to_regclass('public.catalogue_item_embeddings')" in audit_0022_sql


def test_0023_quotation_draft_idempotency_invariants() -> None:
    m0023 = (MIGRATIONS_DIR / "0023_quotation_draft_idempotency.sql").read_text(encoding="utf-8")
    audit_0023 = AUDIT_0023_FILE.read_text(encoding="utf-8")
    verify_0023 = VERIFICATION_0023_FILE.read_text(encoding="utf-8")
    assert "PRIMARY KEY (company_id, client_request_id)" in m0023
    assert "ENABLE ROW LEVEL SECURITY;" in m0023
    assert "GRANT SELECT ON TABLE public.quotation_draft_idempotency_keys TO authenticated;" in m0023
    assert "save_quotation_draft_idempotent" in m0023
    assert "pg_catalog.pg_advisory_xact_lock" in m0023
    assert "SET search_path = ''" in m0023
    assert "IDEMPOTENCY_CONFLICT" in m0023
    assert "ROLLBACK;" in verify_0023
    assert "to_regclass('public.quotation_draft_idempotency_keys')" in audit_0023


def test_0024_rate_suggestions_invariants() -> None:
    m0024 = (MIGRATIONS_DIR / "0024_rate_suggestions_feedback.sql").read_text(encoding="utf-8")
    assert "company_rate_settings" in m0024
    assert "rate_suggestion_feedback" in m0024
    assert "upsert_company_rate_settings" in m0024
    assert "record_rate_suggestion_feedback" in m0024
    assert "SET search_path = ''" in m0024
    assert "ROLLBACK;" in VERIFICATION_0024_FILE.read_text(encoding="utf-8")
    assert "to_regclass('public.rate_suggestion_feedback')" in AUDIT_0024_FILE.read_text(encoding="utf-8")


def test_0025_conversational_assistant_invariants() -> None:
    m0025 = (MIGRATIONS_DIR / "0025_conversational_assistant.sql").read_text(encoding="utf-8")
    assert "assistant_conversations" in m0025
    assert "assistant_messages" in m0025
    assert "assistant_action_proposals" in m0025
    assert "assistant_action_executions" in m0025
    assert "create_assistant_conversation" in m0025
    assert "append_assistant_turn" in m0025
    assert "execute_assistant_proposal_atomic" in m0025
    assert "request_sha256" in m0025
    assert "private._build_quotation_draft_snapshot" in m0025
    assert "delete_assistant_conversation" in m0025
    assert "SET search_path = ''" in m0025
    assert "ROLLBACK;" in VERIFICATION_0025_FILE.read_text(encoding="utf-8")
    assert "assistant_conversations" in AUDIT_0025_FILE.read_text(encoding="utf-8")


def test_sql_migrations_and_verification_parse_with_libpg_query() -> None:
    """Validate SQL and PL/pgSQL syntax across all scripts using PostgreSQL's libpg_query parser."""
    import pglast

    forbidden_qualified = (
        "pg_catalog.position",
        "pg_catalog.extract",
        "pg_catalog.coalesce",
        "pg_catalog.greatest",
        "pg_catalog.least",
        "pg_catalog.nullif",
    )

    for sql_file in sorted(
        list(MIGRATIONS_DIR.glob("*.sql"))
        + list((REPO_ROOT / "supabase" / "verification").glob("*.sql"))
    ):
        sql = sql_file.read_text(encoding="utf-8")
        lower_sql = sql.lower()
        for bad_ident in forbidden_qualified:
            assert bad_ident not in lower_sql, (
                f"Invalid schema-qualified SQL special syntax '{bad_ident}' in {sql_file.name}"
            )
        pglast.parse_sql(sql)
        pglast.parse_plpgsql(sql)
