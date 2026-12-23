import './WorkflowAssetGrid.css'

export function WorkflowSelection({ children, onSelectAll, onClear, selectDisabled, clearDisabled, selectLabel = 'Select all' }) {
  return (
    <div className="workflow-selection">
      <div>{children}</div>
      <div className="workflow-selection-buttons">
        <button type="button" className="workflow-select-all" onClick={onSelectAll} disabled={selectDisabled}>
          {selectLabel}
        </button>
        <button type="button" onClick={onClear} disabled={clearDisabled}>Clear selection</button>
      </div>
    </div>
  )
}

export default function WorkflowAssetGrid({ assets, renderAsset }) {
  const groups = new Map()
  for (const asset of assets) {
    const managerId = asset.responsible_person_id ?? null
    if (!groups.has(managerId)) {
      groups.set(managerId, {
        name: asset.responsible_person_name || (managerId ? 'Unknown manager' : 'General / unassigned'),
        assets: [],
      })
    }
    groups.get(managerId).assets.push(asset)
  }

  return (
    <div className="workflow-asset-groups">
      {[...groups].map(([managerId, group]) => (
        <section key={managerId ?? 'unassigned'} className="workflow-asset-group" aria-label={group.name}>
          <div className="workflow-group-heading">
            <strong>{group.name}</strong>
            <span>{group.assets.length} {group.assets.length === 1 ? 'asset' : 'assets'}</span>
          </div>
          <div className="workflow-asset-grid">{group.assets.map(renderAsset)}</div>
        </section>
      ))}
    </div>
  )
}
