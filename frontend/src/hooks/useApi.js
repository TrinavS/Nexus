import { useEffect, useRef, useState } from 'react'
import { api } from '../api'

// Every request goes to a database that may be a network trip away, so the hook is careful with it:
//  - Components asking for the same path at the same moment share ONE request (the sidebar, top bar and page all want /api/dashboard/stats).
//  - A write anywhere fires `nexus:changed`; that starts a new "epoch", so nothing fetched before the write is ever reused afterwards.
//  - Passive refreshing (`until: () => false`) is no more often than every PASSIVE_MIN_MS, and pauses while the tab is hidden.
//    Fast polling (a task that is still running) is left alone.
const PASSIVE_MIN_MS = 20000
const SHARE_MS = 2000

let epoch = 0
const shared = new Map() // `${epoch}:${path}` -> { promise, at }

function fetchShared(path) {
  const key = epoch + ':' + path
  const hit = shared.get(key)
  if (hit && Date.now() - hit.at < SHARE_MS) return hit.promise
  const promise = api(path)
  shared.set(key, { promise, at: Date.now() })
  promise.catch(() => {}).finally(() => setTimeout(() => shared.get(key)?.promise === promise && shared.delete(key), SHARE_MS))
  return promise
}

if (typeof window !== 'undefined') window.addEventListener('nexus:changed', () => { epoch += 1 }, true) // capture phase: runs before any component's own listener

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
    // A slow interval means "keep this fresh in the background"; a fast one means "watch something that is changing right now".
    const wait = intervalMs >= 2000 ? Math.max(intervalMs, PASSIVE_MIN_MS) : intervalMs
    const schedule = () => {
      clearTimeout(timer)
      timer = setTimeout(load, wait)
    }
    const load = () => {
      clearTimeout(timer)
      if (cancelled) return undefined
      if (document.hidden) {
        schedule() // not looking at the page: check again later without fetching
        return undefined
      }
      return fetchShared(path)
        .then((data) => {
          if (cancelled) return
          setResult({ path, data, error: null })
          if (untilRef.current && !untilRef.current(data)) schedule()
        })
        .catch((error) => !cancelled && setResult({ path, data: null, error: error.message }))
    }
    load()
    const onVisible = () => !document.hidden && load()
    // Anything that changes server state can fire `nexus:changed` to refresh every visible list.
    window.addEventListener('nexus:changed', load)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearTimeout(timer)
      window.removeEventListener('nexus:changed', load)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [path, intervalMs])

  const settled = !!path && result.path === path
  return {
    data: settled ? result.data : null,
    error: settled ? result.error : null,
    loading: !!path && !settled,
  }
}
