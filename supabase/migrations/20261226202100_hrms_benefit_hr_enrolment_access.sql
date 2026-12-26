drop policy if exists hr_employee_benefits_hr_insert on public.hr_employee_benefits;
create policy hr_employee_benefits_hr_insert on public.hr_employee_benefits for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
drop policy if exists hr_payroll_audit_read on public.hr_payroll_audit_events;
create policy hr_payroll_audit_read on public.hr_payroll_audit_events for select to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and (s.role in ('admin','hr_admin','internal_auditor') or (s.role='accountant' and table_name in ('hr_salary_components','hr_payroll_periods','hr_payroll_entries')))));