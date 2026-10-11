import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import EvidenceList from '../ui/EvidenceList'
import FlowBuilder from './FlowBuilder'
import { RunDrawer, RunRows } from './RunLog'
import StepInspector from './StepInspector'
import TestRunModal from './TestRunModal'
import TriggerSetup from './TriggerSetup'
import { countSteps, findStep, insertStep, moveStep, removeStep, updateStep, walk } from './flowTree'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

// Mistakes found before saving, as { messages: [...], steps: { stepId: true } }.
function problems(def, catalog) {
  const msgs = [], bad = {}
  const actions = Object.fromEntries(catalog.actions.map((a) => [a.id, a]))
  const flag = (id, text) => (msgs.push(text), (bad[id] = true))
  if (def.trigger.type === 'event' && !def.trigger.event) flag('trigger', 'Pick an event for the trigger.')
  if (def.steps.length === 0) msgs.push('Add at least one step after the trigger.')
  walk(def.steps, (s) => {
    if (s.type === 'action') {
      for (const p of actions[s.action]?.params || []) if (p.required && !String(s.params[p.key] ?? '').trim()) flag(s.id, `“${s.name}”: ${p.label} is required.`)
    }
    if (s.type === 'condition') {
      if (s.rules.length === 0) flag(s.id, `“${s.name}” needs at least one rule.`)
      s.rules.forEach((r) => !String(r.left).trim() && flag(s.id, `“${s.name}”: a rule has nothing to check yet.`))
    }
  })
  return { messages: [...new Set(msgs)], steps: bad }
}

function MoreMenu({ onDuplicate, onDelete }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const away = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [open])
  return (
    <div className="wf-menu-wrap" ref={ref}>
      <button className="btn" aria-label="More actions" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="more" />
      </button>
      {open ? (
        <div className="wf-menu" role="menu">
          <button role="menuitem" onClick={() => (setOpen(false), onDuplicate())}>
            <Icon name="copy" /> Duplicate
          </button>
          <button role="menuitem" className="danger" onClick={() => (setOpen(false), onDelete())}>
            <Icon name="trash" /> Delete
          </button>
        </div>
      ) : null}
    </div>
  )
}

export default function AutomationEditor({ wf, onChanged, onDirty, onSwitch }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { data: catalog } = useApi('/api/workflows/catalog')
  const { data: runsData } = useApi(`/api/workflows/${wf.id}/runs`, { until: () => false, intervalMs: 3000 })
  const runs = runsData?.runs ?? []
  const [draft, setDraft] = useState(null)       // unsaved edits: { name, description, definition }
  const [tab, setTab] = useState('design')
  const [selected, setSelected] = useState('trigger')
  const [testing, setTesting] = useState(false)
  const [openRun, setOpenRun] = useState(null)
  const [busy, setBusy] = useState(false)

  const view = draft || { name: wf.name, description: wf.description, definition: wf.definition }
  const def = view.definition
  const dirty = !!draft && (draft.name !== wf.name || draft.description !== wf.description || JSON.stringify(draft.definition) !== JSON.stringify(wf.definition))
  const issues = useMemo(() => (catalog ? problems(def, catalog) : { messages: [], steps: {} }), [def, catalog])
  const step = selected === 'trigger' ? null : findStep(def.steps, selected)
  const sample = useMemo(() => {
    if (def.trigger.type === 'event' && catalog) return Object.fromEntries(catalog.events.find((e) => e.id === def.trigger.event)?.fields.map((f) => [f.key, f.sample]) || [])
    return {}
  }, [def.trigger, catalog])

  useEffect(() => onDirty?.(dirty), [dirty, onDirty])
  useEffect(() => {
    if (!dirty) return
    const warn = (e) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const edit = (patch) => setDraft({ ...view, ...patch })
  const setDef = (patch) => edit({ definition: { ...def, ...patch } })
  const setSteps = (steps) => setDef({ steps })

  async function save() {
    try {
      const saved = await api('/api/workflows/' + wf.id, { method: 'PUT', body: JSON.stringify({ name: view.name, description: view.description, definition: def }) })
      setDraft(null)
      onChanged(saved)
      return true
    } catch (e) {
      toast(e.message)
      return false
    }
  }

  async function setStatus(status) {
    try {
      await api('/api/workflows/' + wf.id, { method: 'PUT', body: JSON.stringify({ status }) })
      onChanged()
      toast(status === 'Active' ? 'Automation is Active. It now reacts to its trigger.' : 'Automation set back to Draft. It no longer starts by itself.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function duplicate() {
    try {
      const copy = await api(`/api/workflows/${wf.id}/duplicate`, { method: 'POST' })
      setDraft(null)
      onSwitch(copy.id)
      toast('Duplicated as “' + copy.name + '”.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function remove() {
    if (!window.confirm(`Delete “${wf.name}”? Runs waiting for a delay or an approval are cancelled. Finished runs stay in the log.`)) return
    try {
      await api('/api/workflows/' + wf.id, { method: 'DELETE' })
      setDraft(null)
      onSwitch(null)
      toast('Automation deleted.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function runTest(payload) {
    setBusy(true)
    try {
      if (dirty && !(await save())) return
      const { runId } = await api(`/api/workflows/${wf.id}/runs`, { method: 'POST', body: JSON.stringify({ payload }) })
      setTesting(false)
      setOpenRun(runId)
      setTab('runs')
      refresh()
    } catch (e) {
      toast('Couldn’t start the test: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  function add(where, index, node) {
    setSteps(insertStep(def.steps, where, index, node))
    setSelected(node.id)
  }

  if (!catalog) return <div style={{ padding: 24, color: '#9097a5' }}>Loading the builder…</div>

  return (
    <>
      <section className="card wf-head">
        <div className="wf-head-row">
          <div className="wf-title-wrap">
            <input className="wf-title" aria-label="Automation name" value={view.name} maxLength={80} onChange={(e) => edit({ name: e.target.value })} />
            <input className="wf-desc" aria-label="Automation description" value={view.description} maxLength={300} placeholder="Add a description" onChange={(e) => edit({ description: e.target.value })} />
          </div>
          <div className="wf-actions">
            <div className="wf-seg" role="group" aria-label="Status" title={dirty ? 'Save your changes before changing the status' : ''}>
              <button className={wf.status === 'Draft' ? 'on' : ''} disabled={dirty} onClick={() => wf.status !== 'Draft' && setStatus('Draft')}>
                Draft
              </button>
              <button className={wf.status === 'Active' ? 'on live' : ''} disabled={dirty || issues.messages.length > 0} onClick={() => wf.status !== 'Active' && setStatus('Active')}>
                Active
              </button>
            </div>
            <button className="btn" onClick={() => setTesting(true)}>
              <Icon name="play" /> Test run
            </button>
            {dirty ? (
              <button className="btn" onClick={() => setDraft(null)}>
                <Icon name="undo" /> Discard
              </button>
            ) : null}
            <button className="btn primary" disabled={!dirty || issues.messages.length > 0} onClick={async () => (await save()) && toast('Automation saved.')}>
              <Icon name="check" /> Save
            </button>
            <MoreMenu onDuplicate={duplicate} onDelete={remove} />
          </div>
        </div>
        <div className="wf-meta">
          <span>Last edited by {wf.updatedBy}, {wf.updated}</span>
          <span>{countSteps(def.steps)} steps</span>
          {wf.status === 'Active' && wf.nextRun ? <span>Next run {wf.nextRun}</span> : null}
          {dirty ? <span className="wf-unsaved">● Unsaved changes</span> : null}
        </div>
      </section>
      <EvidenceList items={wf.evidence} />

      <div className="wf-tabs" role="tablist">
        {[['design', 'Design'], ['runs', 'Runs'], ['trigger', 'Trigger']].map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={'wf-tab' + (tab === id ? ' on' : '')} onClick={() => setTab(id)}>
            {label}
            {id === 'runs' && runs.length ? <span className="count-pill">{runs.length}</span> : null}
          </button>
        ))}
      </div>

      {tab === 'design' ? (
        <div className="wf-design au-design">
          <section className="card wf-canvas">
            {issues.messages.length ? (
              <div className="wf-problems" role="alert">
                <strong>Fix before saving</strong>
                {issues.messages.map((t) => (
                  <div key={t}>• {t}</div>
                ))}
              </div>
            ) : null}
            <FlowBuilder trigger={def.trigger} steps={def.steps} catalog={catalog} selectedId={selected} issues={issues.steps} onSelect={setSelected} onAdd={add} />
          </section>
          <StepInspector
            key={selected}
            step={step}
            trigger={def.trigger}
            steps={def.steps}
            catalog={catalog}
            sample={sample}
            settings={{ value: def.settings, onChange: (settings) => setDef({ settings }) }}
            onTrigger={(trigger) => setDef({ trigger })}
            onChange={(next) => setSteps(updateStep(def.steps, next.id, () => next))}
            onMove={(dir) => setSteps(moveStep(def.steps, selected, dir))}
            onDelete={() => (setSteps(removeStep(def.steps, selected)), setSelected('trigger'))}
          />
        </div>
      ) : null}

      {tab === 'runs' ? (
        <section className="card wf-panel">
          <h2>Execution log</h2>
          <p>Every run, with each step, each retry and its result. Open one to see exactly what happened.</p>
          {runs.length === 0 ? (
            <div className="wf-empty">
              No runs yet.
              <br />
              <button className="btn small primary" style={{ marginTop: 10 }} onClick={() => setTesting(true)}>
                <Icon name="play" /> Run a test
              </button>
            </div>
          ) : (
            <RunRows runs={runs} onOpen={setOpenRun} />
          )}
          <button className="link-btn" style={{ marginTop: 10, paddingLeft: 0 }} onClick={() => navigate('/workflows?view=log')}>
            See runs of every automation <Icon name="arrow" size={10} />
          </button>
        </section>
      ) : null}

      {tab === 'trigger' ? <TriggerSetup wf={wf} trigger={def.trigger} onChanged={onChanged} /> : null}

      {testing ? <TestRunModal trigger={def.trigger} sample={sample} dirty={dirty} busy={busy} onRun={runTest} onClose={() => setTesting(false)} /> : null}
      {openRun ? <RunDrawer runId={openRun} onClose={() => setOpenRun(null)} /> : null}
    </>
  )
}
