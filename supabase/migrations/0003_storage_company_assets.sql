-- Milestone 2.2 — Migration 0003: Private Company Logo Storage & Tenant Storage Policies
-- Apply order: 3 of 3
-- Storage path convention: <company_id>/logo/<filename>

BEGIN;

-- 1. Create private bucket for company branding assets (2 MB limit, raster images only)
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'company-assets',
    'company-assets',
    false,
    2097152,
    ARRAY['image/png', 'image/jpeg', 'image/webp']
)
ON CONFLICT (id) DO UPDATE
SET public = EXCLUDED.public,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

-- 2. Tenant-scoped RLS policies on storage.objects
-- Folder layout enforced: <company_uuid>/logo/<filename>
DROP POLICY IF EXISTS company_assets_select_member ON storage.objects;
CREATE POLICY company_assets_select_member
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'logo'
        AND public.is_company_member(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_insert_admin ON storage.objects;
CREATE POLICY company_assets_insert_admin
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'logo'
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_update_admin ON storage.objects;
CREATE POLICY company_assets_update_admin
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'logo'
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    )
    WITH CHECK (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'logo'
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_delete_admin ON storage.objects;
CREATE POLICY company_assets_delete_admin
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'logo'
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

COMMIT;
