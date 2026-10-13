import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import AutomationEditor from '../components/automation/AutomationEditor'
import ExecutionLog from '../components/automation/ExecutionLog'
import { RunDrawer } from '../components/automation/RunLog'
import FlowCanvas from '../components/workflow/FlowCanvas'
import NewWorkflowModal from '../components/workflow/NewWorkflowModal'
import NodeInspector from '../components/workflow/NodeInspector'
import RunsPanel, { RunStats } from '../components/workflow/RunsPanel'
import TestRunModal from '../components/workflow/TestRunModal'
import TriggerPanel from '../components/workflow/TriggerPanel'
import { newNode, normalize, problems } from '../components/workflow/nodeTypes'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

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
        <div className="wf-popover" role="menu">
          <button role="menuitem" onClick={() => (setOpen(false), onDuplicate())}>
            <Icon name="copy" size={14} /> Duplicate
          </button>
          <button role="menuitem" className="danger" onClick={() => (setOpen(false), onDelete())}>
            <Icon name="trash" size={14} /> Delete
          </button>
        </div>
      ) : null}
    </div>
  )
}

export default function Workflows() {
  const toast = useToast()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()

  const { data: list, loading, error } = useApi('/api/workflows/', { until: () => false, intervalMs: 8000 })
  const workflows = list?.workflows ?? []
  // The URL names the workflow, so a freshly created one opens at once, before the list has caught up.
  const wanted = params.get('wf')
  const selectedId = wanted || workflows[0]?.id || null
  const { data: wf, error: wfError } = useApi(selectedId ? '/api/workflows/' + selectedId : null)
  const { data: runsData } = useApi(selectedId ? `/api/workflows/${selectedId}/runs` : null, { until: () => false, intervalMs: 5000 })
  const runs = runsData?.runs ?? []

  const [draft, setDraft] = useState(null) // unsaved edits: { id, name, description, nodes }
  const [tab, setTab] = useState('design')
  const [sel, setSel] = useState({ wf: null, node: null })
  const [creating, setCreating] = useState(false)
  const [testing, setTesting] = useState(false)
  const [busy, setBusy] = useState(false)

  const isAuto = wf?.kind === 'automation'
  const [autoDirty, setAutoDirty] = useState(false)
  const showLog = params.get('view') === 'log'
  const runParam = params.get('run') ? Number(params.get('run')) : null
  const view = wf && !isAuto ? (draft?.id === wf.id ? draft : { id: wf.id, name: wf.name, description: wf.description, nodes: wf.nodes }) : null
  const nodes = view?.nodes ?? []
  const dirty =
    !!wf && !isAuto && draft?.id === wf.id && (draft.name !== wf.name || draft.description !== wf.description || JSON.stringify(draft.nodes) !== JSON.stringify(wf.nodes))
  const issues = problems(nodes)
  const selected = (sel.wf === view?.id && nodes.find((n) => n.id === sel.node)) || nodes[1] || nodes[0]
  const selectedIndex = selected ? nodes.findIndex((n) => n.id === selected.id) : -1

  useEffect(() => {
    if (wfError && wanted) setParams({}) // the linked workflow no longer exists: fall back to the first one
  }, [wfError, wanted, setParams])

  useEffect(() => {
    if (!dirty) return
    const warn = (e) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const edit = (patch) => setDraft({ ...view, ...patch })
  const setNodes = (next) => edit({ nodes: normalize(next) })
  const select = (id) => setSel({ wf: view.id, node: id })

  function switchTo(id) {
    if (id === selectedId) return
    if ((dirty || autoDirty) && !window.confirm('You have unsaved changes. Discard them?')) return
    setDraft(null)
    setAutoDirty(false)
    setTab('design')
    setParams({ wf: id })
  }

  function updateNode(id, patch) {
    setNodes(nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)))
  }

  function insertAfter(index, type) {
    const node = newNode(type)
    setNodes([...nodes.slice(0, index + 1), node, ...nodes.slice(index + 1)])
    select(node.id)
  }

  function removeNode(id) {
    const i = nodes.findIndex((n) => n.id === id)
    setNodes(nodes.filter((n) => n.id !== id))
    select(nodes[i - 1]?.id ?? nodes[0].id)
  }

  function moveNode(id, dir) {
    const i = nodes.findIndex((n) => n.id === id)
    const j = i + dir
    if (j < 1 || j >= nodes.length) return // the trigger always stays first
    const next = [...nodes]
    ;[next[i], next[j]] = [next[j], next[i]]
    setNodes(next)
  }

  async function save() {
    try {
      const saved = await api('/api/workflows/' + wf.id, {
        method: 'PUT',
        body: JSON.stringify({ name: view.name, description: view.description, nodes: view.nodes }),
      })
      setDraft({ id: saved.id, name: saved.name, description: saved.description, nodes: saved.nodes })
      refresh()
      return true
    } catch (e) {
      toast(e.message)
      return false
    }
  }

  async function setStatus(status) {
    try {
      await api('/api/workflows/' + wf.id, { method: 'PUT', body: JSON.stringify({ status }) })
      refresh()
      toast(status === 'Active' ? 'Workflow is Active. It now accepts webhook triggers.' : 'Workflow set back to Draft.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function duplicate() {
    try {
      const copy = await api(`/api/workflows/${wf.id}/duplicate`, { method: 'POST' })
      setDraft(null)
      refresh()
      setParams({ wf: copy.id })
      toast('Duplicated as “' + copy.name + '”.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function remove() {
    if (!window.confirm(`Delete “${wf.name}”? Its past runs stay in Tasks and the audit trail.`)) return
    try {
      await api('/api/workflows/' + wf.id, { method: 'DELETE' })
      setDraft(null)
      setParams({})
      refresh()
      toast('Workflow deleted.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function runTest(form) {
    setBusy(true)
    try {
      if (dirty && !(await save())) return
      const { taskId } = await api(`/api/workflows/${wf.id}/runs`, { method: 'POST', body: JSON.stringify(form) })
      navigate('/command?task=' + taskId)
    } catch (e) {
      toast('Couldn’t start the test: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="AUTOMATION ENGINE"
        title="Workflows"
        desc="Automate work across every module. Pick a trigger (an event, a schedule or a webhook), add actions, if/else branches, delays and approvals, and watch every run in the log. Or just describe it and let AI draft it."
      >
        <button className="btn" onClick={() => setParams(showLog ? { ...(wanted ? { wf: wanted } : {}) } : { view: 'log' })}>
          <Icon name={showLog ? 'workflow' : 'activity'} /> {showLog ? 'Builder' : 'Execution log'}
        </button>
        <button className="btn primary" onClick={() => setCreating(true)}>
          <Icon name="plus" /> New workflow
        </button>
      </PageHeading>

      {showLog ? <ExecutionLog onBack={() => setParams(wanted ? { wf: wanted } : {})} /> : null}
      <LoadState loading={showLog ? false : loading} error={showLog ? null : error}>
        <div className="wf-shell" style={showLog ? { display: 'none' } : undefined}>
          <aside className="card wf-list" aria-label="Workflows">
            <div className="wf-list-head">
              <strong>Workflows</strong>
              <span className="card-sub">{workflows.length}</span>
            </div>
            {workflows.map((w) => (
              <button key={w.id} className={'wf-item' + (w.id === selectedId ? ' active' : '')} onClick={() => switchTo(w.id)}>
                <span className="wf-item-top">
                  <span className={'wf-dot' + (w.status === 'Active' ? ' active' : '')} title={w.status} />
                  <span className="wf-item-name">{w.name}</span>
                </span>
                <span className="wf-item-meta">
                  <span>{w.status}</span>
                  <span>· {w.steps} steps</span>
                  <span>· {w.runs} {w.runs === 1 ? 'run' : 'runs'}</span>
                  {w.awaiting ? <span className="wf-pill">{w.awaiting} awaiting approval</span> : null}
                  {w.failed ? <span className="wf-pill bad">{w.failed} failed</span> : null}
                  {w.kind === 'automation' ? <span className="au-kind">{w.trigger}</span> : <span className="au-kind">Inquiry reply</span>}
                </span>
              </button>
            ))}
          </aside>

          <div className="wf-main">
            {workflows.length === 0 ? (
              <section className="card wf-empty">
                <b style={{ fontSize: 13, color: 'var(--ink)' }}>No workflows yet</b>
                <p>A workflow turns an inquiry into a reviewed reply, step by step. Start from a template and adjust it.</p>
                <button className="btn primary" onClick={() => setCreating(true)}>
                  <Icon name="plus" /> New workflow
                </button>
              </section>
            ) : isAuto ? (
              <AutomationEditor
                key={wf.id}
                wf={wf}
                onChanged={() => refresh()}
                onDirty={setAutoDirty}
                onSwitch={(id) => {
                  setAutoDirty(false)
                  setParams(id ? { wf: id } : {})
                  refresh()
                }}
              />
            ) : !view ? (
              <div style={{ padding: 24, color: '#9097a5' }}>Loading…</div>
            ) : (
              <>
                <section className="card wf-head">
                  <div className="wf-head-row">
                    <div className="wf-title-wrap">
                      <input className="wf-title" aria-label="Workflow name" value={view.name} maxLength={80} onChange={(e) => edit({ name: e.target.value })} />
                      <input
                        className="wf-desc"
                        aria-label="Workflow description"
                        value={view.description}
                        maxLength={300}
                        placeholder="Add a description"
                        onChange={(e) => edit({ description: e.target.value })}
                      />
                    </div>
                    <div className="wf-actions">
                      <div className="wf-seg" role="group" aria-label="Status" title={dirty ? 'Save your changes before changing the status' : ''}>
                        <button className={wf.status === 'Draft' ? 'on' : ''} disabled={dirty} onClick={() => wf.status !== 'Draft' && setStatus('Draft')}>
                          Draft
                        </button>
                        <button className={wf.status === 'Active' ? 'on live' : ''} disabled={dirty || issues.length > 0} onClick={() => wf.status !== 'Active' && setStatus('Active')}>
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
                      <button className="btn primary" disabled={!dirty || issues.length > 0} onClick={async () => (await save()) && toast('Workflow saved.')}>
                        <Icon name="check" /> Save
                      </button>
                      <MoreMenu onDuplicate={duplicate} onDelete={remove} />
                    </div>
                  </div>
                  <div className="wf-meta">
                    <span>Last edited by {wf.updatedBy}, {wf.updated}</span>
                    <span>{nodes.length} steps</span>
                    {dirty ? <span className="wf-unsaved">● Unsaved changes</span> : null}
                  </div>
                </section>

                <div className="wf-tabs" role="tablist">
                  {[
                    ['design', 'Design'],
                    ['runs', 'Runs'],
                    ['trigger', 'Trigger'],
                  ].map(([id, label]) => (
                    <button key={id} role="tab" aria-selected={tab === id} className={'wf-tab' + (tab === id ? ' on' : '')} onClick={() => setTab(id)}>
                      {label}
                      {id === 'runs' && runs.length ? <span className="count-pill">{runs.length}</span> : null}
                    </button>
                  ))}
                </div>

                {tab === 'design' && selected ? (
                  <>
                    <RunStats runs={runs} />
                    <div className="wf-design">
                      <section className="card wf-canvas">
                        {issues.length ? (
                          <div className="wf-problems" role="alert">
                            <strong>Fix before saving</strong>
                            {[...new Set(issues.map((p) => p.text))].map((t) => (
                              <div key={t}>• {t}</div>
                            ))}
                          </div>
                        ) : null}
                        <FlowCanvas nodes={nodes} selectedId={selected.id} issues={issues} onSelect={select} onInsert={insertAfter} />
                      </section>
                      <NodeInspector
                        key={selected.id}
                        node={selected}
                        index={selectedIndex}
                        nodes={nodes}
                        onChange={(patch) => updateNode(selected.id, patch)}
                        onMove={(dir) => moveNode(selected.id, dir)}
                        onDelete={() => removeNode(selected.id)}
                      />
                    </div>
                    <RunsPanel runs={runs} onTest={() => setTesting(true)} limit={5} onMore={() => setTab('runs')} />
                  </>
                ) : null}
                {tab === 'runs' ? <RunsPanel runs={runs} onTest={() => setTesting(true)} /> : null}
                {tab === 'trigger' ? <TriggerPanel workflow={wf} onRotated={refresh} /> : null}
              </>
            )}
          </div>
        </div>
      </LoadState>

      {creating ? (
        <NewWorkflowModal
          onClose={() => setCreating(false)}
          onCreated={(created) => {
            setCreating(false)
            setDraft(null)
            refresh()
            setParams({ wf: created.id })
            toast('Created “' + created.name + '”.')
          }}
        />
      ) : null}
      {runParam ? <RunDrawer runId={runParam} onClose={() => setParams(wanted ? { wf: wanted } : {})} /> : null}
      {testing ? <TestRunModal dirty={dirty} busy={busy} onRun={runTest} onClose={() => setTesting(false)} /> : null}
    </>
  )
}
