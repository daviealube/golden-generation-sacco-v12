drop policy if exists hr_payroll_periods_employee_read on public.hr_payroll_periods;
create policy hr_payroll_periods_employee_read on public.hr_payroll_periods
for select to authenticated
using(status in ('approved','paid','closed') and exists(select 1 from public.hr_payroll_entries e where e.period_id=hr_payroll_periods.id and e.employee_user_id=(select auth.uid())));