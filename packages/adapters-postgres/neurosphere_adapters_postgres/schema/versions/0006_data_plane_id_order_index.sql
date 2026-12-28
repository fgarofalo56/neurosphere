-- 0006_data_plane_id_order_index.sql: written by hand (PRP-90).
--   Indexes only: no table changes shape. The ledger and the aggregates are paged by id in
--   code point order, which the primary key (database collation) cannot serve.
-- Append-only. Never edit a published migration; add the next one.

CREATE INDEX "cost_ledger_id_idx" ON "cost_ledger" ("customer_id", "id" COLLATE "C");
CREATE INDEX "aggregates_id_idx" ON "aggregates" ("customer_id", "id" COLLATE "C");
