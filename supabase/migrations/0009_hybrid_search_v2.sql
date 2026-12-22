-- Module 6 rebuild (plan 6): hybrid search v2. Supersedes 0006.
--   * keyword arm ORs the query's words (0006 ANDed them, so natural questions rarely matched)
--   * keyword arm filters with @@ (uses the GIN index) instead of scoring every chunk
--   * min_similarity is enforced on the vector arm (keyword hits are kept regardless:
--     an exact term match is the point of the hybrid)
--   * use_vector / use_keyword switches, used by evals/retrieval_check.py to measure each arm
--   * returns per-arm ranks and scores for debugging
-- SECURITY INVOKER (default): the caller's RLS on chunks/documents applies.
-- Run in the Supabase SQL editor. Safe to re-run.

drop function if exists public.hybrid_search_chunks(
  extensions.vector, text, integer, double precision, text, text[], date, date, text
);
drop function if exists public.hybrid_search_chunks(
  extensions.vector, text, integer, double precision, text, text[], date, date, text,
  boolean, boolean, integer
);

create function public.hybrid_search_chunks(
  query_embedding      extensions.vector,
  query_text           text,
  match_count          integer          default 10,
  min_similarity       double precision default 0.0,
  filter_document_type text             default null,
  filter_topics        text[]           default null,
  filter_date_from     date             default null,
  filter_date_to       date             default null,
  filter_filename      text             default null,
  use_vector           boolean          default true,
  use_keyword          boolean          default true,
  rrf_k                integer          default 60
)
returns table (
  id          uuid,
  document_id uuid,
  filename    text,
  chunk_index integer,
  content     text,
  similarity  double precision,
  kw_score    double precision,
  vec_rank    bigint,
  kw_rank     bigint,
  rrf_score   double precision
)
language sql
stable
set search_path = public, extensions
as $$
  with
  -- plainto_tsquery gives 'a' & 'b' & 'c'; OR the lexemes instead. NULL when the query is
  -- only stopwords/punctuation, which switches the keyword arm off for that query.
  q as (
    select nullif(replace(plainto_tsquery('english', query_text)::text, ' & ', ' | '), '')::tsquery as tsq
  ),
  docs as (
    select d.id, d.filename, d.revision
    from public.documents d
    where (filter_document_type is null or d.document_type = filter_document_type)
      and (filter_topics     is null or d.topics && filter_topics)
      and (filter_date_from  is null or d.doc_date >= filter_date_from)
      and (filter_date_to    is null or d.doc_date <= filter_date_to)
      and (filter_filename   is null or d.filename ilike '%' || filter_filename || '%')
  ),
  -- Exact ordered scan over the filtered documents' current chunks. Correct under RLS
  -- (an HNSW post-filter can return too few rows when other users' chunks are nearer);
  -- fine at this project's scale.
  vec as (
    select c.id,
           1 - (c.embedding <=> query_embedding) as similarity,
           row_number() over (order by c.embedding <=> query_embedding) as vec_rank
    from public.chunks c
    join docs d on d.id = c.document_id and c.revision = d.revision
    where use_vector
      and 1 - (c.embedding <=> query_embedding) >= min_similarity
    order by c.embedding <=> query_embedding
    limit match_count * 2
  ),
  kw as (
    select c.id,
           ts_rank_cd(c.content_ts, q.tsq)::double precision as kw_score,
           row_number() over (order by ts_rank_cd(c.content_ts, q.tsq) desc) as kw_rank
    from public.chunks c
    join docs d on d.id = c.document_id and c.revision = d.revision
    cross join q
    where use_keyword
      and q.tsq is not null
      and c.content_ts @@ q.tsq
    order by 2 desc
    limit match_count * 2
  ),
  fused as (
    select coalesce(v.id, k.id) as id, v.similarity, k.kw_score, v.vec_rank, k.kw_rank,
           coalesce(1.0 / (rrf_k + v.vec_rank), 0)
           + coalesce(1.0 / (rrf_k + k.kw_rank), 0) as rrf_score
    from vec v
    full outer join kw k on k.id = v.id
  )
  select c.id, c.document_id, d.filename, c.chunk_index, c.content,
         -- keyword-only hits still report their real cosine similarity
         coalesce(f.similarity, 1 - (c.embedding <=> query_embedding))::double precision,
         f.kw_score, f.vec_rank, f.kw_rank, f.rrf_score::double precision
  from fused f
  join public.chunks c on c.id = f.id
  join docs d on d.id = c.document_id
  order by f.rrf_score desc, f.vec_rank nulls last
  limit match_count;
$$;

grant execute on function public.hybrid_search_chunks(
  extensions.vector, text, integer, double precision, text, text[], date, date, text,
  boolean, boolean, integer
) to authenticated;
