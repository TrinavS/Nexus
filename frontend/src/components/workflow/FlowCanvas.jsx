import { useEffect, useRef, useState } from 'react'
import Icon from '../../icons/Icon'
import { INSERTABLE, TYPES, summary } from './nodeTypes'

function AddMenu({ index, nodes, onPick, onClose }) {
  const ref = useRef(null)
  const lastIsEnd = index === nodes.length - 1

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

  return (
    <div className="wf-add-menu" ref={ref} role="menu">
      {INSERTABLE.map((type) => {
        const t = TYPES[type]
        const blocked = type === 'condition' && lastIsEnd
        return (
          <button key={type} role="menuitem" disabled={blocked} onClick={() => onPick(type)} title={blocked ? 'A condition needs a step after it' : ''}>
            <span className={'agent-icon ' + t.color}>
              <Icon name={t.icon} size={14} />
            </span>
            <span>
              <b>{t.label}</b>
              <small>{blocked ? 'Add it between two steps' : t.blurb}</small>
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default function FlowCanvas({ nodes, selectedId, issues, onSelect, onInsert }) {
  const [menuAt, setMenuAt] = useState(null)
  const issueById = {}
  issues.forEach((p) => (issueById[p.id] = [...(issueById[p.id] || []), p.text]))

  // Steps a condition would skip when its rule isn't met get a dashed look.
  const skipped = new Set()
  nodes.forEach((n, i) => {
    if (n.type === 'condition') for (let j = i + 1; j <= i + (n.config.skip || 1) && j < nodes.length; j++) skipped.add(nodes[j].id)
  })

  return (
    <div>
      {nodes.map((n, i) => {
        const t = TYPES[n.type]
        const last = i === nodes.length - 1
        const warn = issueById[n.id]
        return (
          <div key={n.id}>
            <div className={'wf-step' + (last ? ' last' : '') + (skipped.has(n.id) ? ' skipzone' : '')}>
              <div className="wf-rail">
                <span className="wf-num">{i + 1}</span>
                <span className="wf-line" />
              </div>
              <div>
                {skipped.has(n.id) ? <div className="wf-skiptag">↳ skipped when the rule above isn’t met</div> : null}
                <button className={'wf-card' + (selectedId === n.id ? ' selected' : '')} onClick={() => onSelect(n.id)} aria-label={`Step ${i + 1}: ${n.name}`}>
                  <span className={'agent-icon ' + t.color}>
                    <Icon name={t.icon} />
                  </span>
                  <span className="wf-card-body">
                    <span className="wf-card-top">
                      <span className="wf-card-title">{n.name || 'Untitled step'}</span>
                      <span className="wf-type">{t.label}</span>
                    </span>
                    {n.detail ? <span className="wf-card-detail" style={{ display: 'block' }}>{n.detail}</span> : null}
                    <span className={'wf-chip' + (n.type === 'approval' && !n.config.required ? ' off' : '')}>{summary(n)}</span>
                    {n.type === 'condition' ? (
                      <span className="wf-branch" style={{ display: 'flex' }}>
                        <span className="yes">✓ Met → continue</span>
                        <span className="no">✗ Not met → skip next {n.config.skip}</span>
                      </span>
                    ) : null}
                  </span>
                  {warn ? (
                    <span className="wf-warn" title={warn.join('\n')}>
                      <Icon name="help" size={15} />
                    </span>
                  ) : null}
                </button>
              </div>
            </div>
            {!last ? (
              <div className="wf-gap">
                <div className="wf-rail">
                  <span className="wf-line" style={{ margin: 0 }} />
                  <button
                    className={'wf-add' + (menuAt === i ? ' open' : '')}
                    aria-label={`Add a step after step ${i + 1}`}
                    onClick={() => setMenuAt(menuAt === i ? null : i)}
                  >
                    <Icon name="plus" />
                  </button>
                </div>
                {menuAt === i ? (
                  <AddMenu
                    index={i}
                    nodes={nodes}
                    onClose={() => setMenuAt(null)}
                    onPick={(type) => {
                      setMenuAt(null)
                      onInsert(i, type)
                    }}
                  />
                ) : null}
              </div>
            ) : null}
          </div>
        )
      })}
      <div className="wf-end" style={{ position: 'relative' }}>
        <button className="btn small" onClick={() => setMenuAt(nodes.length - 1)}>
          <Icon name="plus" /> Add step
        </button>
        {menuAt === nodes.length - 1 ? (
          <div style={{ position: 'absolute', top: 36, left: '50%', transform: 'translateX(-50%)' }}>
            <AddMenu
              index={nodes.length - 1}
              nodes={nodes}
              onClose={() => setMenuAt(null)}
              onPick={(type) => {
                setMenuAt(null)
                onInsert(nodes.length - 1, type)
              }}
            />
          </div>
        ) : null}
      </div>
    </div>
  )
}
