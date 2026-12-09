-- Milestone 2.2 — Migration 0001: Initial Multi-Tenant Schema & Auto Profile Creation
-- Apply order: 1 of 3
-- Safe to run on a fresh WireQuote database via Supabase Dashboard SQL Editor.

BEGIN;

-- Ensure pgcrypto is available for gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;

-- Shared updated_at trigger function (locked search_path)
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at := timezone('utc', now());
    RETURN NEW;
END;
$$;

-- 1. User profiles (1:1 with auth.users)
CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email text NOT NULL DEFAULT '',
    full_name text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 2. Electrical contracting companies (tenant root)
CREATE TABLE IF NOT EXISTS public.companies (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    slug text,
    email text,
    phone text,
    address text,
    website text,
    tax_id text,
    currency_code text NOT NULL DEFAULT 'USD',
    default_tax_rate numeric(5,2) NOT NULL DEFAULT 0.00,
    quote_prefix text NOT NULL DEFAULT 'WQ-',
    terms_and_conditions text,
    logo_path text,
    created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT chk_companies_name_length CHECK (char_length(btrim(name)) BETWEEN 2 AND 160),
    CONSTRAINT chk_companies_slug_format CHECK (
        slug IS NULL OR slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'
    ),
    CONSTRAINT chk_companies_currency_code CHECK (currency_code ~ '^[A-Z]{3}$'),
    CONSTRAINT chk_companies_default_tax_rate CHECK (
        default_tax_rate >= 0 AND default_tax_rate <= 100
    ),
    CONSTRAINT chk_companies_quote_prefix CHECK (
        char_length(btrim(quote_prefix)) BETWEEN 1 AND 16
    ),
    CONSTRAINT uq_companies_slug UNIQUE (slug)
);

CREATE INDEX IF NOT EXISTS idx_companies_created_by
    ON public.companies (created_by);

DROP TRIGGER IF EXISTS trg_companies_updated_at ON public.companies;
CREATE TRIGGER trg_companies_updated_at
    BEFORE UPDATE ON public.companies
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 3. Company memberships (multi-tenant user-to-company RBAC)
CREATE TABLE IF NOT EXISTS public.company_members (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT chk_company_members_role CHECK (
        role IN ('owner', 'admin', 'estimator', 'viewer')
    ),
    CONSTRAINT uq_company_members_company_user UNIQUE (company_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_company_members_user_id
    ON public.company_members (user_id);

CREATE INDEX IF NOT EXISTS idx_company_members_company_id
    ON public.company_members (company_id);

CREATE INDEX IF NOT EXISTS idx_company_members_user_active
    ON public.company_members (user_id, company_id)
    WHERE is_active = true;

DROP TRIGGER IF EXISTS trg_company_members_updated_at ON public.company_members;
CREATE TRIGGER trg_company_members_updated_at
    BEFORE UPDATE ON public.company_members
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 4. Automatic profile provisioning when a new auth user signs up
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, full_name)
    VALUES (
        NEW.id,
        COALESCE(NEW.email, ''),
        NULLIF(btrim(COALESCE(NEW.raw_user_meta_data ->> 'full_name', '')), '')
    )
    ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        full_name = COALESCE(EXCLUDED.full_name, public.profiles.full_name);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_user();

COMMIT;
