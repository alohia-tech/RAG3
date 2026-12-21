-- RAG3 Database Index Verification Script
-- Run each section in Supabase SQL Editor to verify indexes are working

-- ============================================================
-- SECTION 1: CHECK IF INDEXES EXIST
-- ============================================================

-- View all indexes on chunks table (should be 11+)
SELECT
    indexname,
    indexdef
FROM pg_indexes
WHERE tablename = 'chunks'
ORDER BY indexname;

-- Expected output should show:
-- idx_chunks_document_id
-- idx_chunks_document_user
-- idx_chunks_embedding_vector  <-- THE MOST IMPORTANT ONE
-- (and 8 more)


-- ============================================================
-- SECTION 2: CHECK INDEX SIZES
-- ============================================================

-- See how much space indexes use (larger = more effective)
SELECT
    indexrelname as index_name,
    pg_size_pretty(pg_relation_size(indexrelid)) as index_size
FROM pg_stat_user_indexes
WHERE relname IN ('chunks', 'documents', 'messages', 'threads')
ORDER BY pg_relation_size(indexrelid) DESC;

-- Expected: idx_chunks_embedding_vector should be largest
-- Shows indexes are storing data efficiently


-- ============================================================
-- SECTION 3: CHECK INDEX USAGE STATISTICS
-- ============================================================

-- See how much each index is being used (high idx_scan = good!)
SELECT
    schemaname,
    tablename,
    indexname,
    idx_scan as "Number of Scans",
    idx_tup_read as "Tuples Read",
    idx_tup_fetch as "Tuples Returned",
    pg_size_pretty(pg_relation_size(indexrelid)) as "Index Size"
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
ORDER BY idx_scan DESC;

-- Expected:
-- idx_chunks_embedding_vector: idx_scan > 100 (heavily used)
-- idx_chunks_document_id: idx_scan > 50
-- idx_documents_user_id: idx_scan > 50
-- If idx_scan = 0: Index not being used yet (normal after first creation)


-- ============================================================
-- SECTION 4: TEST VECTOR SEARCH PERFORMANCE
-- ============================================================

-- Before: This should be SLOW without index
-- After: This should be VERY FAST with index (< 100ms)

EXPLAIN ANALYZE
SELECT
    id,
    document_id,
    content,
    1 - (embedding <=> '[0.1, 0.2, 0.3, ... truncated for brevity]'::vector) as similarity
FROM chunks
WHERE document_id IN (SELECT id FROM documents WHERE user_id = 'YOUR_USER_ID')
ORDER BY embedding <=> '[0.1, 0.2, 0.3, ... truncated for brevity]'::vector
LIMIT 5;

-- Look for:
-- Plan Type: "Index Scan using idx_chunks_embedding_vector" ✓ GOOD
-- Plan Type: "Seq Scan" ✗ BAD (index not being used)
-- Execution time: < 100ms ✓ GOOD
-- Execution time: > 1000ms ✗ BAD (needs investigation)


-- ============================================================
-- SECTION 5: VERIFY FOREIGN KEY INDEXES
-- ============================================================

-- Check that join indexes exist
SELECT
    tablename,
    indexname
FROM pg_indexes
WHERE tablename IN ('chunks', 'documents', 'messages', 'threads')
AND indexname LIKE '%user%' OR indexname LIKE '%document%' OR indexname LIKE '%thread%'
ORDER BY tablename, indexname;

-- Expected: At least 8 indexes for foreign keys


-- ============================================================
-- SECTION 6: QUICK PERFORMANCE CHECK
-- ============================================================

-- Get current document count
SELECT COUNT(*) as "Total Documents" FROM documents;

-- Get current chunk count
SELECT COUNT(*) as "Total Chunks" FROM chunks;

-- Get total embedding data size
SELECT
    pg_size_pretty(SUM(pg_column_size(embedding))) as "Embedding Data Size"
FROM chunks;

-- Get index efficiency
SELECT
    'Vector Index' as index_type,
    idx_scan as times_used,
    idx_tup_read as tuples_examined,
    idx_tup_fetch as tuples_returned,
    CASE
        WHEN idx_tup_read > 0 THEN ROUND(100.0 * idx_tup_fetch / idx_tup_read, 2)
        ELSE 0
    END as efficiency_percent
FROM pg_stat_user_indexes
WHERE indexname = 'idx_chunks_embedding_vector';

-- Expected:
-- times_used: > 100 (after some searches)
-- efficiency_percent: 80-100% (very efficient)


-- ============================================================
-- SECTION 7: CHECK ALL TABLE INDEXES AT ONCE
-- ============================================================

-- Comprehensive index status
WITH index_stats AS (
    SELECT
        schemaname,
        tablename,
        indexname,
        idx_scan,
        idx_tup_read,
        idx_tup_fetch,
        pg_relation_size(indexrelid) as index_bytes
    FROM pg_stat_user_indexes
    WHERE schemaname = 'public'
)
SELECT
    tablename,
    COUNT(*) as total_indexes,
    SUM(idx_scan) as total_scans,
    SUM(index_bytes) / 1024 / 1024 as total_size_mb,
    ROUND(100.0 * SUM(CASE WHEN idx_scan > 0 THEN 1 ELSE 0 END) / COUNT(*), 1) as percent_active
FROM index_stats
GROUP BY tablename
ORDER BY total_scans DESC;

-- Expected output shows:
-- chunks: 4-5 indexes, heavily scanned
-- documents: 3-4 indexes, scanned regularly
-- messages: 2-3 indexes, scanned regularly
-- threads: 2 indexes, scanned regularly


-- ============================================================
-- SECTION 8: REAL-WORLD PERFORMANCE TEST
-- ============================================================

-- Test actual search query you use in RAG
-- Replace 'YOUR_USER_ID' with actual user ID

EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT
    c.id,
    c.document_id,
    c.content,
    d.filename,
    1 - (c.embedding <=> '[0.1, 0.2, ... your_query_vector]'::vector) as similarity
FROM chunks c
JOIN documents d ON c.document_id = d.id
WHERE d.user_id = 'YOUR_USER_ID'
ORDER BY c.embedding <=> '[0.1, 0.2, ... your_query_vector]'::vector
LIMIT 5;

-- Look for in JSON output:
-- "Node Type": "Index Scan using idx_chunks_embedding_vector" ✓ GOOD
-- "Total Cost": < 10 ✓ GOOD
-- "Actual Total Time": < 100 ✓ GOOD (in milliseconds)


-- ============================================================
-- INTERPRETATION GUIDE
-- ============================================================

/*
GOOD SIGNS (Indexes Working):
✓ idx_chunks_embedding_vector exists
✓ EXPLAIN ANALYZE shows "Index Scan" (not "Seq Scan")
✓ Execution time < 100ms
✓ idx_scan count is growing (100+, 1000+)
✓ Index size is 10MB+

BAD SIGNS (Indexes Not Working):
✗ EXPLAIN ANALYZE shows "Seq Scan" (sequential scan)
✗ Execution time > 1000ms
✗ idx_scan = 0 (not being used)
✗ Index size < 1MB

IF INDEXES NOT WORKING:
1. Run VACUUM ANALYZE on chunks table
2. Run REINDEX on idx_chunks_embedding_vector
3. Check if pgvector extension is enabled:
   CREATE EXTENSION IF NOT EXISTS vector;
*/


-- ============================================================
-- SECTION 9: TROUBLESHOOTING - CHECK EXTENSIONS
-- ============================================================

-- Verify pgvector extension is installed
SELECT
    extname,
    extversion
FROM pg_extension
WHERE extname = 'vector';

-- If nothing returned, enable it:
-- CREATE EXTENSION IF NOT EXISTS vector;


-- ============================================================
-- SECTION 10: MAINTENANCE
-- ============================================================

-- Optimize table (run if indexes seem slow)
VACUUM ANALYZE chunks;
VACUUM ANALYZE documents;
VACUUM ANALYZE messages;
VACUUM ANALYZE threads;

-- If index is still slow, rebuild it:
-- REINDEX INDEX idx_chunks_embedding_vector;
