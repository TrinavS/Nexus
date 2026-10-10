import { useEffect, useMemo, useRef, useState } from 'react'
import Icon from '../../icons/Icon'
import { MODULE_ICON, TRIGGER_ICON, newAction, newApproval, newCondition, newDelay, summary } from './flowTree'

function AddMenu({ steps, catalog, onPick, onClose }) {
  const [q, setQ] = useState('')
  const ref = useRef(null)
  useEffect(() => {
    const away = (e) => ref.current && !ref.current.contains(e.target) && onClose()
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', esc)
    }
  }, [onClose])

  const query = q.trim().toLowerCase()
  const flow = [
    { key: 'condition', label: 'If / else', hint: 'Do different things depending on the data', icon: 'filter', make: () => newCondition(steps) },
    { key: 'delay', label: 'Wait', hint: 'Pause for minutes, hours or days', icon: 'clock', make: () => newDelay(steps) },
    { key: 'approval', label: 'Ask for approval', hint: 'Stop until a manager decides', icon: 'shield', make: () => newApproval(steps) },
  ].filter((f) => !query || (f.label + f.hint).toLowerCase().includes(query))
  const actions = catalog.actions.filter((a) => !query || (a.label + a.description + a.module).toLowerCase().includes(query))
  const modules = [...new Set(actions.map((a) => a.module))]

  return (
    <div className="au-add-menu" ref={ref} role="dialog" aria-label="Add a step">
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search steps…" aria-label="Search steps" />
      <div className="au-add-list">
        {flow.length ? <div className="au-var-group">FLOW</div> : null}
        {flow.map((f) => (
          <button key={f.key} onClick={() => onPick(f.make())}>
            <Icon name={f.icon} size={13} />
            <span>
              <b>{f.label}</b>
              <small>{f.hint}</small>
            </span>
          </button>
        ))}
        {modules.map((m) => (
          <div key={m}>
            <div className="au-var-group">{m.toUpperCase()}</div>
            {actions
              .filter((a) => a.module === m)
              .map((a) => (
                <button key={a.id} onClick={() => onPick(newAction(steps, a))}>
                  <Icon name={MODULE_ICON[m] || 'spark'} size={13} />
                  <span>
                    <b>{a.label}</b>
                    <small>{a.description.split('. ')[0]}</small>
                  </span>
                </button>
              ))}
          </div>
        ))}
        {!flow.length && !actions.length ? <div className="au-none">Nothing matches “{q}”.</div> : null}
      </div>
    </div>
  )
}

function Insert({ steps, catalog, where, index, onAdd, label }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="au-insert">
      <span className="au-line" />
      <button className="au-plus" aria-label={label || 'Add a step here'} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="plus" size={12} />
      </button>
      {open ? (
        <AddMenu
          steps={steps}
          catalog={catalog}
          onClose={() => setOpen(false)}
          onPick={(step) => {
            setOpen(false)
            onAdd(where, index, step)
          }}
        />
      ) : null}
    </div>
  )
}

function StepCard({ step, actions, selected, issue, onSelect }) {
  const a = actions[step.action]
  const icon = step.type === 'action' ? MODULE_ICON[a?.module] || 'spark' : step.type === 'delay' ? 'clock' : step.type === 'approval' ? 'shield' : 'filter'
  const tone = step.type === 'action' ? '' : step.type
  return (
    <button className={'au-step ' + tone + (selected ? ' on' : '') + (issue ? ' bad' : '')} onClick={() => onSelect(step.id)} aria-pressed={selected}>
      <span className="au-ico">
        <Icon name={icon} size={15} />
      </span>
      <span className="au-grow">
        <b>{step.name}</b>
        <small>{summary(step, actions)}</small>
      </span>
      <span className="au-tag">
        {step.type === 'action' ? a?.module : step.type === 'condition' ? 'If / else' : step.type === 'delay' ? 'Wait' : 'Approval'}
        {step.type === 'action' && a?.approval ? ' · may ask' : ''}
      </span>
    </button>
  )
}

function Steps({ steps, all, where, catalog, actions, selectedId, issues, onSelect, onAdd, empty }) {
  return (
    <div className="au-list">
      {steps.length === 0 ? <div className="au-empty-lane">{empty}</div> : null}
      <Insert steps={all} catalog={catalog} where={where} index={0} onAdd={onAdd} />
      {steps.map((s, i) => (
        <div key={s.id} className="au-item">
          <StepCard step={s} actions={actions} selected={s.id === selectedId} issue={issues[s.id]} onSelect={onSelect} />
          {s.type === 'condition' ? (
            <div className="au-branches">
              {['then', 'else'].map((b) => (
                <div className={'au-lane ' + b} key={b}>
                  <div className="au-lane-head">{b === 'then' ? '✓ Then (condition is true)' : '✗ Else (condition is false)'}</div>
                  <Steps
                    steps={s[b]}
                    all={all}
                    where={{ parent: s.id, branch: b }}
                    catalog={catalog}
                    actions={actions}
                    selectedId={selectedId}
                    issues={issues}
                    onSelect={onSelect}
                    onAdd={onAdd}
                    empty={b === 'then' ? 'Nothing happens here yet.' : 'Nothing happens otherwise. Add a step to handle that case.'}
                  />
                </div>
              ))}
            </div>
          ) : null}
          <Insert steps={all} catalog={catalog} where={where} index={i + 1} onAdd={onAdd} />
        </div>
      ))}
    </div>
  )
}

export default function FlowBuilder({ trigger, steps, catalog, selectedId, issues, onSelect, onAdd }) {
  const actions = useMemo(() => Object.fromEntries(catalog.actions.map((a) => [a.id, a])), [catalog])
  const ev = trigger.type === 'event' ? catalog.events.find((e) => e.id === trigger.event) : null
  const label =
    trigger.type === 'event'
      ? ev?.label || 'Pick an event'
      : trigger.type === 'manual'
        ? 'Run by hand'
        : trigger.type === 'webhook'
          ? 'A request arrives at the webhook'
          : trigger.frequency === 'interval'
            ? `Every ${trigger.everyMinutes} minutes`
            : trigger.frequency === 'daily'
              ? `Every day at ${trigger.time}`
              : `Every ${trigger.day} at ${trigger.time}`
  return (
    <div className="au-flow">
      <button className={'au-step trigger' + (selectedId === 'trigger' ? ' on' : '')} onClick={() => onSelect('trigger')} aria-pressed={selectedId === 'trigger'}>
        <span className="au-ico">
          <Icon name={TRIGGER_ICON[trigger.type]} size={15} />
        </span>
        <span className="au-grow">
          <b>{label}</b>
          <small>
            {trigger.type === 'event' && trigger.filters?.length ? `Only when ${trigger.filters.length} condition${trigger.filters.length === 1 ? '' : 's'} match` : 'Starts the automation'}
          </small>
        </span>
        <span className="au-tag">{ev ? ev.module : 'Trigger'}</span>
      </button>
      <Steps steps={steps} all={steps} where={null} catalog={catalog} actions={actions} selectedId={selectedId} issues={issues} onSelect={onSelect} onAdd={onAdd} empty="Add the first step." />
    </div>
  )
}
