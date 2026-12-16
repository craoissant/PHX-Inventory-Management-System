-- Run outside a transaction. Rollback: DROP INDEX CONCURRENTLY public.idx_asset_movements_asset_created_id;
CREATE INDEX CONCURRENTLY idx_asset_movements_asset_created_id
    ON public.asset_movements (asset_id, created_at DESC, movement_id DESC);
