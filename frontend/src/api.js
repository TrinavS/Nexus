const BASE = import.meta.env.VITE_API_URL || ''

export async function api(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(body.error || `Request failed (${res.status})`)
    err.body = body   // callers can read extra detail, such as the current version sent with a 409
    throw err
  }
  return body
}
