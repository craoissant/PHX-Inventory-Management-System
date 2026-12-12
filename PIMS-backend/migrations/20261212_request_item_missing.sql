BEGIN;
ALTER TABLE public.request_items
    DROP CONSTRAINT request_items_item_status_check,
    ADD CONSTRAINT request_items_item_status_check
        CHECK (item_status IN ('REQUESTED', 'TAKEN', 'RETURNED', 'VERIFIED', 'MISSING'));
COMMIT;
