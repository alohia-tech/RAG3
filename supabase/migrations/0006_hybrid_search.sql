-- Module 6: Hybrid Search (BM25 keyword + vector) with RRF combination
-- Run in Supabase SQL Editor

-- 1. Add tsvector column for full-text search
alter table public.chunks
  add column if not exists content_ts tsvector
    generated always as (to_tsvector('english', content)) stored;

-- GIN index for fast keyword search
create index if not exists chunks_content_ts_gin
  on public.chunks using gin(content_ts);

-- 2. Drop old hybrid function if it exists (idempotent)
drop function if exists public.hybrid_search_chunks(
  vector, text, integer, float, text, text[], date, date, text
);

-- 3. Create hybrid_search_chunks RPC
-- Uses Reciprocal Rank Fusion: score = 1/(60 + rank) summed across both lists
-- Returns same columns as match_chunks plus rrf_score
create or replace function public.hybrid_search_chunks(
  query_embedding   vector,
  query_text        text,
  match_count       integer  default 10,
  min_similarity    float    default 0.0,   -- not used as hard filter; kept for API compat
  filter_document_type text  default null,
  filter_topics     text[]   default null,
  filter_date_from  date     default null,
  filter_date_to    date     default null,
  filter_filename   text     default null
)
returns table (
  id          uuid,
  document_id uuid,
  filename    text,
  chunk_index integer,
  content     text,
  similarity  double precision,
  rrf_score   double precision
)
language sql
stable
set search_path = public, extensions
as $$
  with base as (
    select c.id, c.document_id, d.filename, c.chunk_index, c.content,
           1 - (c.embedding <=> query_embedding)                 as similarity,
           c.embedding <=> query_embedding                       as vec_dist,
           ts_rank_cd(c.content_ts, websearch_to_tsquery('english', query_text)) as kw_rank
    from public.chunks c
    join public.documents d
      on d.id = c.document_id and c.revision = d.revision
    where
      (filter_document_type is null or d.document_type = filter_document_type)
      and (filter_topics     is null or d.topics && filter_topics)
      and (filter_date_from  is null or d.doc_date >= filter_date_from)
      and (filter_date_to    is null or d.doc_date <= filter_date_to)
      and (filter_filename   is null or d.filename ilike '%' || filter_filename || '%')
  ),
  vec_ranked as (
    select id,
           row_number() over (order by vec_dist)  as vec_rank
    from base
    order by vec_dist
    limit match_count * 2
  ),
  kw_ranked as (
    select id,
           row_number() over (order by kw_rank desc) as kw_rank
    from base
    where kw_rank > 0
    order by kw_rank desc
    limit match_count * 2
  ),
  rrf as (
    select
      coalesce(v.id, k.id)                                    as id,
      coalesce(1.0 / (60 + v.vec_rank), 0)
      + coalesce(1.0 / (60 + k.kw_rank), 0)                  as rrf_score
    from vec_ranked v
    full outer join kw_ranked k using (id)
  )
  select b.id, b.document_id, b.filename, b.chunk_index, b.content,
         b.similarity, r.rrf_score
  from rrf r
  join base b using (id)
  order by r.rrf_score desc
  limit match_count;
$$;
