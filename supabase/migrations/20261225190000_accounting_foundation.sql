-- Accounting foundation: controlled double-entry journals and chart of accounts.
-- Apply only after reviewing this migration in the development environment.

create table if not exists public.accounting_periods (
  id uuid primary key default gen_random_uuid(),
  period_name text not null unique,
  start_date date not null,
  end_date date not null,
  status text not null default 'open' check (status in ('open','closed')),
  created_by uuid not null references auth.users(id),
  created_at timestamptz not null default now(),
  closed_by uuid references auth.users(id),
  closed_at timestamptz,
  constraint accounting_period_dates check (end_date >= start_date),
  constraint accounting_period_close_fields check (
    (status = 'open' and closed_by is null and closed_at is null)
    or (status = 'closed' and closed_by is not null and closed_at is not null)
  )
);

create table if not exists public.chart_of_accounts (
  id uuid primary key default gen_random_uuid(),
  account_code text not null unique,
  account_name text not null,
  account_type text not null check (account_type in ('asset','liability','equity','income','expense')),
  normal_balance text not null check (normal_balance in ('debit','credit')),
  parent_id uuid references public.chart_of_accounts(id),
  is_control_account boolean not null default false,
  is_active boolean not null default true,
  created_by uuid references auth.users(id),
  created_at timestamptz not null default now(),
  constraint chart_account_not_own_parent check (parent_id is null or parent_id <> id)
);

create table if not exists public.journal_entries (
  id uuid primary key default gen_random_uuid(),
  entry_number bigint generated always as identity unique,
  entry_date date not null,
  description text not null check (length(trim(description)) between 5 and 500),
  reference text,
  status text not null default 'draft' check (status in ('draft','submitted','posted','rejected')),
  created_by uuid not null references auth.users(id),
  created_at timestamptz not null default now(),
  submitted_by uuid references auth.users(id),
  submitted_at timestamptz,
  reviewed_by uuid references auth.users(id),
  reviewed_at timestamptz,
  review_note text,
  posted_by uuid references auth.users(id),
  posted_at timestamptz,
  constraint journal_workflow_fields check (
    (status = 'draft' and submitted_by is null and reviewed_by is null and posted_at is null)
    or (status = 'submitted' and submitted_by is not null and submitted_at is not null and reviewed_by is null and posted_at is null)
    or (status = 'posted' and submitted_by is not null and reviewed_by is not null and reviewed_at is not null and posted_by is not null and posted_at is not null)
    or (status = 'rejected' and submitted_by is not null and reviewed_by is not null and reviewed_at is not null and posted_at is null)
  )
);

create table if not exists public.journal_entry_lines (
  id uuid primary key default gen_random_uuid(),
  journal_entry_id uuid not null references public.journal_entries(id) on delete restrict,
  line_number integer not null check (line_number > 0),
  account_id uuid not null references public.chart_of_accounts(id),
  line_description text,
  debit numeric(18,2) not null default 0 check (debit >= 0),
  credit numeric(18,2) not null default 0 check (credit >= 0),
  created_at timestamptz not null default now(),
  constraint journal_line_one_side check ((debit > 0 and credit = 0) or (credit > 0 and debit = 0)),
  constraint journal_line_number_unique unique (journal_entry_id,line_number)
);

create index if not exists idx_journal_entries_date_status on public.journal_entries(entry_date,status);
create index if not exists idx_journal_lines_entry on public.journal_entry_lines(journal_entry_id);
create index if not exists idx_journal_lines_account on public.journal_entry_lines(account_id);

-- Initial conventional account-code framework. The SACCO can refine names and
-- add its approved subaccounts before the first posting.
insert into public.chart_of_accounts(account_code,account_name,account_type,normal_balance,is_control_account)
values
 ('1000','Assets','asset','debit',true),
 ('1100','Cash on Hand','asset','debit',false),
 ('1200','Bank Accounts','asset','debit',true),
 ('1300','Member Loans Receivable','asset','debit',true),
 ('1400','Accrued Income Receivable','asset','debit',false),
 ('2000','Liabilities','liability','credit',true),
 ('2100','Member Savings Deposits','liability','credit',false),
 ('2200','Member Dividends Payable','liability','credit',false),
 ('2300','Other Payables','liability','credit',false),
 ('3000','Equity','equity','credit',true),
 ('3100','Share Capital','equity','credit',false),
 ('3200','Retained Surplus / Accumulated Funds','equity','credit',false),
 ('4000','Income','income','credit',true),
 ('4100','Loan Interest Income','income','credit',false),
 ('4200','Fees and Commission Income','income','credit',false),
 ('4300','Other Operating Income','income','credit',false),
 ('5000','Expenses','expense','debit',true),
 ('5100','Staff Costs','expense','debit',false),
 ('5200','Administrative Expenses','expense','debit',false),
 ('5300','Finance Costs','expense','debit',false),
 ('5400','Credit Loss / Impairment Expense','expense','debit',false)
on conflict (account_code) do nothing;

alter table public.accounting_periods enable row level security;
alter table public.chart_of_accounts enable row level security;
alter table public.journal_entries enable row level security;
alter table public.journal_entry_lines enable row level security;

drop policy if exists accounting_periods_read_authorised on public.accounting_periods;
create policy accounting_periods_read_authorised on public.accounting_periods
for select to authenticated
using (coalesce(public.staff_role(),'') = any(array['accountant','admin','ceo','internal_auditor','board_chair','board_treasurer']));

drop policy if exists accounting_periods_manage_admin on public.accounting_periods;
create policy accounting_periods_manage_admin on public.accounting_periods
for all to authenticated
using (coalesce(public.staff_role(),'') = any(array['admin','ceo']))
with check (coalesce(public.staff_role(),'') = any(array['admin','ceo']));

drop policy if exists chart_accounts_read_authorised on public.chart_of_accounts;
create policy chart_accounts_read_authorised on public.chart_of_accounts
for select to authenticated
using (coalesce(public.staff_role(),'') = any(array['accountant','admin','ceo','internal_auditor','board_chair','board_treasurer']));

drop policy if exists chart_accounts_manage_admin on public.chart_of_accounts;
create policy chart_accounts_manage_admin on public.chart_of_accounts
for all to authenticated
using (coalesce(public.staff_role(),'') = any(array['admin','ceo']))
with check (coalesce(public.staff_role(),'') = any(array['admin','ceo']));

drop policy if exists journal_entries_read_authorised on public.journal_entries;
create policy journal_entries_read_authorised on public.journal_entries
for select to authenticated
using (coalesce(public.staff_role(),'') = any(array['accountant','admin','ceo','internal_auditor','board_chair','board_treasurer']));

drop policy if exists journal_lines_read_authorised on public.journal_entry_lines;
create policy journal_lines_read_authorised on public.journal_entry_lines
for select to authenticated
using (exists (
  select 1 from public.journal_entries j
  where j.id = journal_entry_lines.journal_entry_id
    and coalesce(public.staff_role(),'') = any(array['accountant','admin','ceo','internal_auditor','board_chair','board_treasurer'])
));

-- All journal mutations are RPC-only. Authenticated clients cannot directly
-- insert/update/delete journal headers or lines.
revoke all on public.accounting_periods, public.chart_of_accounts,
  public.journal_entries, public.journal_entry_lines from anon;
revoke insert, update, delete on public.journal_entries, public.journal_entry_lines from authenticated;
grant select on public.accounting_periods, public.chart_of_accounts,
  public.journal_entries, public.journal_entry_lines to authenticated;
grant insert, update, delete on public.accounting_periods, public.chart_of_accounts to authenticated;

create or replace function public.accounting_create_journal(
  p_entry_date date,
  p_description text,
  p_reference text,
  p_lines jsonb
) returns uuid
language plpgsql
security definer
set search_path = pg_catalog, public, extensions, pg_temp
as $$
declare
  v_role text := coalesce(public.staff_role(),'');
  v_uid uuid := auth.uid();
  v_id uuid;
  v_period_id uuid;
  v_debits numeric(18,2);
  v_credits numeric(18,2);
  v_count integer;
begin
  if v_uid is null or v_role not in ('accountant','admin') then
    raise exception 'Only authorised accounting staff can prepare journal entries';
  end if;
  if p_entry_date is null or p_description is null or length(trim(p_description)) not between 5 and 500 then
    raise exception 'Enter a valid journal date and description';
  end if;
  if jsonb_typeof(p_lines) <> 'array' or jsonb_array_length(p_lines) < 2 then
    raise exception 'A journal must contain at least two lines';
  end if;
  select id into v_period_id from public.accounting_periods
   where status='open' and p_entry_date between start_date and end_date
   limit 1;
  if v_period_id is null then raise exception 'The journal date is not within an open accounting period'; end if;

  select count(*),
         coalesce(sum((x->>'debit')::numeric),0),
         coalesce(sum((x->>'credit')::numeric),0)
    into v_count,v_debits,v_credits
    from jsonb_array_elements(p_lines) x;
  if v_count < 2 or v_debits <= 0 or round(v_debits,2) <> round(v_credits,2) then
    raise exception 'Journal debits and credits must be equal and greater than zero';
  end if;
  if exists (
    select 1 from jsonb_array_elements(p_lines) x
    left join public.chart_of_accounts a on a.id=(x->>'account_id')::uuid
    where a.id is null or not a.is_active
       or coalesce((x->>'debit')::numeric,0) < 0
       or coalesce((x->>'credit')::numeric,0) < 0
       or not ((coalesce((x->>'debit')::numeric,0)>0 and coalesce((x->>'credit')::numeric,0)=0)
            or (coalesce((x->>'credit')::numeric,0)>0 and coalesce((x->>'debit')::numeric,0)=0))
  ) then raise exception 'Each journal line must use an active account and contain either a debit or a credit'; end if;

  insert into public.journal_entries(entry_date,description,reference,created_by)
  values(p_entry_date,trim(p_description),nullif(trim(p_reference),''),v_uid)
  returning id into v_id;

  insert into public.journal_entry_lines(journal_entry_id,line_number,account_id,line_description,debit,credit)
  select v_id, row_number() over (), (x->>'account_id')::uuid,
         nullif(trim(x->>'description'), ''),
         coalesce((x->>'debit')::numeric,0),
         coalesce((x->>'credit')::numeric,0)
  from jsonb_array_elements(p_lines) x;
  return v_id;
end;
$$;

create or replace function public.accounting_submit_journal(p_journal_id uuid)
returns void
language plpgsql
security definer
set search_path = pg_catalog, public, extensions, pg_temp
as $$
declare v_role text := coalesce(public.staff_role(),''); v_uid uuid := auth.uid();
begin
  if v_uid is null or v_role not in ('accountant','admin') then raise exception 'Not authorised to submit journals'; end if;
  update public.journal_entries j
     set status='submitted',submitted_by=v_uid,submitted_at=now()
   where j.id=p_journal_id and j.status='draft' and j.created_by=v_uid
     and exists(select 1 from public.journal_entry_lines l where l.journal_entry_id=j.id)
     and (select round(sum(l.debit),2)=round(sum(l.credit),2) and sum(l.debit)>0
          from public.journal_entry_lines l where l.journal_entry_id=j.id);
  if not found then raise exception 'Journal not found, not owned by you, or not balanced'; end if;
end;
$$;

create or replace function public.accounting_review_journal(p_journal_id uuid,p_approve boolean,p_note text default null)
returns void
language plpgsql
security definer
set search_path = pg_catalog, public, extensions, pg_temp
as $$
declare v_role text := coalesce(public.staff_role(),''); v_uid uuid := auth.uid(); v_creator uuid;
begin
  if v_uid is null or v_role not in ('admin','ceo') then raise exception 'Only the CEO or an administrator can review journals'; end if;
  if not p_approve and (p_note is null or length(trim(p_note)) < 5) then raise exception 'A rejection reason of at least five characters is required'; end if;
  select created_by into v_creator from public.journal_entries where id=p_journal_id and status='submitted' for update;
  if v_creator is null then raise exception 'Submitted journal not found'; end if;
  if v_creator=v_uid then raise exception 'You cannot approve or reject a journal you prepared'; end if;
  if p_approve then
    update public.journal_entries set status='posted',reviewed_by=v_uid,reviewed_at=now(),
      review_note=nullif(trim(p_note),''),posted_by=v_uid,posted_at=now()
    where id=p_journal_id and status='submitted';
  else
    update public.journal_entries set status='rejected',reviewed_by=v_uid,reviewed_at=now(),
      review_note=trim(p_note)
    where id=p_journal_id and status='submitted';
  end if;
  if not found then raise exception 'Journal review could not be completed'; end if;
end;
$$;

revoke all on function public.accounting_create_journal(date,text,text,jsonb) from public,anon;
revoke all on function public.accounting_submit_journal(uuid) from public,anon;
revoke all on function public.accounting_review_journal(uuid,boolean,text) from public,anon;
grant execute on function public.accounting_create_journal(date,text,text,jsonb) to authenticated;
grant execute on function public.accounting_submit_journal(uuid) to authenticated;
grant execute on function public.accounting_review_journal(uuid,boolean,text) to authenticated;
