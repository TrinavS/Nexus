import { useApi } from './useApi'

// The signed-in person (fixed until login exists).
export function useMe() {
  const { data } = useApi('/api/me')
  return data ?? { name: '', initials: '', role: '' }
}
