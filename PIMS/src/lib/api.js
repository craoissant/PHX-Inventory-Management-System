
import { supabase } from './supabase'
import { invalidateAfterWrite } from './queryClient'

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

export async function apiFetch(path, { accessToken, ...options } = {}) {
  const token = accessToken ?? (await supabase.auth.getSession()).data.session?.access_token
  const headers = new Headers(options.headers)

  if (token) headers.set('Authorization', `Bearer ${token}`)
  options.signal?.throwIfAborted()

  const url = `${API_BASE_URL}${path}`

  let response

  try {
    response = await fetch(url, {
      ...options,
      headers,
    })
  } catch (error) {
    if (options.signal?.aborted) throw error
    console.error('Network error:', {
      url,
      message: error.message,
      error,
    })
    throw error
  }

  if (!response.ok) {
    const errorBody = await response.text()

    console.error('API error:', {
      url,
      status: response.status,
      body: errorBody,
    })

    const error = new Error(`API request failed (${response.status}): ${errorBody}`)
    error.status = response.status
    try {
      error.detail = JSON.parse(errorBody)?.detail
    } catch {
      // A proxy may return a non-JSON error response.
    }
    throw error
  }

  const method = options.method?.toUpperCase() ?? 'GET'
  if (method !== 'GET' && method !== 'HEAD') invalidateAfterWrite(path)
  return response.json()
}
