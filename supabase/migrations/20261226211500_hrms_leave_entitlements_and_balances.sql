create table if not exists public.hr_leave_entitlements (
 id uuid primary key default gen_random_uuid(),
 employee_user_id uuid not null references public.staff(user_id) on delete restrict,
 leave_type text not null check(leave_type in ('annual','sick','maternity','paternity','compassionate','study','unpaid','other')),
 leave_year integer not null check(leave_year between 2000 and 2100),
 entitlement_days numeric(7,2) not null default 0 check(entitlement_days>=0 and entitlement_days<=366),
 carry_forward_days numeric(7,2) not null default 0 check(carry_forward_days>=0 and carry_forward_days<=366),
 adjustment_days numeric(7,2) not null default 0 check(adjustment_days between -366 and 366),
 notes text,
 created_by uuid not null references public.staff(user_id),
 updated_by uuid references public.staff(user_id),
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now(),
 unique(employee_user_id,leave_type,leave_year)
);
create index if not exists hr_leave_entitlements_employee_year_idx on public.hr_leave_entitlements(employee_user_id,leave_year desc);
alter table public.hr_leave_entitlements enable row level security;
grant select,insert,update,delete on public.hr_leave_entitlements to authenticated;
create policy hr_leave_entitlements_self_read on public.hr_leave_entitlements for select to authenticated
using(employee_user_id=(select auth.uid()));
create policy hr_leave_entitlements_hr_read on public.hr_leave_entitlements for select to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
create policy hr_leave_entitlements_hr_manage on public.hr_leave_entitlements for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin')));
create or replace function public.log_hr_leave_entitlement_change()
returns trigger language plpgsql security definer set search_path=public,pg_temp as $$
declare v_id uuid;
begin
 if TG_OP='DELETE' then v_id:=OLD.id; else v_id:=NEW.id; end if;
 insert into public.hr_payroll_audit_events(table_name,record_id,action,changed_by,old_data,new_data)
 values(TG_TABLE_NAME,v_id,TG_OP,auth.uid(),case when TG_OP in ('UPDATE','DELETE') then to_jsonb(OLD) else null end,case when TG_OP in ('INSERT','UPDATE') then to_jsonb(NEW) else null end);
 if TG_OP='DELETE' then return OLD; end if; return NEW;
end; $$;
revoke all on function public.log_hr_leave_entitlement_change() from public,anon,authenticated;
create trigger hr_leave_entitlements_audit after insert or update or delete on public.hr_leave_entitlements for each row execute function public.log_hr_leave_entitlement_change();