const BASE = import.meta.env.VITE_API_URL || ''

let getToken = () => null
// The auth provider registers where the current access token comes from; every request then carries it.
export function setTokenProvider(fn) {
  getToken = fn
}

export async function api(path, options = {}) {
  const token = getToken()
  const res = await fetch(BASE + path, {
    cache: 'no-store',          // API answers are live data; never reuse a cached answer (or a cached redirect)
    ...options,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(options.headers || {}) },
  })
  const body = await res.json().catch(() => ({}))
  if (res.status === 401 && token) window.dispatchEvent(new Event('nexus:signed-out'))   // only a rejected session counts as signed out
  if (!res.ok) {
    const err = new Error(body.error || `Request failed (${res.status})`)
    err.body = body   // callers can read extra detail, such as the current version sent with a 409
    throw err
  }
  return body
}
