-- Harden SECURITY DEFINER execution contexts against temporary-schema shadowing.
-- All application functions retain public and extensions resolution, with pg_temp last.
DO $migration$
DECLARE fn record;
BEGIN
  FOR fn IN
    SELECT p.oid::regprocedure AS signature
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.prosecdef
  LOOP
    EXECUTE format(
      'ALTER FUNCTION %s SET search_path TO pg_catalog, public, extensions, pg_temp',
      fn.signature
    );
  END LOOP;
END
$migration$;

-- Explicit deny-all policies document the server-only nature of these tables.
DROP POLICY IF EXISTS password_otps_deny_all ON public.password_otps;
CREATE POLICY password_otps_deny_all
ON public.password_otps
FOR ALL TO public
USING (false)
WITH CHECK (false);

DROP POLICY IF EXISTS staff_login_rate_limits_deny_all ON public.staff_login_rate_limits;
CREATE POLICY staff_login_rate_limits_deny_all
ON public.staff_login_rate_limits
FOR ALL TO public
USING (false)
WITH CHECK (false);

-- Member directory lookup is only available to a signed-in, active SACCO member.
CREATE OR REPLACE FUNCTION public.find_member(p_member_no text)
RETURNS TABLE(id uuid, full_name text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path TO pg_catalog, public, extensions, pg_temp
AS $function$
  SELECT m.id, m.full_name
  FROM public.members AS m
  WHERE upper(m.member_no) = upper(btrim(p_member_no))
    AND m.status = 'active'
    AND public.my_member_id() IS NOT NULL
    AND m.id <> public.my_member_id()
$function$;
