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
