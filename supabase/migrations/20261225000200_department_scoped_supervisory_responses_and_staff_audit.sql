-- Restrict supervisory management responses to active staff and their assigned department.
-- Oversight roles retain cross-department visibility; operational roles are department-scoped.

DROP POLICY IF EXISTS supervisory_responses_read ON public.supervisory_management_responses;
CREATE POLICY supervisory_responses_read
ON public.supervisory_management_responses
FOR SELECT TO authenticated
USING (
  EXISTS (
    SELECT 1
    FROM public.staff s
    WHERE s.user_id = (SELECT auth.uid())
      AND s.employment_status = 'active'
      AND (
        s.role IN ('admin','ceo','internal_auditor','board_chair','board_secretary','board_treasurer','board_member','supervisory_committee')
        OR supervisory_management_responses.response_by = (SELECT auth.uid())
        OR (
          s.role IN ('loans_officer','credit_officer','board_credit','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer')
          AND s.department IS NOT NULL
          AND EXISTS (
            SELECT 1
            FROM public.supervisory_findings f
            WHERE f.id = supervisory_management_responses.finding_id
              AND lower(btrim(f.responsible_department)) = lower(btrim(s.department))
          )
        )
      )
  )
);

DROP POLICY IF EXISTS supervisory_responses_insert ON public.supervisory_management_responses;
CREATE POLICY supervisory_responses_insert
ON public.supervisory_management_responses
FOR INSERT TO authenticated
WITH CHECK (
  response_by = (SELECT auth.uid())
  AND EXISTS (
    SELECT 1
    FROM public.staff s
    JOIN public.supervisory_findings f
      ON f.id = supervisory_management_responses.finding_id
    WHERE s.user_id = (SELECT auth.uid())
      AND s.employment_status = 'active'
      AND s.role IN ('admin','ceo','loans_officer','credit_officer','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer')
      AND f.raised_by <> (SELECT auth.uid())
      AND f.status NOT IN ('verified_closed','accepted_risk')
      AND (
        s.role IN ('admin','ceo')
        OR (
          s.department IS NOT NULL
          AND lower(btrim(s.department)) = lower(btrim(f.responsible_department))
        )
      )
  )
);

DROP POLICY IF EXISTS supervisory_responses_update ON public.supervisory_management_responses;
CREATE POLICY supervisory_responses_update
ON public.supervisory_management_responses
FOR UPDATE TO authenticated
USING (
  response_by = (SELECT auth.uid())
  AND EXISTS (
    SELECT 1
    FROM public.staff s
    JOIN public.supervisory_findings f
      ON f.id = supervisory_management_responses.finding_id
    WHERE s.user_id = (SELECT auth.uid())
      AND s.employment_status = 'active'
      AND s.role IN ('admin','ceo','loans_officer','credit_officer','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer')
      AND (
        s.role IN ('admin','ceo')
        OR (
          s.department IS NOT NULL
          AND lower(btrim(s.department)) = lower(btrim(f.responsible_department))
        )
      )
  )
)
WITH CHECK (
  response_by = (SELECT auth.uid())
  AND EXISTS (
    SELECT 1
    FROM public.staff s
    JOIN public.supervisory_findings f
      ON f.id = supervisory_management_responses.finding_id
    WHERE s.user_id = (SELECT auth.uid())
      AND s.employment_status = 'active'
      AND s.role IN ('admin','ceo','loans_officer','credit_officer','teller','accountant','member_services','recovery_officer','compliance_officer','ict_officer','hr_admin','procurement_officer')
      AND (
        s.role IN ('admin','ceo')
        OR (
          s.department IS NOT NULL
          AND lower(btrim(s.department)) = lower(btrim(f.responsible_department))
        )
      )
  )
);

-- Staff audit history is readable only by active administrators.
DROP POLICY IF EXISTS staff_audit_events_admin_read ON public.staff_audit_events;
CREATE POLICY staff_audit_events_admin_read
ON public.staff_audit_events
FOR SELECT TO authenticated
USING (coalesce(public.staff_role(), '') = 'admin');
GRANT SELECT ON public.staff_audit_events TO authenticated;

-- OTP and login-throttle tables remain private to trusted server-side code.
REVOKE ALL ON TABLE public.password_otps FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.staff_login_rate_limits FROM PUBLIC, anon, authenticated;

-- These helpers are for Edge Functions or triggers, never browser RPC calls.
REVOKE EXECUTE ON FUNCTION public.clear_staff_login_attempt(text) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.consume_staff_login_attempt(text) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.assign_role_staff_number() FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.capture_staff_audit_event() FROM PUBLIC, anon, authenticated;
