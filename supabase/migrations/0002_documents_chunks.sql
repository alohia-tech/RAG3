-- Module 2: documents + chunks (pgvector), storage bucket, match_chunks RPC

create extension if not exists vector with schema extensions;

create table public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  filename text not null,
  storage_path text not null,
  mime_type text,
  size_bytes bigint,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'completed', 'failed')),
  error text,
  chunk_count integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references public.documents(id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  chunk_index integer not null,
  content text not null,
  embedding extensions.vector(768) not null,
  created_at timestamptz not null default now()
);

create index documents_user_created_idx on public.documents (user_id, created_at desc);
create index chunks_document_idx on public.chunks (document_id);
create index chunks_embedding_idx on public.chunks
  using hnsw (embedding extensions.vector_cosine_ops);

alter table public.documents enable row level security;
alter table public.chunks enable row level security;

create policy "documents_select_own" on public.documents for select using (user_id = auth.uid());
create policy "documents_insert_own" on public.documents for insert with check (user_id = auth.uid());
create policy "documents_update_own" on public.documents
  for update using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "documents_delete_own" on public.documents for delete using (user_id = auth.uid());

create policy "chunks_select_own" on public.chunks for select using (user_id = auth.uid());
-- A chunk may only be attached to a document the user owns
create policy "chunks_insert_own" on public.chunks for insert with check (
  user_id = auth.uid()
  and exists (select 1 from public.documents d where d.id = document_id and d.user_id = auth.uid())
);
create policy "chunks_delete_own" on public.chunks for delete using (user_id = auth.uid());

-- Similarity search. SECURITY INVOKER (default) so the caller's RLS applies.
create or replace function public.match_chunks(
  query_embedding extensions.vector(768),
  match_count integer default 5,
  min_similarity double precision default 0.5
)
returns table (
  id uuid,
  document_id uuid,
  filename text,
  chunk_index integer,
  content text,
  similarity double precision
)
language sql
stable
set search_path = public, extensions
as $$
  select c.id, c.document_id, d.filename, c.chunk_index, c.content,
         1 - (c.embedding <=> query_embedding) as similarity
  from public.chunks c
  join public.documents d on d.id = c.document_id
  where 1 - (c.embedding <=> query_embedding) >= min_similarity
  order by c.embedding <=> query_embedding
  limit match_count;
$$;

-- Realtime status updates for the Documents page
alter publication supabase_realtime add table public.documents;

-- Private storage bucket; objects live under <user_id>/...
insert into storage.buckets (id, name, public)
values ('documents', 'documents', false)
on conflict (id) do nothing;

create policy "documents_bucket_select_own" on storage.objects for select to authenticated
  using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "documents_bucket_insert_own" on storage.objects for insert to authenticated
  with check (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "documents_bucket_delete_own" on storage.objects for delete to authenticated
  using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);
