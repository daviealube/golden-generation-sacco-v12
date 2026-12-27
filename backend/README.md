# Golden Generation SACCO — Python API foundation

This is an additive backend foundation. It does not replace the current HTML pages, Supabase project, staff accounts, credentials, records, or existing Edge Functions.

## Current endpoints

- `GET /api/v1/health/` — public service health check.
- `GET /api/v1/session/` — requires an existing Supabase access token in the Bearer header. The token is verified by Supabase Auth's `/auth/v1/user` endpoint. Tokens are never returned.

## Local setup

1. Use Python 3.12 or newer.
2. Create and activate a virtual environment.
3. Install `requirements.txt`.
4. Copy `.env.example` to `.env` and set a new Django secret plus the existing Supabase project URL and public anon/publishable key. Never use a service-role key in this service's browser-facing configuration.
5. Run `python manage.py check` and `python manage.py test` from this directory.
6. Run `python manage.py runserver` for local development.

## Security boundaries

- Authentication is delegated to the existing Supabase Auth service.
- Browser-supplied role names are not authorization evidence.
- This foundation intentionally does not read or modify SACCO business tables.
- No role-to-staff mapping or financial operation is enabled yet. Those require inspection of the actual staff schema, current role mapping and existing policies before implementation.
- Keep HTTPS enabled in production. Set exact allowed frontend origins and hostnames in environment variables.
- Do not place secrets in Git, frontend JavaScript, or logs.

## Next integration milestone

Inspect the existing staff-login Edge Function response and staff table schema, then implement a server-side staff identity and role resolver that matches existing staff records without changing staff numbers, passwords or account IDs. Add role/department authorization tests before connecting any workspace action.
