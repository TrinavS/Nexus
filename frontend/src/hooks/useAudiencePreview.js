import { useEffect, useState } from 'react'
import { api } from '../api'

// Live recipient count for an audience. Debounced so typing in the owner box doesn't fire a request per keystroke.
export function useAudiencePreview(audience) {
  const [result, setResult] = useState({ key: null, data: null })
  const key = JSON.stringify(audience)
  useEffect(() => {
    let live = true
    const timer = setTimeout(() => {
      api('/api/marketing/audience/preview', { method: 'POST', body: JSON.stringify({ audience: JSON.parse(key) }) })
        .then((data) => live && setResult({ key, data }))
        .catch(() => live && setResult({ key, data: null }))
    }, 250)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [key])
  return result.key === key ? result.data : null
}
