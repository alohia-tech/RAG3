-- Plan 13: Eval page. Question sets, runs and per-question results.
-- Run in the Supabase SQL editor. Safe to re-run (idempotent).

create table if not exists public.eval_sets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name text not null check (char_length(name) between 1 and 100),
  cases jsonb not null default '[]'::jsonb,       -- list of EvalCase objects
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.eval_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  set_id uuid references public.eval_sets(id) on delete set null,
  name text not null check (char_length(name) between 1 and 100),
  cases jsonb not null,                             -- snapshot taken when the run starts
  options jsonb not null default '{}'::jsonb,       -- {"judge": bool, "web": bool}
  status text not null default 'running' check (status in ('running', 'stopped', 'completed')),
  total int not null check (total between 1 and 100),
  summary jsonb,
  created_at timestamptz not null default now(),
  finished_at timestamptz
);

create table if not exists public.eval_results (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.eval_runs(id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  case_index int not null check (case_index >= 0),
  passed boolean not null,
  result jsonb not null,                            -- CaseResult (answer, rules, judge, context)
  created_at timestamptz not null default now(),
  unique (run_id, case_index)                       -- each question recorded once per run
);

create index if not exists eval_sets_user_idx on public.eval_sets (user_id, updated_at desc);
create index if not exists eval_runs_user_idx on public.eval_runs (user_id, created_at desc);
create index if not exists eval_results_run_idx on public.eval_results (run_id, case_index);

alter table public.eval_sets enable row level security;
alter table public.eval_runs enable row level security;
alter table public.eval_results enable row level security;

drop policy if exists "eval_sets_own" on public.eval_sets;
create policy "eval_sets_own" on public.eval_sets for all
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists "eval_runs_own" on public.eval_runs;
create policy "eval_runs_own" on public.eval_runs for all
  using (user_id = auth.uid()) with check (user_id = auth.uid());

-- A result may only be attached to a run the user owns
drop policy if exists "eval_results_own" on public.eval_results;
create policy "eval_results_own" on public.eval_results for all
  using (user_id = auth.uid())
  with check (
    user_id = auth.uid()
    and exists (select 1 from public.eval_runs r where r.id = run_id and r.user_id = auth.uid())
  );
