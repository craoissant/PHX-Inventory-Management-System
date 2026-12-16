import { useQuery } from '@tanstack/react-query'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from './api'

export function useApiQuery(path, options = {}) {
  const { user, scope } = useAuth()
  const { enabled = true, ...settings } = options
  return useQuery({
    ...settings,
    queryKey: [scope, path],
    queryFn: ({ signal }) => apiFetch(path, { signal }),
    enabled: Boolean(user) && enabled,
  })
}
