-- Temporarily disable RLS for testing
-- Run this in your Supabase SQL editor

ALTER TABLE public.documents DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.chunks DISABLE ROW LEVEL SECURITY;

-- Verify RLS is disabled:
SELECT schemaname, tablename, rowsecurity
FROM pg_tables
WHERE tablename IN ('documents', 'chunks');
