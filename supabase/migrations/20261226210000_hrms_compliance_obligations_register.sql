create table if not exists public.hr_compliance_obligations (
 id uuid primary key default gen_random_uuid(),
 obligation_title text not null check(length(trim(obligation_title)) between 3 and 180),
 obligation_category text not null check(obligation_category in ('payroll_tax','social_security','health_cover','housing_levy','labour_returns','employment_contracts','workplace_safety','insurance','data_protection','policy_review','training','other')),
 regulatory_body text,
 frequency text not null default 'one_off' check(frequency in ('monthly','quarterly','semi_annual','annual','one_off')),
 responsible_user_id uuid references public.staff(user_id) on delete set null,
 due_date date not null,
 status text not null default 'pending' check(status in ('pending','in_progress','completed','not_applicable')),
 evidence_reference text,
 notes text,
 completed_at timestamptz,
 verified_by uuid references public.staff(user_id),
 created_by uuid not null references public.staff(user_id),
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now(),
 check(status<>'completed' or completed_at is not null)
);
create index if not exists hr_compliance_due_idx on public.hr_compliance_obligations(status,due_date);
create index if not exists hr_compliance_owner_idx on public.hr_compliance_obligations(responsible_user_id,due_date);
alter table public.hr_compliance_obligations enable row level security;
grant select,insert,update,delete on public.hr_compliance_obligations to authenticated;
create policy hr_compliance_obligations_read on public.hr_compliance_obligations for select to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','ceo','compliance_officer','internal_auditor')));
create policy hr_compliance_obligations_manage on public.hr_compliance_obligations for all to authenticated
using(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','compliance_officer')))
with check(exists(select 1 from public.staff s where s.user_id=(select auth.uid()) and s.employment_status='active' and s.role in ('admin','hr_admin','compliance_officer')));
create or replace function public.log_hr_compliance_obligation_change()
returns trigger language plpgsql security definer set search_path=public,pg_temp as $$
declare v_id uuid;
begin
 if TG_OP='DELETE' then v_id:=OLD.id; else v_id:=NEW.id; end if;
 insert into public.hr_payroll_audit_events(table_name,record_id,action,changed_by,old_data,new_data)
 values(TG_TABLE_NAME,v_id,TG_OP,auth.uid(),case when TG_OP in ('UPDATE','DELETE') then to_jsonb(OLD) else null end,case when TG_OP in ('INSERT','UPDATE') then to_jsonb(NEW) else null end);
 if TG_OP='DELETE' then return OLD; end if; return NEW;
end; $$;
revoke all on function public.log_hr_compliance_obligation_change() from public,anon,authenticated;
create trigger hr_compliance_obligations_audit after insert or update or delete on public.hr_compliance_obligations for each row execute function public.log_hr_compliance_obligation_change();