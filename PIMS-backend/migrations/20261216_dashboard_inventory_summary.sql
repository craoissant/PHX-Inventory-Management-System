BEGIN;

CREATE FUNCTION public.dashboard_inventory_summary()
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    WITH visible_assets AS (
        SELECT status, kit_id FROM public.assets
    ),
    active_kits AS (
        SELECT k.kit_id, k.is_general, t.team_code
        FROM public.kits k
        LEFT JOIN public.teams t ON t.team_id = k.team_id
        WHERE k.active = true
    ),
    status_totals AS (
        SELECT status, count(*) AS total FROM visible_assets GROUP BY status
    )
    SELECT jsonb_build_object(
        'total_assets', (SELECT count(*) FROM visible_assets),
        'status_counts', (SELECT COALESCE(jsonb_object_agg(status, total), '{}'::jsonb) FROM status_totals),
        'team_counts', (
            SELECT COALESCE(jsonb_object_agg(team_code, total), '{}'::jsonb)
            FROM (
                SELECT team_code, count(*) AS total
                FROM visible_assets JOIN active_kits USING (kit_id)
                WHERE team_code IS NOT NULL
                GROUP BY team_code
            ) counts
        ),
        'active_kits', (SELECT count(*) FROM active_kits),
        'general_kits', (SELECT count(*) FROM active_kits WHERE is_general),
        'individual_kits', (SELECT count(*) FROM active_kits WHERE NOT is_general)
    )
$$;

REVOKE ALL ON FUNCTION public.dashboard_inventory_summary() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.dashboard_inventory_summary() TO authenticated;

COMMIT;
