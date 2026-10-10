import { useCallback, useEffect, useRef, useState } from 'react'
import { ToastContext } from './toast'

export function ToastProvider({ children }) {
  const [message, setMessage] = useState('')
  const [show, setShow] = useState(false)
  const timer = useRef(null)

  const toast = useCallback((msg) => {
    setMessage(msg)
    setShow(true)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setShow(false), 2600)
  }, [])

  useEffect(() => () => clearTimeout(timer.current), [])

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div id="toast" className={'toast ' + (show ? 'show' : '')} role="status">
        <span>✓</span> &nbsp;{message}
      </div>
    </ToastContext.Provider>
  )
}
