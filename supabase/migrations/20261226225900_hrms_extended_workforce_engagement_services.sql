-- Additional HRMS capabilities: workforce planning, engagement, employee service
-- requests, assigned assets, official travel, recognition, and document indexing.
-- All employee-facing rows are scoped to auth.uid(); HR administration is restricted
-- to active admin/hr_admin accounts. No staff credentials or existing HR records change.

create table if not exists public.hr_workforce_plans (
 id uuid primary key default gen_random_uuid(), plan_name text not null, department text not null,
 position_title text not null, approved_headcount integer not null default 0 check(approved_headcount>=0),
 current_headcount integer not null default 0 check(current_headcount>=0),
 proposed_headcount integer not null default 0 check(proposed_headcount>=0),
 annual_budget numeric(14,2) not null default 0 check(annual_budget>=0), currency char(3) not null default 'KES',
 planning_year integer not null check(planning_year between 2000 and 2200), justification text,
 status text not null default 'draft' check(status in('draft','submitted','approved','rejected','closed')),
 requested_by uuid not null references auth.users(id), reviewed_by uuid references auth.users(id),
 reviewed_at timestamptz, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check(reviewed_by is null or reviewed_by<>requested_by)
);
create table if not exists public.hr_engagement_surveys (
 id uuid primary key default gen_random_uuid(), title text not null, description text,
 opens_on date, closes_on date, anonymous boolean not null default false,
 status text not null default 'draft' check(status in('draft','open','closed','archived')),
 created_by uuid not null references auth.users(id), created_at timestamptz not null default now(),
 updated_at timestamptz not null default now(), check(closes_on is null or opens_on is null or closes_on>=opens_on)
);
create table if not exists public.hr_engagement_responses (
 id uuid primary key default gen_random_uuid(), survey_id uuid not null references public.hr_engagement_surveys(id) on delete cascade,
 employee_user_id uuid not null references auth.users(id), response_payload jsonb not null default '{}'::jsonb,
 submitted_at timestamptz not null default now(), unique(survey_id,employee_user_id)
);
create table if not exists public.hr_service_requests (
 id uuid primary key default gen_random_uuid(), request_reference text not null unique,
 employee_user_id uuid not null references auth.users(id),
 request_type text not null check(request_type in('employment_letter','payroll_query','leave_support','benefits_query','policy_question','personal_details_update','other')),
 subject text not null, description text not null,
 priority text not null default 'normal' check(priority in('low','normal','high','urgent')),
 status text not null default 'submitted' check(status in('submitted','assigned','in_progress','awaiting_employee','resolved','closed','rejected')),
 assigned_to uuid references auth.users(id), resolution_note text, resolved_at timestamptz,
 created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table if not exists public.hr_asset_assignments (
 id uuid primary key default gen_random_uuid(), employee_user_id uuid not null references auth.users(id),
 asset_category text not null, asset_description text not null, asset_tag text, serial_number text,
 issued_on date not null default current_date, expected_return_on date, returned_on date,
 condition_on_issue text not null default 'good', condition_on_return text,
 status text not null default 'issued' check(status in('issued','returned','lost','damaged','written_off')),
 issued_by uuid not null references auth.users(id), received_acknowledged_at timestamptz, notes text,
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check(expected_return_on is null or expected_return_on>=issued_on)
);
create table if not exists public.hr_travel_requests (
 id uuid primary key default gen_random_uuid(), employee_user_id uuid not null references auth.users(id),
 purpose text not null, destination text not null, departure_date date not null, return_date date not null,
 estimated_cost numeric(14,2) not null default 0 check(estimated_cost>=0), currency char(3) not null default 'KES',
 advance_required numeric(14,2) not null default 0 check(advance_required>=0),
 status text not null default 'submitted' check(status in('submitted','manager_review','hr_review','approved','rejected','completed','cancelled')),
 reviewed_by uuid references auth.users(id), reviewed_at timestamptz, settlement_reference text,
 settlement_amount numeric(14,2) check(settlement_amount is null or settlement_amount>=0),
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check(return_date>=departure_date), check(reviewed_by is null or reviewed_by<>employee_user_id)
);
create table if not exists public.hr_recognition_awards (
 id uuid primary key default gen_random_uuid(), employee_user_id uuid not null references auth.users(id),
 award_title text not null, award_category text not null, reason text not null,
 award_date date not null default current_date, monetary_value numeric(14,2) not null default 0 check(monetary_value>=0),
 approved_by uuid not null references auth.users(id), created_at timestamptz not null default now(),
 check(approved_by<>employee_user_id)
);
create table if not exists public.hr_employee_document_index (
 id uuid primary key default gen_random_uuid(), employee_user_id uuid not null references auth.users(id),
 document_type text not null, document_title text not null, storage_object_path text,
 issue_date date, expiry_date date,
 confidentiality text not null default 'confidential' check(confidentiality in('employee_visible','confidential','restricted')),
 uploaded_by uuid not null references auth.users(id), verified_by uuid references auth.users(id), verified_at timestamptz,
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check(expiry_date is null or issue_date is null or expiry_date>=issue_date)
);

create index if not exists hr_workforce_plans_year_status_idx on public.hr_workforce_plans(planning_year,status);
create index if not exists hr_engagement_surveys_status_idx on public.hr_engagement_surveys(status,opens_on,closes_on);
create index if not exists hr_engagement_responses_survey_idx on public.hr_engagement_responses(survey_id);
create index if not exists hr_service_requests_employee_idx on public.hr_service_requests(employee_user_id,created_at desc);
create index if not exists hr_service_requests_queue_idx on public.hr_service_requests(status,priority,created_at);
create index if not exists hr_asset_assignments_employee_idx on public.hr_asset_assignments(employee_user_id,status);
create index if not exists hr_travel_requests_employee_idx on public.hr_travel_requests(employee_user_id,created_at desc);
create index if not exists hr_recognition_awards_employee_idx on public.hr_recognition_awards(employee_user_id,award_date desc);
create index if not exists hr_employee_document_index_employee_idx on public.hr_employee_document_index(employee_user_id,document_type);

alter table public.hr_workforce_plans enable row level security;
alter table public.hr_engagement_surveys enable row level security;
alter table public.hr_engagement_responses enable row level security;
alter table public.hr_service_requests enable row level security;
alter table public.hr_asset_assignments enable row level security;
alter table public.hr_travel_requests enable row level security;
alter table public.hr_recognition_awards enable row level security;
alter table public.hr_employee_document_index enable row level security;

create policy hr_workforce_plans_hr_manage on public.hr_workforce_plans for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_surveys_hr_manage on public.hr_engagement_surveys for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_surveys_staff_read on public.hr_engagement_surveys for select to authenticated using(status='open' and (select is_staff()));
create policy hr_engagement_responses_self_manage on public.hr_engagement_responses for all to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()))
with check(employee_user_id=(select auth.uid()) and (select is_staff()) and exists(select 1 from public.hr_engagement_surveys q where q.id=survey_id and q.status='open'));
create policy hr_engagement_responses_hr_read on public.hr_engagement_responses for select to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_service_requests_hr_manage on public.hr_service_requests for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_service_requests_self_read on public.hr_service_requests for select to authenticated using(employee_user_id=(select auth.uid()) and (select is_staff()));
create policy hr_service_requests_self_create on public.hr_service_requests for insert to authenticated
with check(employee_user_id=(select auth.uid()) and (select is_staff()) and status='submitted' and assigned_to is null and resolved_at is null);
create policy hr_asset_assignments_hr_manage on public.hr_asset_assignments for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_asset_assignments_self_read on public.hr_asset_assignments for select to authenticated using(employee_user_id=(select auth.uid()) and (select is_staff()));
create policy hr_travel_requests_hr_manage on public.hr_travel_requests for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_travel_requests_self_read on public.hr_travel_requests for select to authenticated using(employee_user_id=(select auth.uid()) and (select is_staff()));
create policy hr_travel_requests_self_create on public.hr_travel_requests for insert to authenticated
with check(employee_user_id=(select auth.uid()) and (select is_staff()) and status='submitted' and reviewed_by is null);
create policy hr_recognition_awards_hr_manage on public.hr_recognition_awards for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_recognition_awards_self_read on public.hr_recognition_awards for select to authenticated using(employee_user_id=(select auth.uid()) and (select is_staff()));
create policy hr_employee_document_index_hr_manage on public.hr_employee_document_index for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_employee_document_index_self_read on public.hr_employee_document_index for select to authenticated
using(employee_user_id=(select auth.uid()) and confidentiality='employee_visible' and (select is_staff()));

grant select,insert,update,delete on public.hr_workforce_plans,public.hr_engagement_surveys,public.hr_engagement_responses,
 public.hr_service_requests,public.hr_asset_assignments,public.hr_travel_requests,public.hr_recognition_awards,
 public.hr_employee_document_index to authenticated;
revoke all on public.hr_workforce_plans,public.hr_engagement_surveys,public.hr_engagement_responses,
 public.hr_service_requests,public.hr_asset_assignments,public.hr_travel_requests,public.hr_recognition_awards,
 public.hr_employee_document_index from anon;
