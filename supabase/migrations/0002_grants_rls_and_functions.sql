-- Milestone 2.2 — Migration 0002: Explicit Grants, RLS Policies, Security Guards & Atomic Onboarding
-- Apply order: 2 of 3

BEGIN;

-- 1. Explicit schema and table grants (deny anon / public, grant minimal privileges to authenticated)
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO postgres, authenticated, service_role;

REVOKE ALL ON TABLE public.profiles FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.companies FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.company_members FROM PUBLIC, anon, authenticated;

GRANT SELECT, UPDATE ON TABLE public.profiles TO authenticated;
-- Direct INSERT/DELETE on companies is intentionally omitted; company creation uses create_company_with_owner()
GRANT SELECT, UPDATE ON TABLE public.companies TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.company_members TO authenticated;

-- Service role keeps administrative access if ever required server-side
GRANT ALL ON TABLE public.profiles, public.companies, public.company_members TO service_role;

-- 2. Lock down trigger utility functions from direct client invocation
REVOKE ALL ON FUNCTION public.set_updated_at() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.handle_new_user() FROM PUBLIC, anon, authenticated;

-- 3. Non-recursive SECURITY DEFINER membership helpers (fixed search_path)
CREATE OR REPLACE FUNCTION public.is_company_member(target_company_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.company_members cm
        WHERE cm.company_id = target_company_id
          AND cm.user_id = (SELECT auth.uid())
          AND cm.is_active = true
    );
$$;

CREATE OR REPLACE FUNCTION public.is_company_admin(target_company_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.company_members cm
        WHERE cm.company_id = target_company_id
          AND cm.user_id = (SELECT auth.uid())
          AND cm.is_active = true
          AND cm.role IN ('owner', 'admin')
    );
$$;

CREATE OR REPLACE FUNCTION public.is_company_owner(target_company_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.company_members cm
        WHERE cm.company_id = target_company_id
          AND cm.user_id = (SELECT auth.uid())
          AND cm.is_active = true
          AND cm.role = 'owner'
    );
$$;

REVOKE ALL ON FUNCTION public.is_company_member(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.is_company_admin(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.is_company_owner(uuid) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.is_company_member(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_company_admin(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_company_owner(uuid) TO authenticated;

-- 4. Guard triggers to prevent privilege escalation, immutable field tampering, and orphaned companies
CREATE OR REPLACE FUNCTION public.guard_company_immutable_fields()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'Company ID is immutable.' USING ERRCODE = '42501';
    END IF;
    IF NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'Company creator cannot be changed.' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_company_immutable_fields() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_company_immutable_fields ON public.companies;
CREATE TRIGGER trg_guard_company_immutable_fields
    BEFORE UPDATE ON public.companies
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_company_immutable_fields();

CREATE OR REPLACE FUNCTION public.guard_company_member_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_onboarding_bypass boolean := current_setting('wirequote.onboarding_bypass', true) = 'on';
    v_remaining_owners integer;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF v_onboarding_bypass THEN
            RETURN NEW;
        END IF;

        IF NEW.role = 'owner' AND NOT public.is_company_owner(NEW.company_id) THEN
            RAISE EXCEPTION 'Only an active company owner may assign the owner role.'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.company_id IS DISTINCT FROM OLD.company_id
           OR NEW.user_id IS DISTINCT FROM OLD.user_id THEN
            RAISE EXCEPTION 'Membership identity columns (id, company_id, user_id) are immutable.'
                USING ERRCODE = '42501';
        END IF;

        IF (NEW.role = 'owner' OR OLD.role = 'owner')
           AND (NEW.role IS DISTINCT FROM OLD.role OR NEW.is_active IS DISTINCT FROM OLD.is_active)
           AND NOT public.is_company_owner(OLD.company_id) THEN
            RAISE EXCEPTION 'Only an active company owner may modify owner memberships.'
                USING ERRCODE = '42501';
        END IF;

        IF OLD.role = 'owner' AND OLD.is_active = true
           AND (NEW.role <> 'owner' OR NEW.is_active = false) THEN
            SELECT count(*) INTO v_remaining_owners
            FROM public.company_members cm
            WHERE cm.company_id = OLD.company_id
              AND cm.id <> OLD.id
              AND cm.role = 'owner'
              AND cm.is_active = true;

            IF v_remaining_owners = 0 THEN
                RAISE EXCEPTION 'Cannot demote or deactivate the last active owner of a company.'
                    USING ERRCODE = '23514';
            END IF;
        END IF;

        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.role = 'owner' AND NOT public.is_company_owner(OLD.company_id) THEN
            RAISE EXCEPTION 'Only an active company owner may remove an owner membership.'
                USING ERRCODE = '42501';
        END IF;

        IF OLD.role = 'owner' AND OLD.is_active = true THEN
            SELECT count(*) INTO v_remaining_owners
            FROM public.company_members cm
            WHERE cm.company_id = OLD.company_id
              AND cm.id <> OLD.id
              AND cm.role = 'owner'
              AND cm.is_active = true;

            IF v_remaining_owners = 0 THEN
                RAISE EXCEPTION 'Cannot remove the last active owner of a company.'
                    USING ERRCODE = '23514';
            END IF;
        END IF;

        RETURN OLD;
    END IF;

    RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_company_member_changes() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_company_member_changes ON public.company_members;
CREATE TRIGGER trg_guard_company_member_changes
    BEFORE INSERT OR UPDATE OR DELETE ON public.company_members
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_company_member_changes();

-- 5. Enable Row Level Security and define strict tenant policies
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.companies ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.company_members ENABLE ROW LEVEL SECURITY;

-- Profiles: users may read and update only their own profile
DROP POLICY IF EXISTS profiles_select_own ON public.profiles;
CREATE POLICY profiles_select_own
    ON public.profiles
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS profiles_update_own ON public.profiles;
CREATE POLICY profiles_update_own
    ON public.profiles
    FOR UPDATE
    TO authenticated
    USING ((SELECT auth.uid()) = id)
    WITH CHECK ((SELECT auth.uid()) = id);

-- Companies: members can view, owners/admins can update; no direct client INSERT/DELETE
DROP POLICY IF EXISTS companies_select_member ON public.companies;
CREATE POLICY companies_select_member
    ON public.companies
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(id));

DROP POLICY IF EXISTS companies_update_admin ON public.companies;
CREATE POLICY companies_update_admin
    ON public.companies
    FOR UPDATE
    TO authenticated
    USING (public.is_company_admin(id))
    WITH CHECK (public.is_company_admin(id));

-- Company Members: members can read their company's memberships; admins/owners manage memberships
DROP POLICY IF EXISTS company_members_select_member ON public.company_members;
CREATE POLICY company_members_select_member
    ON public.company_members
    FOR SELECT
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        OR public.is_company_member(company_id)
    );

DROP POLICY IF EXISTS company_members_insert_admin ON public.company_members;
CREATE POLICY company_members_insert_admin
    ON public.company_members
    FOR INSERT
    TO authenticated
    WITH CHECK (public.is_company_admin(company_id));

DROP POLICY IF EXISTS company_members_update_admin ON public.company_members;
CREATE POLICY company_members_update_admin
    ON public.company_members
    FOR UPDATE
    TO authenticated
    USING (public.is_company_admin(company_id))
    WITH CHECK (public.is_company_admin(company_id));

DROP POLICY IF EXISTS company_members_delete_admin ON public.company_members;
CREATE POLICY company_members_delete_admin
    ON public.company_members
    FOR DELETE
    TO authenticated
    USING (public.is_company_admin(company_id));

-- 6. Atomic company onboarding RPC (creates company + initial owner membership)
CREATE OR REPLACE FUNCTION public.create_company_with_owner(
    p_name text,
    p_email text DEFAULT NULL,
    p_phone text DEFAULT NULL,
    p_address text DEFAULT NULL,
    p_website text DEFAULT NULL,
    p_tax_id text DEFAULT NULL,
    p_currency_code text DEFAULT 'USD',
    p_default_tax_rate numeric DEFAULT 0.00,
    p_quote_prefix text DEFAULT 'WQ-',
    p_terms_and_conditions text DEFAULT NULL
)
RETURNS public.companies
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := (SELECT auth.uid());
    v_user_email text;
    v_clean_name text;
    v_company public.companies;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required to create a company.'
            USING ERRCODE = '42501';
    END IF;

    v_clean_name := btrim(COALESCE(p_name, ''));
    IF char_length(v_clean_name) < 2 OR char_length(v_clean_name) > 160 THEN
        RAISE EXCEPTION 'Company name must be between 2 and 160 characters.'
            USING ERRCODE = '22023';
    END IF;

    -- Ensure profile row exists if the user signed up before trigger installation
    SELECT COALESCE(u.email, '') INTO v_user_email
    FROM auth.users u
    WHERE u.id = v_user_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Authenticated user record not found.'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.profiles (id, email)
    VALUES (v_user_id, v_user_email)
    ON CONFLICT (id) DO NOTHING;

    -- Allow initial owner membership creation only inside this atomic onboarding transaction
    PERFORM set_config('wirequote.onboarding_bypass', 'on', true);

    INSERT INTO public.companies (
        name,
        email,
        phone,
        address,
        website,
        tax_id,
        currency_code,
        default_tax_rate,
        quote_prefix,
        terms_and_conditions,
        created_by
    )
    VALUES (
        v_clean_name,
        NULLIF(btrim(COALESCE(p_email, '')), ''),
        NULLIF(btrim(COALESCE(p_phone, '')), ''),
        NULLIF(btrim(COALESCE(p_address, '')), ''),
        NULLIF(btrim(COALESCE(p_website, '')), ''),
        NULLIF(btrim(COALESCE(p_tax_id, '')), ''),
        upper(COALESCE(NULLIF(btrim(p_currency_code), ''), 'USD')),
        COALESCE(p_default_tax_rate, 0.00),
        COALESCE(NULLIF(btrim(p_quote_prefix), ''), 'WQ-'),
        NULLIF(btrim(COALESCE(p_terms_and_conditions, '')), ''),
        v_user_id
    )
    RETURNING * INTO v_company;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES (v_company.id, v_user_id, 'owner', true);

    PERFORM set_config('wirequote.onboarding_bypass', 'off', true);

    RETURN v_company;
END;
$$;

REVOKE ALL ON FUNCTION public.create_company_with_owner(
    text, text, text, text, text, text, text, numeric, text, text
) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.create_company_with_owner(
    text, text, text, text, text, text, text, numeric, text, text
) TO authenticated;

COMMIT;
