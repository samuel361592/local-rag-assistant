-- 整合測試專用資料庫 rag_test：測試會清空資料表，絕不可指向 rag。
-- 新建立的 volume 會自動執行；已存在的 volume 請手動執行一次：
--   docker compose exec db psql -U rag -d rag -f /docker-entrypoint-initdb.d/002_create_test_database.sql

CREATE DATABASE rag_test;
\connect rag_test
\i /docker-entrypoint-initdb.d/001_schema.sql
