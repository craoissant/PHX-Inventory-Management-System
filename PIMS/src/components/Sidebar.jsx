
import { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { canReviewRequests, hasRequestCheckout } from '../lib/requestReview'
import { apiFetch } from '../lib/api'

const sections = [
  {
    label: 'OVERVIEW',
    items: [
      { label: 'Dashboard', path: '/dashboard', end: true },
    ],
  },
  {
    label: 'INVENTORY',
    items: [
      { label: 'Assets', path: '/assets' },
      { label: 'Kits', path: '/kits' },
    ],
  },
  {
    label: 'OPERATIONS',
    items: [
      { label: 'Check Out', path: '/checkout' },
    ],
  },
  {
    label: 'ADMINISTRATION',
    items: [
      { label: 'People', path: '/people' },
    ],
  },
]

function Sidebar() {
  const { pimsUser } = useAuth()
  const { pathname } = useLocation()
  const personId = pimsUser?.person_id
  const reviewer = canReviewRequests(pimsUser)
  const [checkoutPersonId, setCheckoutPersonId] = useState(null)

  useEffect(() => {
    if (!personId || reviewer) return
    let active = true
    async function checkAccess() {
      try {
        const requests = await apiFetch('/api/requests')
        if (active) {
          setCheckoutPersonId(requests.some((request) => hasRequestCheckout(request, personId)) ? personId : null)
        }
      } catch {
        // Keep the last known result during a connectivity interruption.
      }
    }

    checkAccess()
    const timer = window.setInterval(checkAccess, 60000)
    window.addEventListener('focus', checkAccess)
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('focus', checkAccess)
    }
  }, [pathname, personId, reviewer])

  const showCheckout = reviewer || (personId && checkoutPersonId === personId)

  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <div className="sidebar-logo">
          <img src="/phx.png" alt="PHX Logo" />
        </div>
      </div>

      <div className="sidebar-system-name">
        <strong>PHX Inventory Management System</strong>
      </div>

      <nav className="sidebar-nav">
        <NavLink to="/requests" className="sidebar-primary-link">
          Requests
        </NavLink>
        {canReviewRequests(pimsUser) && (
          <NavLink to="/approvals" className="sidebar-primary-link">
            Approvals
          </NavLink>
        )}
        {sections.filter((section) => section.label !== 'OPERATIONS' || showCheckout).map((section) => (
          <div className="sidebar-section" key={section.label}>
            <div className="sidebar-section-label">
              {section.label}
            </div>

            {section.items.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.end}
                className={({ isActive }) =>
                  isActive ? 'active' : undefined
                }
              >
                {item.label}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>

      <div className="sidebar-footer">
        <span className="sidebar-footer-label">
          PHX INVENTORY
        </span>
        <span className="sidebar-footer-version">
          Version 1.0
        </span>
      </div>
    </aside>
  )
}

export default Sidebar
