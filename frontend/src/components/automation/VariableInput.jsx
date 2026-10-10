import { useRef, useState } from 'react'
import Icon from '../../icons/Icon'

// A text box (or text area) with an "insert variable" menu: {{trigger.email}}, {{steps.find.name}}...
export default function VariableInput({ id, value, onChange, vars, multiline, placeholder, maxLength = 4000, type = 'text' }) {
  const ref = useRef(null)
  const [open, setOpen] = useState(false)

  function insert(token) {
    const el = ref.current
    const at = el?.selectionStart ?? value.length
    const end = el?.selectionEnd ?? at
    const next = value.slice(0, at) + token + value.slice(end)
    onChange(next)
    setOpen(false)
    requestAnimationFrame(() => {
      el?.focus()
      el?.setSelectionRange(at + token.length, at + token.length)
    })
  }

  const props = { id, ref, value, maxLength, placeholder, onChange: (e) => onChange(e.target.value) }
  const groups = {}
  for (const v of vars) (groups[v.group] ??= []).push(v)

  return (
    <div className="au-var">
      {multiline ? <textarea {...props} /> : <input {...props} type={type === 'number' ? 'text' : 'text'} />}
      {vars.length ? (
        <>
          <button type="button" className="au-var-btn" title="Insert a variable" aria-label="Insert a variable" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            <Icon name="plus" size={11} /> var
          </button>
          {open ? (
            <div className="au-var-menu" role="menu">
              {Object.entries(groups).map(([g, items]) => (
                <div key={g}>
                  <div className="au-var-group">{g}</div>
                  {items.map((v) => (
                    <button type="button" role="menuitem" key={v.token} onClick={() => insert(v.token)}>
                      <b>{v.label}</b>
                      <code>{v.token}</code>
                    </button>
                  ))}
                </div>
              ))}
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  )
}
