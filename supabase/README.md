# Supabase Migrations

Database schema and migrations are stored here.

## Setup

1. Create a Supabase project at https://supabase.com
2. Get your project URL and anon key from Project Settings > API
3. Run migrations in Supabase SQL editor or via CLI

## Migrations

Migrations are numbered by module:

- `0001_threads_messages.sql` — Module 1: Auth, threads, messages
- `0002_documents_chunks_embeddings.sql` — Module 2: Document ingestion, pgvector
- `0003_record_manager.sql` — Module 3: Content hashing, deduplication
- `0004_...` — (placeholder)
- `0005_document_metadata.sql` — Module 4: Metadata extraction, filtering
- `0006_hybrid_search.sql` — Module 6: BM25 + vector hybrid search
- More as modules are built...

## Running Migrations

### In Supabase SQL Editor (easiest for learning)
1. Open your project in Supabase dashboard
2. Go to SQL Editor
3. Click "New Query"
4. Copy-paste the migration SQL
5. Click "Run"

### Via CLI (production-like)
```bash
supabase db push
```

## RLS Policy Template

All tables must have Row-Level Security:

```sql
-- Enable RLS on table
ALTER TABLE your_table ENABLE ROW LEVEL SECURITY;

-- Users see only their own data
CREATE POLICY "Users can view own data"
  ON your_table
  FOR SELECT
  USING (auth.uid() = user_id);

-- Users can insert their own records
CREATE POLICY "Users can insert own data"
  ON your_table
  FOR INSERT
  WITH CHECK (auth.uid() = user_id);

-- Users can update their own records
CREATE POLICY "Users can update own data"
  ON your_table
  FOR UPDATE
  USING (auth.uid() = user_id);

-- Users can delete their own records
CREATE POLICY "Users can delete own data"
  ON your_table
  FOR DELETE
  USING (auth.uid() = user_id);
```
