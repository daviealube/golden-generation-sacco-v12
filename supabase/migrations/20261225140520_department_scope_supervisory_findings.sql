alter table public.staff add column if not exists department text;
alter table public.staff drop constraint if exists staff_department_allowed_check;
alter table public.staff add constraint staff_department_allowed_check check (department is null or department = any (array['Administration','Finance & Accounts','Credit','Loans','Teller & Cash Operations','Member Services','Recovery','Compliance & Risk','Internal Audit','ICT','Human Resources','Procurement']::text[]));
create or replace function public.admin_list_staff_with_department()
returns table(user_id uuid,staff_no text,full_name text,role text,phone text,employment_status text,department text,hired_at timestamptz,created_at timestamptz,updated_at timestamptz)
language plpgsql stable security definer set search_path=public,pg_temp as $$
begin
 if coalesce(public.staff_role(),'') <> 'admin' then raise exception 'Only an active administrator can view staff records'; end if;
 return query select s.user_id,s.staff_no,s.full_name,s.role,s.phone,s.employment_status,s.department,s.hired_at,s.created_at,s.updated_at from public.staff s order by s.created_at,s.staff_no;
end; $$;
create or replace function public.admin_set_staff_department(p_user_id uuid,p_department text)
returns void language plpgsql security definer set search_path=public,pg_temp as $$
declare v_department text := nullif(btrim(p_department),'');
begin
 if coalesce(public.staff_role(),'') <> 'admin' then raise exception 'Only an active administrator can assign staff departments'; end if;
 if p_user_id is null then raise exception 'Staff account is required'; end if;
 if v_department is not null and v_department <> all(array['Administration','Finance & Accounts','Credit','Loans','Teller & Cash Operations','Member Services','Recovery','Compliance & Risk','Internal Audit','ICT','Human Resources','Procurement']::text[]) then raise exception 'Select a valid department'; end if;
 update public.staff set department=v_department,updated_at=now() where user_id=p_user_id;
 if not found then raise exception 'Staff account not found'; end if;
end; $$;
revoke all on function public.admin_list_staff_with_department() from public,anon;
revoke all on function public.admin_set_staff_department(uuid,text) from public,anon;
grant execute on function public.admin_list_staff_with_department() to authenticated;
grant execute on function public.admin_set_staff_department(uuid,text) to authenticated;
drop policy if exists supervisory_findings_read on public.supervisory_findings;
create policy supervisory_findings_read on public.supervisory_findings for select to authenticated using (
 exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and (
  s.role=any(array['admin','ceo','internal_auditor','board_chair','board_secretary','board_treasurer','board_member','supervisory_committee']::text[])
  or (s.role=any(array['loans_officer','credit_officer','board_credit','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer']::text[]) and s.department is not null and lower(btrim(s.department))=lower(btrim(responsible_department))
 )))
);
drop policy if exists supervisory_responses_read on public.supervisory_management_responses;
create policy supervisory_responses_read on public.supervisory_management_responses for select to authenticated using (
 response_by=(select auth.uid())
 or exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role=any(array['admin','ceo','internal_auditor','board_chair','board_secretary','board_treasurer','board_member','supervisory_committee']::text[]))
 or exists(select 1 from public.staff s join public.supervisory_findings f on lower(btrim(f.responsible_department))=lower(btrim(s.department)) where s.user_id=(select auth.uid()) and s.employment_status='active' and s.department is not null and s.role=any(array['loans_officer','credit_officer','board_credit','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer']::text[]) and f.id=supervisory_management_responses.finding_id)
);