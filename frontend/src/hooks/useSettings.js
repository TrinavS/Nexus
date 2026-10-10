import { useApi } from './useApi'

// Workspace settings from the backend (name, approval limits, estimates).
export function useSettings() {
  const { data } = useApi('/api/settings')
  return data
}
