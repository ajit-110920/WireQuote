param(
    [string[]]$VerificationScripts = @(
        "verify_milestone_4_2.sql",
        "verify_0017_historical_worker_ai_usage_completion_fix.sql",
        "verify_0018_historical_hybrid_search_runtime_fix.sql",
        "verify_0019_historical_worker_security_hardening.sql",
        "verify_0021_historical_review_chunk_invalidation.sql",
        "verify_0022_catalogue_matching.sql",
        "verify_0023_quotation_draft_idempotency.sql",
        "verify_0024_rate_suggestions.sql",
        "verify_0025_conversational_assistant.sql"
    ),
    [string]$PostgresImage = "pgvector/pgvector:pg16",
    [int]$TimeoutSeconds = 180
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Container = "wirequote-pg16-verify-$PID"

$ShimSql = @'
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS storage;
CREATE SCHEMA IF NOT EXISTS extensions;

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

CREATE TABLE IF NOT EXISTS auth.users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text,
    raw_user_meta_data jsonb DEFAULT '{}'::jsonb,
    created_at timestamptz DEFAULT now()
);

CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT NULLIF(pg_catalog.current_setting('request.jwt.claim.sub', true), '')::uuid;
$$;

CREATE OR REPLACE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS $$
    SELECT COALESCE(NULLIF(pg_catalog.current_setting('request.jwt.claim.role', true), ''), 'authenticated');
$$;

CREATE TABLE IF NOT EXISTS storage.buckets (
    id text PRIMARY KEY,
    name text NOT NULL,
    public boolean NOT NULL DEFAULT false,
    file_size_limit bigint,
    allowed_mime_types text[]
);

CREATE TABLE IF NOT EXISTS storage.objects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    bucket_id text NOT NULL,
    name text NOT NULL,
    owner uuid,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now(),
    metadata jsonb DEFAULT '{}'::jsonb
);
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION storage.foldername(name text)
RETURNS text[]
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT pg_catalog.string_to_array(name, '/');
$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        CREATE ROLE anon NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        CREATE ROLE authenticated NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        CREATE ROLE service_role NOLOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA auth, storage, extensions TO PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON storage.buckets, storage.objects TO authenticated, service_role;
'@

function Invoke-Psql([string]$SqlText) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "docker"
    $psi.Arguments = "exec -i $Container psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $proc.StandardInput.Write($SqlText)
    $proc.StandardInput.Close()
    if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
        try { $proc.Kill() } catch {}
        throw "psql execution timed out after $TimeoutSeconds seconds."
    }
    $out = $proc.StandardOutput.ReadToEnd()
    $err = $proc.StandardError.ReadToEnd()
    if ($out) { Write-Host $out.TrimEnd() }
    if ($err) { Write-Host $err.TrimEnd() }
    if ($proc.ExitCode -ne 0) {
        throw "psql failed with exit code $($proc.ExitCode)"
    }
}

Write-Host "Starting ephemeral PostgreSQL 16 + pgvector container ($Container)..."
& docker run -d --rm --name $Container -e POSTGRES_PASSWORD=postgres $PostgresImage | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Failed to start Docker container $PostgresImage" }

try {
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        & docker exec $Container pg_isready -h 127.0.0.1 -U postgres *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "PostgreSQL container failed to become ready within 30s" }

    Invoke-Psql $ShimSql

    $migrations = Get-ChildItem (Join-Path $RepoRoot "supabase\migrations\*.sql") | Sort-Object Name
    foreach ($m in $migrations) {
        Write-Host "Applying $($m.Name)..."
        $sql = Get-Content $m.FullName -Raw
        Invoke-Psql $sql
    }

    foreach ($vName in $VerificationScripts) {
        $vPath = Join-Path (Join-Path $RepoRoot "supabase\verification") $vName
        if (-not (Test-Path $vPath)) {
            throw "Verification script not found: $vPath"
        }
        Write-Host "Running $vName..."
        $vSql = Get-Content $vPath -Raw
        Invoke-Psql $vSql
    }

    Write-Host "ALL $($migrations.Count) MIGRATIONS AND $($VerificationScripts.Count) VERIFICATION SCRIPTS PASSED AGAINST REAL PG16+PGVECTOR!"
}
finally {
    & docker rm -f $Container *> $null
}
