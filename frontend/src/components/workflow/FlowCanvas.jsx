import { Fragment, useEffect, useRef, useState } from 'react'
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
    <div className="wf-add-menu fc-menu" ref={ref} role="menu">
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

// The workflow as a left-to-right graph: each step is a card, joined by arrows that double as "insert a step here" buttons.
export default function FlowCanvas({ nodes, selectedId, issues, onSelect, onInsert }) {
  const [menuAt, setMenuAt] = useState(null)
  const issueById = {}
  issues.forEach((p) => (issueById[p.id] = [...(issueById[p.id] || []), p.text]))

  // Steps a condition would skip when its rule isn't met get a dashed look.
  const skipped = new Set()
  nodes.forEach((n, i) => {
    if (n.type === 'condition') for (let j = i + 1; j <= i + (n.config.skip || 1) && j < nodes.length; j++) skipped.add(nodes[j].id)
  })

  const pick = (i) => (type) => {
    setMenuAt(null)
    onInsert(i, type)
  }

  return (
    <div className="fc" role="list" aria-label="Workflow steps">
      <div className="fc-row">
        {nodes.map((n, i) => {
          const t = TYPES[n.type]
          const last = i === nodes.length - 1
          const warn = issueById[n.id]
          return (
            <Fragment key={n.id}>
              <div className="fc-cell" role="listitem">
                <button
                  className={'fc-card' + (selectedId === n.id ? ' selected' : '') + (skipped.has(n.id) ? ' skipzone' : '') + (warn ? ' warn' : '')}
                  onClick={() => onSelect(n.id)}
                  aria-label={`Step ${i + 1}: ${n.name}`}
                >
                  <span className="fc-num">{i + 1}</span>
                  <span className={'agent-icon ' + t.color}>
                    <Icon name={t.icon} size={24} />
                  </span>
                  {warn ? (
                    <span className="fc-warn" title={warn.join('\n')}>
                      <Icon name="alert" size={13} />
                    </span>
                  ) : null}
                </button>
                <div className="fc-label">
                  <b>{n.name || 'Untitled step'}</b>
                  <small>{t.label}</small>
                  <em>{summary(n)}</em>
                  {n.type === 'condition' ? <span className="fc-branch">Not met: skip next {n.config.skip}</span> : null}
                  {skipped.has(n.id) ? <span className="fc-branch skip">↳ only if the rule is met</span> : null}
                </div>
              </div>
              {!last ? (
                <div className="fc-link">
                  <i className="fc-line" />
                  <button className={'fc-add' + (menuAt === i ? ' open' : '')} aria-label={`Add a step after step ${i + 1}`} onClick={() => setMenuAt(menuAt === i ? null : i)}>
                    <Icon name="plus" size={13} />
                  </button>
                  <i className="fc-line arrow" />
                  {menuAt === i ? <AddMenu index={i} nodes={nodes} onClose={() => setMenuAt(null)} onPick={pick(i)} /> : null}
                </div>
              ) : null}
            </Fragment>
          )
        })}
        <div className="fc-link end">
          <i className="fc-line short" />
          <button className={'fc-add' + (menuAt === nodes.length - 1 ? ' open' : '')} aria-label="Add a step at the end" onClick={() => setMenuAt(menuAt === nodes.length - 1 ? null : nodes.length - 1)}>
            <Icon name="plus" size={13} />
          </button>
          {menuAt === nodes.length - 1 ? <AddMenu index={nodes.length - 1} nodes={nodes} onClose={() => setMenuAt(null)} onPick={pick(nodes.length - 1)} /> : null}
        </div>
      </div>
    </div>
  )
}
