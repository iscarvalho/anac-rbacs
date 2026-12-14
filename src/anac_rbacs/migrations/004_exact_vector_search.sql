-- Semantic search compares the question with every vector instead of using the HNSW index.
--
-- HNSW is approximate: once the planner chose it (after the table's statistics were updated),
-- the retrieval eval dropped from MRR 0.94 to 0.93, missing an answer that exact search ranks
-- fourth. At 8,581 vectors an exact scan costs about 13 ms more per query, and its results do
-- not depend on the query plan. An approximate index pays off at hundreds of thousands of rows.
DROP INDEX IF EXISTS provisions_embedding_idx;
