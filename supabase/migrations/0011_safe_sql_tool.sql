-- Module 7 (plan 7): safe Text-to-SQL. Replaces run_user_query from 0007.
--
-- 0007 ran any statement starting with "select" and relied on RLS alone, so with RLS off
-- (see 0010) `select * from chunks` returned every user's data, and any logged-in user could
-- call the RPC directly. Its "limit 50" also capped the single aggregate row, not the rows.
--
-- Layers, independent of RLS:
--   1. text checks: one SELECT/WITH statement; no comments, quoted identifiers, schema-qualified
--      names, pg_* / config / dblink / large-object / xml functions, or write keywords
--   2. EXPLAIN check: every relation the planner touches must be public.documents
--   3. `documents` is shadowed by a CTE holding only the caller's rows and safe columns
--   4. 3 s statement timeout, read-only transaction, at most 50 rows returned
-- RLS (0010) stays the base layer. Run in the Supabase SQL editor. Safe to re-run.

create or replace function public.run_user_query(sql text)
returns jsonb
language plpgsql
security invoker
set search_path = public
as $$
declare
  q       text := regexp_replace(btrim(coalesce(sql, '')), ';\s*$', '');
  scan    text;
  shadow  text := 'with documents as (select id, filename, status, chunk_count, size_bytes, '
                  'document_type, topics, doc_date, language, metadata_status, created_at, updated_at '
                  'from public.documents where user_id = auth.uid()) ';
  plan    jsonb;
  bad_rel text;
  result  jsonb;
begin
  if auth.uid() is null then
    raise exception 'Not signed in';
  end if;

  -- string literals cannot hide keywords from the checks below
  scan := lower(regexp_replace(q, '''([^'']|'''')*''', '''''', 'g'));

  if position(';' in scan) > 0 then
    raise exception 'Only one statement is allowed';
  end if;
  if scan !~ '^\s*(select|with)\M' then
    raise exception 'Only SELECT statements are allowed';
  end if;
  if scan ~ '(--|/\*|")' then
    raise exception 'Comments and quoted identifiers are not allowed';
  end if;
  if scan ~ '\m(insert|update|delete|merge|drop|truncate|alter|create|grant|revoke|execute|copy|call|do|into|lock|set|reset|listen|notify|vacuum|analyze|comment|prepare|refresh|security)\M' then
    raise exception 'Disallowed keyword in query';
  end if;
  if scan ~ '\m(public|auth|storage|extensions|pg_catalog|information_schema|realtime|vault|graphql|graphql_public|net|cron|pgsodium|supabase_functions|supabase_migrations)\s*\.' then
    raise exception 'Schema-qualified names are not allowed; query the documents table directly';
  end if;
  if scan ~ '\mpg_\w*' or scan ~ '\m(set_config|current_setting|dblink\w*|lo_\w+|\w*_to_xml\w*|query_to_\w+|txid_\w+|version)\s*\(' then
    raise exception 'Disallowed function in query';
  end if;

  perform set_config('statement_timeout', '3000', true);
  begin
    perform set_config('transaction_read_only', 'on', true);
  exception when others then
    null;  -- the text and EXPLAIN checks still reject writes
  end;

  -- Every relation the planner reads must be the documents table
  execute 'explain (format json) ' || shadow || 'select * from (' || q || ') q' into plan;
  select r into bad_rel
  from (select jsonb_path_query(plan, '$.**."Relation Name"') #>> '{}' as r) x
  where r <> 'documents'
  limit 1;
  if bad_rel is not null then
    raise exception 'Only the documents table can be queried (found %)', bad_rel;
  end if;

  execute shadow || 'select jsonb_agg(row_to_json(t)) from (select * from (' || q || ') q limit 50) t'
    into result;
  return coalesce(result, '[]'::jsonb);
end;
$$;

revoke execute on function public.run_user_query(text) from public, anon;
grant execute on function public.run_user_query(text) to authenticated;
