# Golden Generation SACCO — Python API

This is an additive Django REST Framework backend. It preserves the existing HTML workspaces, Supabase project, staff accounts, credentials, records and Edge Functions. The current frontend remains the sign-in and workspace experience.

## Current endpoints

- `GET /api/v1/health/` — public service health check.
- `GET /api/v1/session/` — verifies the existing Supabase Bearer token and resolves the caller's staff identity under the existing staff-table RLS policy.
- `GET /api/v1/hr/workspace/` — reads the existing HR administration datasets in parallel for active `admin` and `hr_admin` staff. It returns the existing employee, leave, attendance, performance, recruitment/onboarding-related, payroll, scheduling, benefits, safety, talent, compliance, service-request, asset, travel and audit data sets under their existing names.\n- `GET /api/v1/hr/dashboard/` — HR administration summary. Restricted to active `admin` and `hr_admin` staff roles. Reads staff totals, HR employee profiles, pending leave, daily attendance, open HR service requests, recent leave/service requests and recent payroll periods.
- `GET /api/v1/hr/me/` — returns only the signed-in staff member's own HR profile, leave requests, attendance and published performance reviews.

## Credit data and access model

Python is the authoritative application backend for staff Credit workflows. The browser renders the workspace and collects input; Python validates requests, applies Decimal-based calculations, builds portfolio and member summaries, calculates guarantor coverage and instalment arrears, and coordinates reads and actions. The staff Credit loader does not silently fall back to direct Supabase Credit reads when Python is unavailable. It displays an unavailable state instead of presenting stale or browser-calculated figures.

- `GET /api/v1/credit/workspace/` — role-scoped Credit datasets, including members, balances, loans, guarantors, ledger, products, assessments, documents, repayment schedules, recovery cases and contact history. Python returns role-specific `data_access` flags, dataset completeness, member and loan summaries, eligible recovery candidates, and instalment-level overdue loan summaries. Reads use the caller's verified Supabase JWT and remain subject to existing Supabase RLS.
- `GET /api/v1/credit/portfolio-risk/` — Python-only, read-only portfolio monitoring for authorised executive, Credit, Recovery, Compliance and Audit roles. It calculates overdue instalment ageing, arrears, PAR30/PAR90 and product exposure from disbursed loans and repayment schedules, with bounded pagination and an explicit completeness indicator.
- `POST /api/v1/credit/appraisal/` — Python-only, read-only appraisal calculation for authorised Credit, Loans, executive, compliance and audit roles. It reads the selected loan, member, member balance, loan product and guarantor records using the caller's Supabase JWT, applies the product's configured rate method and term/limit rules, and returns estimated instalments, indicative affordability, security coverage and risk flags. All results require human review.
- `POST /api/v1/credit/actions/<action>/` — allowlisted, role-checked staff actions for loan-limit checks, Loans Officer application creation and assessment, document verification, Credit Officer / Board Credit decisions, teller / administrator disbursement and repayment posting. Python validates the request and forwards it to the existing PostgreSQL RPC using the caller's JWT; the database procedure remains responsible for its transaction, workflow rules and audit events.
- `POST /api/v1/credit/recovery/cases/` and `PATCH /api/v1/credit/recovery/cases/<uuid>/` — Recovery Officer / administrator case opening and updates. Python checks that a loan is disbursed, has an outstanding balance and has overdue unpaid instalments; it validates active Recovery Officer assignments and recovery status transitions. The existing unique loan-to-case index remains authoritative against duplicates.
- `POST /api/v1/credit/recovery/cases/<uuid>/interactions/` — validates and records contact history, including required amount and date for a promise-to-pay. Closed or resolved cases cannot receive new interactions.
- `POST /api/v1/credit/documents/upload/` — Loans Officer-only document upload through Python. Python stores the file in the existing `loan-documents` bucket and creates the existing metadata row using the caller's JWT; it removes the uploaded object if metadata creation fails.
- `GET /api/v1/credit/documents/<uuid>/signed-url/` — checks the caller's role and RLS-visible document row before requesting a short-lived signed URL from Supabase Storage.

Supabase RLS and existing PostgreSQL RPC guardrails remain the final authority for all data access and financial writes. The Python service does not use a service-role key and does not bypass RLS. Credit approvals, board referrals, disbursement, repayments and audit events continue through the existing database procedures.

## HR data and access model

- All HR reads are sent to the existing Supabase PostgREST API using the caller's verified access token and public anon/publishable key.
- Supabase RLS remains the row-level authority. The Python service does not use a service-role key and does not bypass RLS.
- The HR dashboard has an additional server-side role gate for active `admin` and `hr_admin` roles.
- The personal HR endpoint adds the authenticated user's ID as a query filter and returns only self-service records.
- All Python HR endpoints in this phase are read-only. They do not create, update, approve, delete or pay anything.
- Payroll values are shown only to the HR dashboard roles permitted by the existing database policies. Individual payslips remain governed by the existing payroll RLS policies.
- The HR data model already exists in Supabase; this phase does not create duplicate HR tables or alter database policies.

## Local setup

1. Use Python 3.12.
2. Create and activate a virtual environment.
3. Install `requirements.txt`.
4. Copy `.env.example` to `.env` and set a new Django secret plus the existing Supabase project URL and public anon/publishable key. Never use a service-role key in this service.
5. Run `python manage.py check` and `python manage.py test` from this directory.
6. Run `python manage.py runserver` for local development.

## Security boundaries

- Authentication is verified by Supabase Auth.
- Browser-supplied role names are never accepted as authorization evidence.
- Every HR data request uses the caller's own Supabase JWT, so existing RLS policies remain in force.
- Do not put secrets in Git, frontend JavaScript or logs.
- Keep HTTPS enabled in production and configure exact frontend origins and hostnames.

## Release discipline

- Develop and test Credit features on the feature branch before integrating them into `main`.
- Run `python manage.py check` and `python manage.py test` from `backend/`, plus the repository's static validation workflow.
- Verify role isolation, RLS outcomes and the existing database approval controls with representative staff accounts before release.
- Render production services are configured to build from `main`; do not deploy feature-branch work directly to production.
- Do not add service-role credentials to the backend or browser. Keep all data operations caller-scoped and auditable.
