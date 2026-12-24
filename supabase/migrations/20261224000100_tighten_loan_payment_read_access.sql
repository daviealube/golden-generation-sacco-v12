begin;
drop policy if exists "own repayments or staff" on public.loan_payments;
drop policy if exists "repayment records for member or authorised finance oversight" on public.loan_payments;
create policy "repayment records for member or authorised finance oversight"
on public.loan_payments
for select
to authenticated
using (
  exists (
    select 1
    from public.loans l
    where l.id = loan_payments.loan_id
      and l.member_id = (select public.my_member_id())
  )
  or coalesce((select public.staff_role()), '') = any (
    array[
      'admin','ceo','teller','loans_officer','credit_officer',
      'accountant','compliance_officer','internal_auditor',
      'board_chair','board_treasurer'
    ]::text[]
  )
  or (
    coalesce((select public.staff_role()), '') = 'board_credit'
    and exists (
      select 1 from public.loans l
      where l.id = loan_payments.loan_id
        and l.status = any(array['board_review','approved','rejected','disbursed','repaid','defaulted']::text[])
    )
  )
  or (
    coalesce((select public.staff_role()), '') = 'recovery_officer'
    and exists (
      select 1 from public.loans l
      where l.id = loan_payments.loan_id
        and l.status = 'disbursed'
        and l.outstanding > 0
    )
  )
);
commit;