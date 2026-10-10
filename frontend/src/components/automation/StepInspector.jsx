import { useMemo } from 'react'
import Icon from '../../icons/Icon'
import VariableInput from './VariableInput'
import { variablesFor } from './flowTree'

function Rules({ rules, onChange, vars, match, onMatch, trigger, fields, ops }) {
  const set = (i, patch) => onChange(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <div className="au-rules">
      {onMatch ? (
        <div className="au-inline">
          <span>Run the “then” steps when</span>
          <select value={match} onChange={(e) => onMatch(e.target.value)} aria-label="Match all or any">
            <option value="all">all</option>
            <option value="any">any</option>
          </select>
          <span>of these are true:</span>
        </div>
      ) : null}
      {rules.map((r, i) => (
        <div className="au-rule" key={i}>
          {trigger ? (
            <select aria-label="Field" value={r.left.replace(/^\{\{trigger\.|\}\}$/g, '')} onChange={(e) => set(i, { left: `{{trigger.${e.target.value}}}` })}>
              <option value="">Choose a field…</option>
              {fields.map((f) => (
                <option key={f.key} value={f.key}>
                  {f.label}
                </option>
              ))}
            </select>
          ) : (
            <VariableInput value={r.left} vars={vars} onChange={(v) => set(i, { left: v })} placeholder="Value to check, e.g. {{trigger.amount}}" maxLength={200} />
          )}
          <select aria-label="Comparison" value={r.op} onChange={(e) => set(i, { op: e.target.value })}>
            {ops.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
          {!['is_empty', 'is_not_empty'].includes(r.op) ? (
            <VariableInput value={r.right} vars={trigger ? [] : vars} onChange={(v) => set(i, { right: v })} placeholder="Compare with…" maxLength={200} />
          ) : (
            <span />
          )}
          <button className="icon-btn" aria-label="Remove this rule" onClick={() => onChange(rules.filter((_, j) => j !== i))}>
            <Icon name="close" size={12} />
          </button>
        </div>
      ))}
      {rules.length < 8 ? (
        <button className="btn small" onClick={() => onChange([...rules, { left: '', op: '==', right: '' }])}>
          <Icon name="plus" /> Add a rule
        </button>
      ) : null}
    </div>
  )
}

export default function StepInspector({ step, trigger, steps, catalog, sample, onChange, onTrigger, onMove, onDelete, settings }) {
  const actions = useMemo(() => Object.fromEntries(catalog.actions.map((a) => [a.id, a])), [catalog])
  const vars = variablesFor(trigger, steps, step?.id, catalog, sample)

  if (!step) {
    // the trigger
    const ev = trigger.type === 'event' ? catalog.events.find((e) => e.id === trigger.event) : null
    const set = (patch) => onTrigger({ ...trigger, ...patch })
    const type = (t) =>
      onTrigger(
        t === 'event' ? { type: 'event', event: catalog.events[0].id, filters: [] }
          : t === 'schedule' ? { type: 'schedule', frequency: 'daily', time: '09:00' }
            : { type: t },
      )
    return (
      <aside className="card au-inspect" aria-label="Trigger settings">
        <h3>TRIGGER</h3>
        <div className="crm-field">
          <label htmlFor="au-trig">What starts this automation?</label>
          <select id="au-trig" value={trigger.type} onChange={(e) => type(e.target.value)}>
            <option value="event">Something happens in Nexus</option>
            <option value="schedule">On a schedule</option>
            <option value="webhook">A request from another system (webhook)</option>
            <option value="manual">I run it by hand</option>
          </select>
        </div>
        {trigger.type === 'event' ? (
          <>
            <div className="crm-field">
              <label htmlFor="au-event">Event</label>
              <select id="au-event" value={trigger.event} onChange={(e) => set({ event: e.target.value, filters: [] })}>
                {catalog.events.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.module}: {e.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="au-sub">ONLY WHEN (OPTIONAL)</div>
            <Rules ops={catalog.ops} trigger rules={trigger.filters || []} fields={ev?.fields || []} vars={[]} onChange={(filters) => set({ filters })} />
            <p className="au-help">Every filter must match. Without filters it runs for every event.</p>
          </>
        ) : null}
        {trigger.type === 'schedule' ? (
          <>
            <div className="crm-field">
              <label htmlFor="au-freq">Repeats</label>
              <select id="au-freq" value={trigger.frequency} onChange={(e) => set({ frequency: e.target.value, everyMinutes: e.target.value === 'interval' ? 60 : undefined, time: e.target.value === 'interval' ? undefined : trigger.time || '09:00', day: e.target.value === 'weekly' ? 'mon' : undefined })}>
                <option value="interval">At an interval</option>
                <option value="daily">Every day</option>
                <option value="weekly">Every week</option>
              </select>
            </div>
            {trigger.frequency === 'interval' ? (
              <div className="crm-field">
                <label htmlFor="au-every">Every (minutes, 5 or more)</label>
                <input id="au-every" type="number" min="5" max="10080" value={trigger.everyMinutes ?? 60} onChange={(e) => set({ everyMinutes: Number(e.target.value) })} />
              </div>
            ) : (
              <div className="au-two">
                {trigger.frequency === 'weekly' ? (
                  <div className="crm-field">
                    <label htmlFor="au-day">Day</label>
                    <select id="au-day" value={trigger.day} onChange={(e) => set({ day: e.target.value })}>
                      {catalog.days.map((d) => (
                        <option key={d} value={d}>
                          {d.toUpperCase()}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
                <div className="crm-field">
                  <label htmlFor="au-time">Time</label>
                  <input id="au-time" type="time" value={trigger.time || '09:00'} onChange={(e) => set({ time: e.target.value })} />
                </div>
              </div>
            )}
            <p className="au-help">Schedules only run while the automation is Active. Times are the server’s local time.</p>
          </>
        ) : null}
        {trigger.type === 'webhook' ? <p className="au-help">Open the “Trigger” tab for the webhook address and secret token. Whatever JSON the request carries is available as <code>{'{{trigger.…}}'}</code>.</p> : null}
        {trigger.type === 'manual' ? <p className="au-help">Use “Test run” to start it. Good for trying a design before choosing a real trigger.</p> : null}
        <RunSettings settings={settings} />
      </aside>
    )
  }

  const set = (patch) => onChange({ ...step, ...patch })
  const a = actions[step.action]
  return (
    <aside className="card au-inspect" aria-label="Step settings">
      <div className="au-inspect-head">
        <h3>{step.type === 'action' ? (a?.module || 'ACTION').toUpperCase() : step.type.toUpperCase()}</h3>
        <span>
          <button className="icon-btn" aria-label="Move up" onClick={() => onMove(-1)}>
            <Icon name="up" size={12} />
          </button>
          <button className="icon-btn" aria-label="Move down" onClick={() => onMove(1)}>
            <Icon name="down" size={12} />
          </button>
          <button className="icon-btn" aria-label="Delete this step" onClick={onDelete}>
            <Icon name="trash" size={12} />
          </button>
        </span>
      </div>
      <div className="crm-field">
        <label htmlFor="au-name">Step name</label>
        <input id="au-name" value={step.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} />
      </div>

      {step.type === 'action' && a ? (
        <>
          <p className="au-help">{a.description}</p>
          {a.connector ? <p className="au-help">Needs the <b>{a.connector}</b> connector to be switched on.</p> : null}
          {a.approval ? <p className="au-help">🛡 This action follows your approval limits. If it goes over them, the run pauses and a manager decides, whatever this automation says.</p> : null}
          {a.params.map((p) => (
            <div className="crm-field" key={p.key}>
              <label htmlFor={'au-p-' + p.key}>
                {p.label}
                {p.required ? ' *' : ''}
              </label>
              {p.type === 'select' ? (
                <select id={'au-p-' + p.key} value={step.params[p.key] ?? ''} onChange={(e) => set({ params: { ...step.params, [p.key]: e.target.value } })}>
                  {p.options.map((o) => (
                    <option key={o} value={o}>
                      {o || '(any)'}
                    </option>
                  ))}
                </select>
              ) : (
                <VariableInput
                  id={'au-p-' + p.key}
                  value={step.params[p.key] ?? ''}
                  multiline={p.type === 'textarea'}
                  type={p.type}
                  vars={vars}
                  onChange={(v) => set({ params: { ...step.params, [p.key]: v } })}
                />
              )}
              {p.help ? <div className="au-help">{p.help}</div> : null}
            </div>
          ))}
          {a.outputs.length ? (
            <p className="au-help">
              Later steps can use: {a.outputs.map((o) => <code key={o.key}>{`{{steps.${step.id}.${o.key}}}`}</code>).reduce((acc, el) => (acc ? [acc, ' ', el] : el), null)}
            </p>
          ) : null}
          <div className="au-sub">IF IT FAILS</div>
          <div className="au-two">
            <div className="crm-field">
              <label htmlFor="au-retry">Retries</label>
              <select id="au-retry" value={step.retry ? String(step.retry.max) : 'default'} onChange={(e) => set({ retry: e.target.value === 'default' ? undefined : { max: Number(e.target.value), backoffMinutes: step.retry?.backoffMinutes ?? settings.value.retry.backoffMinutes } })}>
                <option value="default">Automation default ({settings.value.retry.max})</option>
                {[0, 1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n === 0 ? 'Don’t retry' : `Retry up to ${n}×`}
                  </option>
                ))}
              </select>
            </div>
            <div className="crm-field">
              <label htmlFor="au-onerr">Then</label>
              <select id="au-onerr" value={step.onError || 'stop'} onChange={(e) => set({ onError: e.target.value })}>
                <option value="stop">Stop and report the failure</option>
                <option value="continue">Carry on with the next step</option>
              </select>
            </div>
          </div>
          {step.retry && step.retry.max > 0 ? (
            <div className="crm-field">
              <label htmlFor="au-back">Minutes before the first retry (doubles each time)</label>
              <input id="au-back" type="number" min="1" max="120" value={step.retry.backoffMinutes} onChange={(e) => set({ retry: { ...step.retry, backoffMinutes: Number(e.target.value) } })} />
            </div>
          ) : null}
          <p className="au-help">Only temporary problems are retried (the AI model busy, a connector switched off). Bad input, like a duplicate contact, fails straight away.</p>
        </>
      ) : null}

      {step.type === 'condition' ? (
        <>
          <Rules ops={catalog.ops} rules={step.rules} vars={vars} match={step.match} onMatch={(match) => set({ match })} onChange={(rules) => set({ rules })} />
          <p className="au-help">Build the “then” and “else” paths on the canvas. What a branch produces isn’t available after it.</p>
        </>
      ) : null}

      {step.type === 'delay' ? (
        <div className="au-two">
          <div className="crm-field">
            <label htmlFor="au-amt">Wait for</label>
            <input id="au-amt" type="number" min="1" value={step.amount} onChange={(e) => set({ amount: Number(e.target.value), name: step.name.startsWith('Wait') ? `Wait ${e.target.value} ${step.unit}` : step.name })} />
          </div>
          <div className="crm-field">
            <label htmlFor="au-unit">Unit</label>
            <select id="au-unit" value={step.unit} onChange={(e) => set({ unit: e.target.value, name: step.name.startsWith('Wait') ? `Wait ${step.amount} ${e.target.value}` : step.name })}>
              <option value="minutes">minutes</option>
              <option value="hours">hours</option>
              <option value="days">days</option>
            </select>
          </div>
          <p className="au-help" style={{ gridColumn: '1/-1' }}>Up to 30 days. The run waits in the background and carries on by itself.</p>
        </div>
      ) : null}

      {step.type === 'approval' ? (
        <div className="crm-field">
          <label htmlFor="au-note">What should the manager check?</label>
          <textarea id="au-note" value={step.note} maxLength={300} onChange={(e) => set({ note: e.target.value })} />
          <p className="au-help">The run stops here and appears on the Approvals page. If it is rejected, nothing after this step runs.</p>
        </div>
      ) : null}
    </aside>
  )
}

function RunSettings({ settings }) {
  const s = settings.value
  const set = (patch) => settings.onChange({ ...s, ...patch })
  return (
    <>
      <div className="au-sub">WHEN SOMETHING GOES WRONG</div>
      <div className="au-two">
        <div className="crm-field">
          <label htmlFor="au-dr">Default retries</label>
          <select id="au-dr" value={s.retry.max} onChange={(e) => set({ retry: { ...s.retry, max: Number(e.target.value) } })}>
            {[0, 1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n === 0 ? 'None' : `${n}×`}
              </option>
            ))}
          </select>
        </div>
        <div className="crm-field">
          <label htmlFor="au-db">Minutes before retry 1</label>
          <input id="au-db" type="number" min="1" max="120" value={s.retry.backoffMinutes} onChange={(e) => set({ retry: { ...s.retry, backoffMinutes: Number(e.target.value) } })} />
        </div>
      </div>
      <label className="au-check">
        <input type="checkbox" checked={s.notifyOnFailure.inApp} onChange={(e) => set({ notifyOnFailure: { ...s.notifyOnFailure, inApp: e.target.checked } })} />
        Notify me in the bell when a run fails
      </label>
      <div className="crm-field">
        <label htmlFor="au-fe">Also email (simulated) when a run fails</label>
        <input id="au-fe" type="email" placeholder="name@company.com" value={s.notifyOnFailure.email} maxLength={120} onChange={(e) => set({ notifyOnFailure: { ...s.notifyOnFailure, email: e.target.value } })} />
      </div>
    </>
  )
}
