create or replace function public.guard_hr_payroll_entry_period()
returns trigger language plpgsql security definer set search_path=public,pg_temp as $$
declare v_status text;
begin
 if TG_OP in ('UPDATE','DELETE') then
  select status into v_status from public.hr_payroll_periods where id=OLD.period_id for update;
  if v_status is distinct from 'draft' then raise exception 'Payroll entries cannot be changed after the draft period is submitted for review.'; end if;
 end if;
 if TG_OP in ('INSERT','UPDATE') then
  select status into v_status from public.hr_payroll_periods where id=NEW.period_id for update;
  if v_status is distinct from 'draft' then raise exception 'Payroll entries can only be added to a draft period.'; end if;
 end if;
 if TG_OP='DELETE' then return OLD; end if; return NEW;
end; $$;
revoke all on function public.guard_hr_payroll_entry_period() from public,anon,authenticated;
drop trigger if exists hr_payroll_entry_period_guard on public.hr_payroll_entries;
create trigger hr_payroll_entry_period_guard before insert or update or delete on public.hr_payroll_entries for each row execute function public.guard_hr_payroll_entry_period();
create or replace function public.refresh_hr_payroll_period_totals()
returns trigger language plpgsql security definer set search_path=public,pg_temp as $$
declare v_period uuid;
begin
 if TG_OP='DELETE' then v_period:=OLD.period_id; else v_period:=NEW.period_id; end if;
 update public.hr_payroll_periods p set
 employee_count=(select count(*) from public.hr_payroll_entries e where e.period_id=v_period),
 gross_total=coalesce((select sum(e.gross_pay) from public.hr_payroll_entries e where e.period_id=v_period),0),
 deductions_total=coalesce((select sum(e.total_deductions) from public.hr_payroll_entries e where e.period_id=v_period),0),
 net_total=coalesce((select sum(e.net_pay) from public.hr_payroll_entries e where e.period_id=v_period),0),
 employer_cost_total=coalesce((select sum(e.employer_total_cost) from public.hr_payroll_entries e where e.period_id=v_period),0),updated_at=now()
 where p.id=v_period;
 if TG_OP='UPDATE' and OLD.period_id is distinct from NEW.period_id then
 update public.hr_payroll_periods p set employee_count=(select count(*) from public.hr_payroll_entries e where e.period_id=OLD.period_id),
 gross_total=coalesce((select sum(e.gross_pay) from public.hr_payroll_entries e where e.period_id=OLD.period_id),0),
 deductions_total=coalesce((select sum(e.total_deductions) from public.hr_payroll_entries e where e.period_id=OLD.period_id),0),
 net_total=coalesce((select sum(e.net_pay) from public.hr_payroll_entries e where e.period_id=OLD.period_id),0),
 employer_cost_total=coalesce((select sum(e.employer_total_cost) from public.hr_payroll_entries e where e.period_id=OLD.period_id),0),updated_at=now()
 where p.id=OLD.period_id; end if;
 if TG_OP='DELETE' then return OLD; end if; return NEW;
end; $$;
revoke all on function public.refresh_hr_payroll_period_totals() from public,anon,authenticated;
drop trigger if exists hr_payroll_entry_totals_refresh on public.hr_payroll_entries;
create trigger hr_payroll_entry_totals_refresh after insert or update or delete on public.hr_payroll_entries for each row execute function public.refresh_hr_payroll_period_totals();