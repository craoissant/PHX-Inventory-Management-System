// Older databases can serve the same inventory view through the existing RLS-protected reads.
export async function loadDashboardInventory(supabase, signal) {
  const withSignal = (query) => signal ? query.abortSignal(signal) : query
  const summary = await withSignal(supabase.rpc('dashboard_inventory_summary'))
  if (summary.error?.code !== 'PGRST202') return summary

  const [assets, kits] = await Promise.all([
    withSignal(supabase.from('assets').select('status,kit_id').order('asset_code')),
    withSignal(supabase.from('kits').select('kit_id,is_general,team:teams!kits_team_id_fkey(team_code)')
      .eq('active', true).order('kit_code')),
  ])
  if (assets.error || kits.error) return { error: assets.error ?? kits.error }

  const inventory = assets.data ?? []
  const activeKits = kits.data ?? []
  const teamByKit = new Map(activeKits.map((kit) => [kit.kit_id, kit.team?.team_code]))
  const statusCounts = Object.create(null)
  const teamCounts = Object.create(null)

  for (const asset of inventory) {
    statusCounts[asset.status] = (statusCounts[asset.status] ?? 0) + 1
    const team = teamByKit.get(asset.kit_id)
    if (team) teamCounts[team] = (teamCounts[team] ?? 0) + 1
  }

  const generalKits = activeKits.filter((kit) => kit.is_general).length
  return {
    data: {
      total_assets: inventory.length,
      status_counts: statusCounts,
      team_counts: teamCounts,
      active_kits: activeKits.length,
      general_kits: generalKits,
      individual_kits: activeKits.length - generalKits,
    },
  }
}
