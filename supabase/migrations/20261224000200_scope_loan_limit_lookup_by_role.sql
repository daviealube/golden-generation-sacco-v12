create or replace function public.loan_limit(
  p_member uuid,
  p_product text,
  p_asset numeric default 0
)
returns numeric
language plpgsql
stable
security definer
set search_path = 'public'
as $function$
declare
  pr public.loan_products%rowtype;
  b public.member_balances%rowtype;
  lim numeric;
  v_role text := coalesce(public.staff_role(), '');
begin
  if auth.uid() is null then
    raise exception 'Sign in is required';
  end if;

  if p_member is distinct from public.my_member_id()
     and v_role not in ('admin','ceo','loans_officer','credit_officer','board_credit') then
    raise exception 'You are not authorised to view this member loan limit';
  end if;

  select * into pr from public.loan_products where code = p_product;
  if not found then raise exception 'Unknown loan product'; end if;

  select * into b from public.member_balances where member_id = p_member;
  if not found then raise exception 'Member balance record not found'; end if;

  if pr.limit_basis = 'deposits_multiple' then
    lim := b.deposits * pr.limit_factor - b.loan_outstanding;
  elsif pr.limit_basis = 'free_deposits_pct' then
    lim := b.free_deposits * pr.limit_factor;
  else
    lim := coalesce(p_asset, 0) * pr.limit_factor;
  end if;

  if pr.cap_amount is not null then lim := least(lim, pr.cap_amount); end if;
  return greatest(lim, 0);
end;
$function$;