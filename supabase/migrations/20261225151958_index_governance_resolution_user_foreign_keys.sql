create index if not exists governance_resolution_actions_assigned_by_idx
  on public.governance_resolution_actions (assigned_by);

create index if not exists governance_resolution_actions_reviewed_by_idx
  on public.governance_resolution_actions (reviewed_by);

create index if not exists governance_resolution_progress_submitted_by_idx
  on public.governance_resolution_progress (submitted_by);

create index if not exists governance_resolution_verifications_verifier_id_idx
  on public.governance_resolution_verifications (verifier_id);
