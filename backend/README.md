# Golden Generation SACCO — Python API

This is an additive Django REST Framework backend. It preserves the existing HTML workspaces, Supabase project, staff accounts, credentials, records and Edge Functions. The current frontend remains the sign-in and workspace experience.

## Current endpoints

- `GET /api/v1/health/` — public service health check.
- `GET /api/v1/session/` — verifies the existing Supabase Bearer token and resolves the caller's staff identity under the existing staff-table RLS policy.
- `GET /api/v1/hr/workspace/` — reads the existing HR administration datasets in parallel for active `admin` and `hr_admin` staff. It returns the existing employee, leave, attendance, performance, recruitment/onboarding-related, payroll, scheduling, benefits, safety, talent, compliance, service-request, asset, travel and audit data sets under their existing names.\n- `GET /api/v1/hr/dashboard/` — HR administration summary. Restricted to active `admin` and `hr_admin` staff roles. Reads staff totals, HR employee profiles, pending leave, daily attendance, open HR service requests, recent leave/service requests and recent payroll periods.
- `GET /api/v1/hr/me/` — returns only the signed-in staff member's own HR profile, leave requests, attendance and published performance reviews.

## Credit data and access model


- `GET /api/v1/credit/workspace/` — role-scoped Credit workspace datasets (members, balances, loans, guarantors, ledger, products, assessments, documents and repayment schedules) plus exact-decimal portfolio metrics. Reads use the caller's verified Supabase JWT and remain subject to existing Supabase RLS.
- `POST /api/v1/credit/actions/<action>/` — allowlisted, role-checked staff actions for loan limits, Loans Officer application creation and assessment, document verification, Credit Officer / Board Credit decisions, and teller / administrator disbursement. Python validates the request and forwards it to the existing PostgreSQL RPC using the caller's JWT; the database procedure remains responsible for its transaction, workflow rules and audit events.
- `POST /api/v1/credit/documents/upload/` — Loans Officer-only document upload through Python. Python stores the file in the existing `loan-documents` bucket and creates the existing metadata row using the caller's JWT; it removes the uploaded object if metadata creation fails.
- `GET /api/v1/credit/documents/<uuid>/signed-url/` — checks the caller's role and RLS-visible document row before requesting a short-lived signed URL from Supabase Storage.

## HR data and access model

- All HR reads are sent to the existing Supabase PostgREST API using the caller's verified access token and public anon/publishable key.
- Supabase RLS remains the row-level authority. The Python service does not use a service-role key and does not bypass RLS.
- The HR dashboard has an additional server-side role gate for active `admin` and `hr_admin` roles.
- The personal HR endpoint adds the authenticated user's ID as a query filter and returns only self-service records.
- All Python HR endpoints in this phase are read-only. They do not create, update, approve, delete or pay anything.
- Payroll values are shown only to the HR dashboard roles permitted by the existing database policies. Individual payslips remain governed by the existing payroll RLS policies.
- The HR data model already exists in Supabase; this phase does not create duplicate HR tables or alter database policies.

## Recovery data and access model

- `GET /api/v1/recovery/workspace/` — read-only Python Recovery desk data and metrics for authorised Recovery, executive, Credit, Compliance and Audit roles. It reads recovery cases, contact history, disbursed loans and overdue repayment schedules using the caller’s Supabase JWT. Existing row-level policies restrict Recovery Officers to their assigned cases. The endpoint does not open/close cases, record interactions, or post/reverse repayments.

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

## Next integration milestone

Connect the existing HR workspace to `/api/v1/hr/workspace/` and `/api/v1/hr/dashboard/` in shadow mode first. After the HR dashboard and self-service data are verified against real staff accounts, implement write workflows one at a time, checking the existing RLS policies and approval controls before enabling each operation.

- `GET /api/v1/credit/portfolio-risk/` — Python-only, read-only portfolio monitoring for authorised executive, Credit, Recovery, Compliance and Audit roles. It calculates overdue instalment ageing, arrears, PAR30/PAR90 and product exposure from disbursed loans and repayment schedules, with bounded pagination and an explicit completeness indicator. It does not change loan status or initiate recovery action.\n- `POST /api/v1/credit/appraisal/` — Python-only, read-only appraisal calculation for authorised Credit, Loans, executive, compliance and audit roles. It reads the selected loan, member, member balance, loan product and guarantor records using the caller's Supabase JWT, applies the product's configured rate method and term/limit rules, and returns estimated instalments, indicative affordability, security coverage and risk flags. It does not write loan records, approve/reject applications, or disburse funds. All results require human review.


## ICT support API

- `GET /api/v1/ict/tickets/` — staff see only their own tickets; ICT Officers, administrators, the CEO and Internal Audit can see the queue subject to existing Supabase RLS.
- `POST /api/v1/ict/tickets/` — any active staff member can submit a ticket. Python generates the GGS-ICT reference and derives requester identity and ownership from the verified session; browser-supplied owner, status and assignment fields are rejected.
- `PATCH /api/v1/ict/tickets/<uuid>/` — only ICT Officers and administrators can assign tickets, update status and add resolution notes. The caller's JWT is used for every write, and the existing database policies remain authoritative.
- Ticket categories and statuses are validated against the live database constraints. No new tables or policies are created by this API phase.


## Finance & Accounts API

- `GET /api/v1/finance/workspace/` — read-only Python Finance & Accounts dashboard for Accountant, Administrator, CEO, Internal Audit, Board Chair and Board Treasurer roles.
- Returns the existing trial balance, posted-ledger lines, chart of accounts, accounting periods, journal status summaries, cashbook activity, bank reconciliation status and permitted accounting audit events.
- Optional `start_date=YYYY-MM-DD` and `end_date=YYYY-MM-DD` filters constrain posted-ledger, journal and cashbook activity. Trial-balance totals are explicitly labelled as all-posted-history totals.
- Supervisory Committee receives only the accounting audit-event feed, matching its narrower existing RLS permission. Other staff roles are denied.
- Every database read uses the caller's verified Supabase JWT. Both accounting reporting views were checked and already use `security_invoker=true`; existing RLS remains authoritative.
- This phase is read-only: it does not create or post journal entries, close accounting periods, approve vouchers, reconcile bank statements, or modify member balances. No Supabase schema or policy changes are made.

- The staff portal includes a separate read-only Python reporting panel and a Supervisory Committee audit-only panel. The browser API base is supplied through `window.GGS_PYTHON_API_BASE`; it is intentionally not pointed at the protected `.vercel.app` hostname.
- Vercel integration: the stable project alias `backend-gold-six-74.vercel.app` is the browser API host. Project SSO protection is scoped to protect unique production deployment URLs and all previews, while the stable production alias is reachable by the staff portal. The API still requires a verified Supabase bearer token for every staff endpoint; only the minimal health endpoint is public. `DJANGO_ALLOWED_HOSTS` includes the stable alias, and `CORS_ALLOWED_ORIGINS` is restricted to the SACCO frontend production and preview origins. Do not expose a Vercel automation bypass secret in browser code.
