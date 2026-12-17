"""Static integrity checks for Milestone 2.2 SQL migration and verification files."""

from pathlib import Path
import re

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
