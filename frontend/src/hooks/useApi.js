import { useEffect, useRef, useState } from 'react'
import { api } from '../api'

// GET `path` (pass null to skip). `loading` is true until the response for the current path arrives.
// With `until`, keeps re-fetching every `intervalMs` until until(data) returns true.
export function useApi(path, { until, intervalMs = 1000 } = {}) {
  const [result, setResult] = useState({ path: null, data: null, error: null })
  const untilRef = useRef(until)

  useEffect(() => {
    untilRef.current = until
  })

  useEffect(() => {
    if (!path) return
    let cancelled = false
    let timer
    const load = () => {
      clearTimeout(timer)
      return api(path)
        .then((data) => {
          if (cancelled) return
          setResult({ path, data, error: null })
          if (untilRef.current && !untilRef.current(data)) timer = setTimeout(load, intervalMs)
        })
        .catch((error) => !cancelled && setResult({ path, data: null, error: error.message }))
    }
    load()
    // Anything that changes server state can fire `nexus:changed` to refresh every visible list.
    window.addEventListener('nexus:changed', load)
    return () => {
      cancelled = true
      clearTimeout(timer)
      window.removeEventListener('nexus:changed', load)
    }
  }, [path, intervalMs])

  const settled = !!path && result.path === path
  return {
    data: settled ? result.data : null,
    error: settled ? result.error : null,
    loading: !!path && !settled,
  }
}
