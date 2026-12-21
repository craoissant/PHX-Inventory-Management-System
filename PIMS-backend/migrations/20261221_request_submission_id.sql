BEGIN;

ALTER TABLE public.requests ADD COLUMN submission_id uuid;
CREATE UNIQUE INDEX requests_requester_submission_id_key
    ON public.requests (requested_by, submission_id)
    WHERE submission_id IS NOT NULL;

COMMIT;
