-- Module 7: Text-to-SQL — secure RPC for user-scoped SELECT queries
-- Run in Supabase SQL Editor

-- SECURITY INVOKER: runs as the calling user, so RLS on documents applies automatically.
-- No manual user_id filter needed — the user can only see their own rows.
create or replace function public.run_user_query(sql text)
returns jsonb
language plpgsql
-- security invoker is the default; stated explicitly for clarity
set search_path = public
as $$
declare
  result jsonb;
  normalised text := lower(trim(sql));
begin
  -- Reject anything that isn't a plain SELECT
  if not (normalised like 'select%') then
    raise exception 'Only SELECT statements are allowed';
  end if;
  if normalised ~ '\y(insert|update|delete|drop|truncate|alter|create|grant|revoke|execute|copy|do)\y' then
    raise exception 'Disallowed keyword in query';
  end if;

  -- RLS on the documents table scopes results to the calling user automatically.
  execute format(
    'select jsonb_agg(row_to_json(t)) from (%s) t limit 50',
    sql
  ) into result;

  return coalesce(result, '[]'::jsonb);
end;
$$;

-- Revoke direct execute from anon; authenticated users call via PostgREST
revoke execute on function public.run_user_query(text) from anon;
grant execute on function public.run_user_query(text) to authenticated;
