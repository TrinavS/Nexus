import { useEffect, useState } from 'react'
import { api } from '../api'

// GET `path` (pass null to skip). `loading` is true until the response for the current path arrives.
export function useApi(path) {
  const [result, setResult] = useState({ path: null, data: null, error: null })

  useEffect(() => {
    if (!path) return
    let cancelled = false
    api(path)
      .then((data) => !cancelled && setResult({ path, data, error: null }))
      .catch((error) => !cancelled && setResult({ path, data: null, error: error.message }))
    return () => {
      cancelled = true
    }
  }, [path])

  const settled = !!path && result.path === path
  return {
    data: settled ? result.data : null,
    error: settled ? result.error : null,
    loading: !!path && !settled,
  }
}
