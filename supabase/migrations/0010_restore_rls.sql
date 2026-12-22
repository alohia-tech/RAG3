-- Restore Row-Level Security on the core tables (found during Module 6 validation, 2026-12-22).
--
-- With only the public anon key and no login, rows of documents, chunks, threads and messages
-- were readable: RLS had been switched off (supabase/disable_rls_temp.sql did this for
-- documents/chunks during Module 2) or bypassed by an extra permissive policy.
--
-- This migration:
--   1. re-enables RLS on the four tables,
--   2. drops every policy on them that is not one of the policies from 0001/0002
--      (a stray "allow all" policy would otherwise keep the data open; each drop is reported),
--   3. recreates the original own-rows-only policies.
-- Every API route uses the logged-in user's token (app/deps.py: get_db), so the app keeps working.
-- Run in the Supabase SQL editor. Safe to re-run.

alter table public.threads   enable row level security;
alter table public.messages  enable row level security;
alter table public.documents enable row level security;
alter table public.chunks    enable row level security;

do $$
declare
  p record;
  expected text[] := array[
    'threads_select_own', 'threads_insert_own', 'threads_update_own', 'threads_delete_own',
    'messages_select_own', 'messages_insert_own', 'messages_update_own', 'messages_delete_own',
    'documents_select_own', 'documents_insert_own', 'documents_update_own', 'documents_delete_own',
    'chunks_select_own', 'chunks_insert_own', 'chunks_delete_own'
  ];
begin
  for p in
    select schemaname, tablename, policyname from pg_policies
    where schemaname = 'public' and tablename in ('threads', 'messages', 'documents', 'chunks')
  loop
    if not p.policyname = any(expected) then
      raise notice 'Dropping unexpected policy "%" on %.%', p.policyname, p.schemaname, p.tablename;
      execute format('drop policy %I on %I.%I', p.policyname, p.schemaname, p.tablename);
    end if;
  end loop;
end $$;

-- threads
drop policy if exists "threads_select_own" on public.threads;
create policy "threads_select_own" on public.threads
  for select using (user_id = auth.uid());
drop policy if exists "threads_insert_own" on public.threads;
create policy "threads_insert_own" on public.threads
  for insert with check (user_id = auth.uid());
drop policy if exists "threads_update_own" on public.threads;
create policy "threads_update_own" on public.threads
  for update using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists "threads_delete_own" on public.threads;
create policy "threads_delete_own" on public.threads
  for delete using (user_id = auth.uid());

-- messages (inserts must target a thread the user owns)
drop policy if exists "messages_select_own" on public.messages;
create policy "messages_select_own" on public.messages
  for select using (user_id = auth.uid());
drop policy if exists "messages_insert_own" on public.messages;
create policy "messages_insert_own" on public.messages
  for insert with check (
    user_id = auth.uid()
    and exists (select 1 from public.threads t where t.id = thread_id and t.user_id = auth.uid())
  );
drop policy if exists "messages_update_own" on public.messages;
create policy "messages_update_own" on public.messages
  for update using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists "messages_delete_own" on public.messages;
create policy "messages_delete_own" on public.messages
  for delete using (user_id = auth.uid());

-- documents
drop policy if exists "documents_select_own" on public.documents;
create policy "documents_select_own" on public.documents
  for select using (user_id = auth.uid());
drop policy if exists "documents_insert_own" on public.documents;
create policy "documents_insert_own" on public.documents
  for insert with check (user_id = auth.uid());
drop policy if exists "documents_update_own" on public.documents;
create policy "documents_update_own" on public.documents
  for update using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists "documents_delete_own" on public.documents;
create policy "documents_delete_own" on public.documents
  for delete using (user_id = auth.uid());

-- chunks (a chunk may only be attached to a document the user owns)
drop policy if exists "chunks_select_own" on public.chunks;
create policy "chunks_select_own" on public.chunks
  for select using (user_id = auth.uid());
drop policy if exists "chunks_insert_own" on public.chunks;
create policy "chunks_insert_own" on public.chunks
  for insert with check (
    user_id = auth.uid()
    and exists (select 1 from public.documents d where d.id = document_id and d.user_id = auth.uid())
  );
drop policy if exists "chunks_delete_own" on public.chunks;
create policy "chunks_delete_own" on public.chunks
  for delete using (user_id = auth.uid());

-- Check: rowsecurity must be true for all four, and only the 15 policies above listed.
select tablename, rowsecurity from pg_tables
where schemaname = 'public' and tablename in ('threads', 'messages', 'documents', 'chunks');
select tablename, policyname, cmd, permissive from pg_policies
where schemaname = 'public' and tablename in ('threads', 'messages', 'documents', 'chunks')
order by tablename, policyname;
