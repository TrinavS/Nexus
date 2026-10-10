import Icon from '../../icons/Icon'
import { useSettings } from '../../hooks/useSettings'
import { FIELDS, INTENTS, OPS, TYPES } from './nodeTypes'

export default function NodeInspector({ node, index, nodes, onChange, onMove, onDelete }) {
  const limit = useSettings()?.values.discount_limit_pct
  const t = TYPES[node.type]
  const c = node.config
  const setConfig = (patch) => onChange({ config: { ...c, ...patch } })
  const after = nodes.slice(index + 1)
  const maxSkip = after.length
  const isTrigger = node.type === 'trigger'

  function setField(field) {
    // switching field resets the comparison to something that makes sense for it
    if (field === 'intent') setConfig({ field, op: '==', value: 'pricing' })
    else setConfig({ field, op: c.field === 'intent' ? '>' : c.op, value: c.field === 'intent' ? 15 : c.value })
  }

  return (
    <aside className="card wf-inspector" aria-label="Step settings">
      <div className="wf-inspector-head">
        <span className={'agent-icon ' + t.color}>
          <Icon name={t.icon} />
        </span>
        <div>
          <h3>{node.name || 'Untitled step'}</h3>
          <div className="card-sub">
            Step {index + 1} · {t.label}
          </div>
        </div>
      </div>

      <div className="config-field">
        <label htmlFor="wf-name">STEP NAME</label>
        <input id="wf-name" value={node.name} maxLength={80} onChange={(e) => onChange({ name: e.target.value })} />
      </div>
      <div className="config-field">
        <label htmlFor="wf-detail">DESCRIPTION</label>
        <input id="wf-detail" value={node.detail} maxLength={160} onChange={(e) => onChange({ detail: e.target.value })} placeholder="What this step does, in a sentence" />
      </div>

      {node.type === 'agent' ? (
        <div className="config-field">
          <label htmlFor="wf-instr">INSTRUCTIONS</label>
          <textarea id="wf-instr" value={c.instructions} maxLength={1000} style={{ minHeight: 120 }} onChange={(e) => setConfig({ instructions: e.target.value })} placeholder="Tell the AI how to classify the message and what the reply should do…" />
          <div className="config-help">{c.instructions.length} / 1,000. The customer’s message is treated as data, and the discount figure is read by code, not by the model.</div>
        </div>
      ) : null}

      {node.type === 'condition' ? (
        <>
          <div className="config-field">
            <label>RULE</label>
            <select aria-label="Field" value={c.field} onChange={(e) => setField(e.target.value)}>
              {Object.entries(FIELDS).map(([v, f]) => (
                <option key={v} value={v}>
                  {f.label}
                </option>
              ))}
            </select>
            <div className="wf-row" style={{ marginTop: 7 }}>
              {c.field === 'intent' ? (
                <>
                  <select aria-label="Comparison" disabled style={{ width: 120 }}>
                    <option>is</option>
                  </select>
                  <select aria-label="Value" value={c.value} onChange={(e) => setConfig({ value: e.target.value })}>
                    {INTENTS.map((i) => (
                      <option key={i}>{i}</option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  <select aria-label="Comparison" value={c.op} onChange={(e) => setConfig({ op: e.target.value })} style={{ width: 130 }}>
                    {OPS.filter(([o]) => o !== '==' || c.op === '==').map(([o, l]) => (
                      <option key={o} value={o}>
                        {l}
                      </option>
                    ))}
                  </select>
                  <input aria-label="Value" type="number" value={c.value} onChange={(e) => setConfig({ value: e.target.value === '' ? '' : Number(e.target.value) })} />
                </>
              )}
            </div>
          </div>
          <div className="config-field">
            <label>IF THE RULE IS NOT MET, SKIP</label>
            <div className="wf-stepper">
              <button aria-label="Skip fewer steps" disabled={c.skip <= 1} onClick={() => setConfig({ skip: c.skip - 1 })}>−</button>
              <span>{c.skip}</span>
              <button aria-label="Skip more steps" disabled={c.skip >= maxSkip} onClick={() => setConfig({ skip: c.skip + 1 })}>+</button>
              <span style={{ fontWeight: 500, color: '#7c8497', fontSize: 10 }}>following step{c.skip === 1 ? '' : 's'}</span>
            </div>
            <div className="config-help">
              Skipped: {after.slice(0, c.skip).map((n) => `“${n.name}”`).join(', ') || 'nothing yet'}. When the rule is met, the run continues into them.
            </div>
          </div>
        </>
      ) : null}

      {node.type === 'approval' ? (
        <>
          <div className="config-field">
            <label>APPROVAL RULE</label>
            <div className="config-toggle">
              <span>Require manager approval</span>
              <span
                role="switch"
                aria-checked={c.required}
                tabIndex={0}
                className={'toggle ' + (c.required ? 'on' : '')}
                onClick={() => setConfig({ required: !c.required })}
                onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), setConfig({ required: !c.required }))}
              />
            </div>
            {!c.required ? <div className="config-help">Off: this step is left out of runs. Replies over the {limit ?? 'configured'}% discount limit are still stopped before they are sent.</div> : null}
          </div>
          <div className="config-field">
            <label htmlFor="wf-note">NOTE FOR THE REVIEWER</label>
            <input id="wf-note" value={c.note} maxLength={200} onChange={(e) => setConfig({ note: e.target.value })} placeholder="Why this needs a person" />
          </div>
        </>
      ) : null}

      {node.type === 'retrieval' ? (
        <div className="config-field">
          <label>CONNECTED DATA</label>
          <select value="crm" disabled aria-label="Data source">
            <option value="crm">CRM (demo connector)</option>
          </select>
          <div className="config-help">Looks the company up by name. Unknown companies are treated as new prospects.</div>
        </div>
      ) : null}

      {node.type === 'trigger' ? <div className="wf-note">Runs start from <b>Test run</b> or, once the workflow is Active, from the webhook on the Trigger tab.</div> : null}
      {node.type === 'action' ? <div className="wf-note">Sends the reply written by the AI step. In this workspace the email is simulated, and nothing is sent outside.</div> : null}

      {!isTrigger ? (
        <div className="wf-tools">
          <button className="btn small" disabled={index <= 1} onClick={() => onMove(-1)}>
            <Icon name="up" /> Move up
          </button>
          <button className="btn small" disabled={index >= nodes.length - 1} onClick={() => onMove(1)}>
            <Icon name="down" /> Move down
          </button>
          <button className="btn small danger" onClick={onDelete}>
            <Icon name="trash" /> Delete
          </button>
        </div>
      ) : null}
    </aside>
  )
}
