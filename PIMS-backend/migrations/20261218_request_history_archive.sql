BEGIN;

CREATE TABLE public.request_history_archive (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    archived_before timestamptz NOT NULL
);

ALTER TABLE public.request_history_archive ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.request_history_archive FROM PUBLIC, anon, authenticated;

-- The cutoff affects the history view only. Existing requests remain intact.
INSERT INTO public.request_history_archive (archived_before) VALUES (statement_timestamp());

COMMIT;
