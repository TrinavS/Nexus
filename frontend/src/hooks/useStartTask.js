import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useToast } from '../context/toast'

// Returns start(text): creates the task on the backend and opens it in the Command Center.
export function useStartTask() {
  const navigate = useNavigate()
  const toast = useToast()

  return async function start(text) {
    const value = (text || '').trim()
    if (!value) {
      toast('Add a task description to get started.')
      return false
    }
    // Show the conversation straight away; creating the task takes a moment because the database is a network trip away.
    navigate('/command', { state: { pending: value } })
    try {
      const task = await api('/api/tasks/', { method: 'POST', body: JSON.stringify({ text: value }) })
      navigate('/command?task=' + task.id, { replace: true, state: { pending: value } })
      return true
    } catch (e) {
      navigate('/command', { replace: true })
      toast('Couldn’t start the task: ' + e.message)
      return false
    }
  }
}
