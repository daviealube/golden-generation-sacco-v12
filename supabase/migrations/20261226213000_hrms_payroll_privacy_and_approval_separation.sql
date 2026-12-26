-- Protect employee payslip period metadata and enforce HR approval separation.
create or replace function private.get_my_released_payroll_periods()
returns table (
  id uuid,
  period_code text,
  pay_date date,
  status text
)
language sql
stable
security definer
set search_path = ''
as $$
  select p.id, p.period_code, p.pay_date, p.status
  from public.hr_payroll_periods p
  where p.status in ('approved', 'paid', 'closed')
    and exists (
      select 1 from public.staff s
      where s.user_id = auth.uid()
        and s.employment_status = 'active'
    );
$$;

revoke all on function private.get_my_released_payroll_periods() from public, anon, authenticated;
grant usage on schema private to authenticated;
grant execute on function private.get_my_released_payroll_periods() to authenticated;

create or replace function public.get_my_released_payroll_periods()
returns table (
  id uuid,
  period_code text,
  pay_date date,
  status text
)
language sql
stable
security invoker
set search_path = ''
as $$
  select * from private.get_my_released_payroll_periods();
$$;

revoke all on function public.get_my_released_payroll_periods() from public, anon;
grant execute on function public.get_my_released_payroll_periods() to authenticated;

drop policy if exists hr_payroll_periods_employee_read on public.hr_payroll_periods;

alter table public.hr_employee_claims
  add constraint hr_claims_separation_of_duties
  check (
    (reviewed_by is null or reviewed_by <> employee_user_id)
    and (paid_by is null or paid_by <> employee_user_id)
    and (reviewed_by is null or paid_by is null or reviewed_by <> paid_by)
  ) not valid;

alter table public.hr_employment_actions
  add constraint hr_employment_actions_separation_of_duties
  check (decided_by is null or requested_by is null or decided_by <> requested_by) not valid;

alter table public.hr_job_requisitions
  add constraint hr_job_requisitions_separation_of_duties
  check (approved_by is null or requested_by is null or approved_by <> requested_by) not valid;
