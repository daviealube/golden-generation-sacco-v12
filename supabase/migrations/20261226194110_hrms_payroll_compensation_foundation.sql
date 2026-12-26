create table if not exists public.hr_salary_components (
 id uuid primary key default gen_random_uuid(), employee_user_id uuid not null references public.staff(user_id) on delete restrict,
 component_name text not null check (length(trim(component_name)) between 2 and 120),
 component_type text not null check (component_type in ('earning','deduction')), amount numeric(14,2) not null check (amount>=0),
 frequency text not null default 'monthly' check (frequency in ('monthly','one_off')), taxable boolean not null default true,
 pensionable boolean not null default false, effective_from date not null, effective_to date,
 approval_status text not null default 'pending' check (approval_status in ('pending','approved','rejected','superseded')),
 created_by uuid not null references public.staff(user_id), approved_by uuid references public.staff(user_id), approved_at timestamptz,
 notes text, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check (effective_to is null or effective_to>=effective_from), check (approved_by is null or approved_by<>created_by)
);
create table if not exists public.hr_payroll_periods (
 id uuid primary key default gen_random_uuid(), period_code text not null unique check(length(trim(period_code)) between 4 and 30),
 period_start date not null, period_end date not null, pay_date date not null, currency char(3) not null default 'KES' check(currency='KES'),
 status text not null default 'draft' check(status in ('draft','under_review','approved','paid','closed','rejected')),
 employee_count integer not null default 0 check(employee_count>=0), gross_total numeric(16,2) not null default 0 check(gross_total>=0),
 deductions_total numeric(16,2) not null default 0 check(deductions_total>=0), net_total numeric(16,2) not null default 0 check(net_total>=0),
 employer_cost_total numeric(16,2) not null default 0 check(employer_cost_total>=0),
 created_by uuid not null references public.staff(user_id), reviewed_by uuid references public.staff(user_id), reviewed_at timestamptz,
 paid_recorded_by uuid references public.staff(user_id), paid_recorded_at timestamptz, payment_reference text, review_note text,
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 check(period_end>=period_start), check(pay_date>=period_start), check(reviewed_by is null or reviewed_by<>created_by)
);
create table if not exists public.hr_payroll_entries (
 id uuid primary key default gen_random_uuid(), period_id uuid not null references public.hr_payroll_periods(id) on delete restrict,
 employee_user_id uuid not null references public.staff(user_id) on delete restrict,
 basic_salary numeric(14,2) not null default 0 check(basic_salary>=0), allowances numeric(14,2) not null default 0 check(allowances>=0),
 overtime numeric(14,2) not null default 0 check(overtime>=0), bonus numeric(14,2) not null default 0 check(bonus>=0),
 gross_pay numeric(14,2) not null default 0 check(gross_pay>=0), taxable_pay numeric(14,2) not null default 0 check(taxable_pay>=0),
 paye numeric(14,2) not null default 0 check(paye>=0), nssf_employee numeric(14,2) not null default 0 check(nssf_employee>=0),
 shif_employee numeric(14,2) not null default 0 check(shif_employee>=0), housing_levy_employee numeric(14,2) not null default 0 check(housing_levy_employee>=0),
 other_deductions numeric(14,2) not null default 0 check(other_deductions>=0), total_deductions numeric(14,2) not null default 0 check(total_deductions>=0),
 net_pay numeric(14,2) not null default 0 check(net_pay>=0), employer_nssf numeric(14,2) not null default 0 check(employer_nssf>=0),
 employer_housing_levy numeric(14,2) not null default 0 check(employer_housing_levy>=0), employer_total_cost numeric(14,2) not null default 0 check(employer_total_cost>=0),
 calculation_reference text, line_status text not null default 'draft' check(line_status in ('draft','verified','excluded')),
 created_by uuid not null references public.staff(user_id), created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 unique(period_id,employee_user_id), check(gross_pay=basic_salary+allowances+overtime+bonus),
 check(total_deductions=paye+nssf_employee+shif_employee+housing_levy_employee+other_deductions),
 check(net_pay=gross_pay-total_deductions), check(employer_total_cost=gross_pay+employer_nssf+employer_housing_levy)
);
create table if not exists public.hr_payroll_audit_events (
 id bigint generated always as identity primary key, table_name text not null, record_id uuid not null,
 action text not null check(action in ('INSERT','UPDATE','DELETE')), changed_by uuid, changed_at timestamptz not null default now(),
 old_data jsonb, new_data jsonb
);
create index if not exists hr_salary_components_employee_effective_idx on public.hr_salary_components(employee_user_id,effective_from desc);
create index if not exists hr_payroll_periods_status_paydate_idx on public.hr_payroll_periods(status,pay_date desc);
create index if not exists hr_payroll_entries_employee_period_idx on public.hr_payroll_entries(employee_user_id,period_id);
create index if not exists hr_payroll_audit_events_changed_idx on public.hr_payroll_audit_events(changed_at desc);
alter table public.hr_salary_components enable row level security;
alter table public.hr_payroll_periods enable row level security;
alter table public.hr_payroll_entries enable row level security;
alter table public.hr_payroll_audit_events enable row level security;
grant select,insert,update,delete on public.hr_salary_components to authenticated;
grant select,insert,update,delete on public.hr_payroll_periods to authenticated;
grant select,insert,update,delete on public.hr_payroll_entries to authenticated;
grant select on public.hr_payroll_audit_events to authenticated;
create policy hr_salary_components_read on public.hr_salary_components for select to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','accountant')));
create policy hr_salary_components_manage on public.hr_salary_components for all to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin'))) with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
create policy hr_payroll_periods_read on public.hr_payroll_periods for select to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','accountant')));
create policy hr_payroll_periods_manage on public.hr_payroll_periods for all to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin'))) with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
create policy hr_payroll_entries_hr_read on public.hr_payroll_entries for select to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','accountant')));
create policy hr_payroll_entries_employee_read on public.hr_payroll_entries for select to authenticated using(employee_user_id=(select auth.uid()) and exists(select 1 from public.hr_payroll_periods p where p.id=period_id and p.status in ('approved','paid','closed')));
create policy hr_payroll_entries_manage on public.hr_payroll_entries for all to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin'))) with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
create policy hr_payroll_audit_read on public.hr_payroll_audit_events for select to authenticated using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','internal_auditor')));
create or replace function public.log_hr_payroll_change() returns trigger language plpgsql security definer set search_path=public,pg_temp as $$
declare v_id uuid; begin if TG_OP='DELETE' then v_id:=OLD.id; else v_id:=NEW.id; end if;
insert into public.hr_payroll_audit_events(table_name,record_id,action,changed_by,old_data,new_data)
values(TG_TABLE_NAME,v_id,TG_OP,auth.uid(),case when TG_OP in ('UPDATE','DELETE') then to_jsonb(OLD) else null end,case when TG_OP in ('INSERT','UPDATE') then to_jsonb(NEW) else null end);
if TG_OP='DELETE' then return OLD; end if; return NEW; end; $$;
revoke all on function public.log_hr_payroll_change() from public,anon,authenticated;
create trigger hr_salary_components_audit after insert or update or delete on public.hr_salary_components for each row execute function public.log_hr_payroll_change();
create trigger hr_payroll_periods_audit after insert or update or delete on public.hr_payroll_periods for each row execute function public.log_hr_payroll_change();
create trigger hr_payroll_entries_audit after insert or update or delete on public.hr_payroll_entries for each row execute function public.log_hr_payroll_change();