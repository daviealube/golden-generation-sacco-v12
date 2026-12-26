drop policy if exists hr_payroll_periods_employee_read on public.hr_payroll_periods;
create policy hr_payroll_periods_employee_read on public.hr_payroll_periods
for select to authenticated
using(status in ('approved','paid','closed') and exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active'));