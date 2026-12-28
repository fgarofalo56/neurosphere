-- 0005_outbox_order_index.sql: written by hand (PRP-90).
--   An index only: no table changes shape. The outbox is read per customer in (ts, id) order,
--   where ts is the database clock at insert, kept in the document under ns_ts.
-- Append-only. Never edit a published migration; add the next one.

CREATE INDEX "outbox_ts_idx" ON "outbox" ("customer_id", (("doc" ->> 'ns_ts')::bigint), "id" COLLATE "C");
