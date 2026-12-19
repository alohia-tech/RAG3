-- Module 4: document-level metadata columns and filtered match_chunks

-- Add metadata columns to documents
alter table documents
  add column if not exists document_type   text,
  add column if not exists topics          text[]  not null default '{}',
  add column if not exists doc_date        date,
  add column if not exists language        text,
  add column if not exists metadata        jsonb   not null default '{}',
  add column if not exists metadata_status text    not null default 'pending';

alter table documents
  add constraint documents_metadata_status_check
    check (metadata_status in ('pending','extracted','failed','skipped'));

-- Indexes for filter columns
create index if not exists documents_topics_gin    on documents using gin(topics);
create index if not exists documents_user_type     on documents(user_id, document_type);
create index if not exists documents_user_doc_date on documents(user_id, doc_date);

-- Drop the existing 3-argument match_chunks and replace with filtered version.
-- The new function keeps the same first 3 required params so existing callers continue to work.
drop function if exists public.match_chunks(
  extensions.vector(768), integer, double precision
);

create or replace function public.match_chunks(
  query_embedding      extensions.vector(768),
  match_count          integer          default 5,
  min_similarity       double precision default 0.5,
  filter_document_type text             default null,
  filter_topics        text[]           default null,
  filter_date_from     date             default null,
  filter_date_to       date             default null,
  filter_filename      text             default null
)
returns table (
  id          uuid,
  document_id uuid,
  filename    text,
  chunk_index integer,
  content     text,
  similarity  double precision
)
language sql
stable
set search_path = public, extensions
as $$
  select c.id, c.document_id, d.filename, c.chunk_index, c.content,
         1 - (c.embedding <=> query_embedding) as similarity
  from public.chunks c
  join public.documents d on d.id = c.document_id and c.revision = d.revision
  where
    1 - (c.embedding <=> query_embedding) >= min_similarity
    and (filter_document_type is null or d.document_type = filter_document_type)
    and (filter_topics        is null or d.topics && filter_topics)
    and (filter_date_from     is null or d.doc_date >= filter_date_from)
    and (filter_date_to       is null or d.doc_date <= filter_date_to)
    and (filter_filename      is null or d.filename ilike '%' || filter_filename || '%')
  order by c.embedding <=> query_embedding
  limit match_count;
$$;
