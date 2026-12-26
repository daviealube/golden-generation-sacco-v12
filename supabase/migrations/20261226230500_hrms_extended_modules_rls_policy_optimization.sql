-- Optimise the extended HRMS module RLS policies. Keep a single SELECT policy
-- per table while preserving HR administration and employee self-service boundaries.

drop policy if exists hr_workforce_plans_hr_manage on public.hr_workforce_plans;
create policy hr_workforce_plans_hr_read on public.hr_workforce_plans for select to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_workforce_plans_hr_insert on public.hr_workforce_plans for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_workforce_plans_hr_update on public.hr_workforce_plans for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_workforce_plans_hr_delete on public.hr_workforce_plans for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_engagement_surveys_hr_manage on public.hr_engagement_surveys;
drop policy if exists hr_engagement_surveys_staff_read on public.hr_engagement_surveys;
create policy hr_engagement_surveys_read on public.hr_engagement_surveys for select to authenticated
using((status='open' and (select is_staff())) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_surveys_hr_insert on public.hr_engagement_surveys for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_surveys_hr_update on public.hr_engagement_surveys for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_surveys_hr_delete on public.hr_engagement_surveys for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_engagement_responses_self_manage on public.hr_engagement_responses;
drop policy if exists hr_engagement_responses_hr_read on public.hr_engagement_responses;
create policy hr_engagement_responses_read on public.hr_engagement_responses for select to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_engagement_responses_self_insert on public.hr_engagement_responses for insert to authenticated
with check(employee_user_id=(select auth.uid()) and (select is_staff()) and exists(select 1 from public.hr_engagement_surveys q where q.id=survey_id and q.status='open'));

drop policy if exists hr_service_requests_hr_manage on public.hr_service_requests;
drop policy if exists hr_service_requests_self_read on public.hr_service_requests;
drop policy if exists hr_service_requests_self_create on public.hr_service_requests;
create policy hr_service_requests_read on public.hr_service_requests for select to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_service_requests_insert on public.hr_service_requests for insert to authenticated
with check((employee_user_id=(select auth.uid()) and (select is_staff()) and status='submitted' and assigned_to is null and resolved_at is null) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_service_requests_hr_update on public.hr_service_requests for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_service_requests_hr_delete on public.hr_service_requests for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_asset_assignments_hr_manage on public.hr_asset_assignments;
drop policy if exists hr_asset_assignments_self_read on public.hr_asset_assignments;
create policy hr_asset_assignments_read on public.hr_asset_assignments for select to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_asset_assignments_hr_insert on public.hr_asset_assignments for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_asset_assignments_hr_update on public.hr_asset_assignments for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_asset_assignments_hr_delete on public.hr_asset_assignments for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_travel_requests_hr_manage on public.hr_travel_requests;
drop policy if exists hr_travel_requests_self_read on public.hr_travel_requests;
drop policy if exists hr_travel_requests_self_create on public.hr_travel_requests;
create policy hr_travel_requests_read on public.hr_travel_requests for select to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_travel_requests_insert on public.hr_travel_requests for insert to authenticated
with check((employee_user_id=(select auth.uid()) and (select is_staff()) and status='submitted' and reviewed_by is null) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_travel_requests_hr_update on public.hr_travel_requests for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_travel_requests_hr_delete on public.hr_travel_requests for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_recognition_awards_hr_manage on public.hr_recognition_awards;
drop policy if exists hr_recognition_awards_self_read on public.hr_recognition_awards;
create policy hr_recognition_awards_read on public.hr_recognition_awards for select to authenticated
using(employee_user_id=(select auth.uid()) and (select is_staff()) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_recognition_awards_hr_insert on public.hr_recognition_awards for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_recognition_awards_hr_update on public.hr_recognition_awards for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_recognition_awards_hr_delete on public.hr_recognition_awards for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

drop policy if exists hr_employee_document_index_hr_manage on public.hr_employee_document_index;
drop policy if exists hr_employee_document_index_self_read on public.hr_employee_document_index;
create policy hr_employee_document_index_read on public.hr_employee_document_index for select to authenticated
using((employee_user_id=(select auth.uid()) and confidentiality='employee_visible' and (select is_staff())) or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_employee_document_index_hr_insert on public.hr_employee_document_index for insert to authenticated
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_employee_document_index_hr_update on public.hr_employee_document_index for update to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));
create policy hr_employee_document_index_hr_delete on public.hr_employee_document_index for delete to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in('admin','hr_admin')));

