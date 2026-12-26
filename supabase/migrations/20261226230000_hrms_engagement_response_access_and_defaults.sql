-- HRMS extended modules: workforce planning, employee engagement, HR service desk,
-- staff asset assignments, official travel, recognition, and employee document index.
-- The initial schema and RLS policies were applied through the Supabase migration
-- hrms_extended_workforce_engagement_services. This follow-up records the hardening
-- applied after the first live schema verification.
alter table public.hr_engagement_surveys alter column anonymous set default false;
drop policy if exists hr_engagement_responses_hr_read on public.hr_engagement_responses;
create policy hr_engagement_responses_hr_read on public.hr_engagement_responses for select to authenticated
using (exists(
 select 1 from public.staff s
 where s.user_id=(select auth.uid())
 and s.employment_status='active'
 and s.role in ('admin','hr_admin')
));
