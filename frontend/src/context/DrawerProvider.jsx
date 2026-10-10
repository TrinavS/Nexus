import { useCallback, useEffect, useMemo, useState } from 'react'
import { DrawerContext } from './drawer'
import TaskDrawer from '../components/TaskDrawer'

export function DrawerProvider({ children }) {
  const [task, setTask] = useState(null)

  const openTask = useCallback((id) => setTask({ id }), [])

  const close = useCallback(() => setTask(null), [])

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') close()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [close])

  const value = useMemo(() => ({ openTask, close }), [openTask, close])

  return (
    <DrawerContext.Provider value={value}>
      {children}
      <TaskDrawer task={task} open={!!task} onClose={close} />
    </DrawerContext.Provider>
  )
}
