import { createContext, useContext } from 'react'

export const DrawerContext = createContext({ openTask: () => {}, close: () => {} })

export function useDrawer() {
  return useContext(DrawerContext)
}
