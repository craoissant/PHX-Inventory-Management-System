import { Fragment, createContext, useContext, useEffect, useState } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { supabase } from '../lib/supabase'
import { apiFetch } from '../lib/api'
import { queryClient } from '../lib/queryClient'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let personId
    let profileScope
    let previousToken
    let controller

    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      const nextPersonId = nextSession?.user?.id
      const nextToken = nextSession?.access_token

      if (personId !== nextPersonId || !nextSession) {
        queryClient.clear()
        setProfile(null)
        setLoading(Boolean(nextSession))
        personId = nextPersonId
        profileScope = undefined
      }
      setSession(nextSession)
      if (!nextSession) {
        controller?.abort()
        previousToken = undefined
        return
      }
      if (nextToken === previousToken) return

      previousToken = nextToken
      controller?.abort()
      controller = new AbortController()
      const { signal } = controller

      // Supply this session's token. Calling getSession inside the event can wait on the auth lock.
      apiFetch('/api/auth/me', { accessToken: nextToken, signal }).then((data) => {
        if (signal.aborted) return
        const nextScope = [data.person_id, data.system_role, data.team_id].join(':')
        if (profileScope && profileScope !== nextScope) queryClient.clear()
        profileScope = nextScope
        setProfile({
          userId: nextPersonId,
          data,
        })
      }).catch((error) => {
        if (!signal.aborted) {
          queryClient.clear()
          setProfile(null)
          console.error('Unable to load the authenticated profile:', error)
        }
      }).finally(() => {
        if (!signal.aborted) setLoading(false)
      })
    })

    return () => {
      controller?.abort()
      subscription.unsubscribe()
    }
  }, [])

  const user = session?.user ?? null
  const pimsUser = profile?.userId === user?.id ? profile?.data ?? null : null
  const scope = [user?.id, pimsUser?.person_id, pimsUser?.system_role, pimsUser?.team_id].join(':')

  return (
    <AuthContext.Provider value={{ session, user, pimsUser, loading, scope }}>
      <QueryClientProvider client={queryClient}>
        <Fragment key={scope}>{children}</Fragment>
      </QueryClientProvider>
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
