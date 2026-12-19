-- Module 3: record manager (content hashing, one record per filename, safe re-ingestion)

alter table public.documents
  add column content_hash text,
  add column revision integer not null default 0;

alter table public.chunks
  add column revision integer not null default 0;

-- One record per (user, filename). Fails loudly if you already have duplicate filenames.
create unique index documents_user_filename_uidx on public.documents (user_id, filename);
create index documents_user_hash_idx on public.documents (user_id, content_hash);

-- Search only sees chunks of the document's current revision, so a re-ingest can write the new
-- version invisibly and switch over atomically (one UPDATE of documents.revision).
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
  join public.documents d on d.id = c.document_id and c.revision = d.revision
  where 1 - (c.embedding <=> query_embedding) >= min_similarity
  order by c.embedding <=> query_embedding
  limit match_count;
$$;
