import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const TYPE_STYLE = {
  trigger: { label: 'TRIGGER', icon: 'mail', color: 'blue' },
  retrieval: { label: 'DATA RETRIEVAL', icon: 'search', color: '' },
  agent: { label: 'AI AGENT', icon: 'spark', color: '' },
  condition: { label: 'CONDITION', icon: 'filter', color: 'orange' },
  approval: { label: 'HUMAN APPROVAL', icon: 'shield', color: 'orange' },
  action: { label: 'ACTION', icon: 'send', color: 'green' },
}
const FIELDS = [
  ['discount_pct', 'Requested discount (%)'],
  ['annual_price', 'Customer annual price ($)'],
]
const OPS = ['>', '>=', '<', '<=', '==']
const SAMPLE = { company: 'Juniper Labs', from: 'priya@juniper.example', message: 'Hi, we’d like 22% off our annual renewal.' }

function NodeEditor({ node, onChange }) {
  const style = TYPE_STYLE[node.type]
  const setConfig = (patch) => onChange({ config: { ...node.config, ...patch } })

  return (
    <aside className="card config-card">
      <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
        <span className="agent-icon">
          <Icon name={style.icon} />
        </span>
        <div>
          <h3>{node.name || 'Untitled step'}</h3>
          <div className="card-sub">{style.label}</div>
        </div>
      </div>
      <div className="config-field">
        <label>STEP NAME</label>
        <input value={node.name} maxLength={80} onChange={(e) => onChange({ name: e.target.value })} />
      </div>
      <div className="config-field">
        <label>DESCRIPTION</label>
        <input value={node.detail} maxLength={160} onChange={(e) => onChange({ detail: e.target.value })} />
      </div>

      {node.type === 'agent' && (
        <div className="config-field">
          <label>INSTRUCTIONS</label>
          <textarea value={node.config.instructions} maxLength={1000} onChange={(e) => setConfig({ instructions: e.target.value })} />
          <div className="config-help">The customer’s message is treated as data. The discount figure is read by code, not by the model.</div>
        </div>
      )}

      {node.type === 'condition' && (
        <div className="config-field">
          <label>RULE</label>
          <select value={node.config.field} onChange={(e) => setConfig({ field: e.target.value })}>
            {FIELDS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
          <div style={{ display: 'flex', gap: 7, marginTop: 7 }}>
            <select value={node.config.op} onChange={(e) => setConfig({ op: e.target.value })} style={{ width: 70 }}>
              {OPS.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
            <input
              type="number"
              value={node.config.value}
              onChange={(e) => setConfig({ value: e.target.value === '' ? '' : Number(e.target.value) })}
            />
          </div>
          <div className="config-help">When the rule is met the next step runs. When it isn’t, that step is skipped.</div>
        </div>
      )}

      {node.type === 'approval' && (
        <>
          <div className="config-field">
            <label>APPROVAL RULE</label>
            <div className="config-toggle">
              <span>Require manager approval</span>
              <span
                role="switch"
                aria-checked={node.config.required}
                tabIndex={0}
                className={'toggle ' + (node.config.required ? 'on' : '')}
                onClick={() => setConfig({ required: !node.config.required })}
                onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && setConfig({ required: !node.config.required })}
              ></span>
            </div>
          </div>
          <div className="config-field">
            <label>NOTE FOR THE REVIEWER</label>
            <input value={node.config.note} maxLength={200} onChange={(e) => setConfig({ note: e.target.value })} />
          </div>
        </>
      )}

      {node.type === 'retrieval' && (
        <div className="config-field">
          <label>CONNECTED DATA</label>
          <select value="crm" disabled>
            <option value="crm">CRM demo workspace</option>
          </select>
        </div>
      )}

      <div className="notice">
        Replies over the 15% discount limit always need a manager before they are sent, even if this workflow has no approval step.
      </div>
    </aside>
  )
}

export default function Workflows() {
  const toast = useToast()
  const navigate = useNavigate()
  const { data: list, loading, error } = useApi('/api/workflows/')
  const workflowId = list?.workflows[0]?.id
  const { data: wf } = useApi(workflowId ? '/api/workflows/' + workflowId : null)
  const { data: runs } = useApi(workflowId ? `/api/workflows/${workflowId}/runs` : null)

  const [edits, setEdits] = useState({}) // node id -> unsaved changes
  const [selectedId, setSelectedId] = useState(null)
  const [testOpen, setTestOpen] = useState(false)
  const [test, setTest] = useState(SAMPLE)
  const [busy, setBusy] = useState(false)

  const nodes = (wf?.nodes ?? []).map((n) => ({ ...n, ...edits[n.id], config: { ...n.config, ...edits[n.id]?.config } }))
  const selected = nodes.find((n) => n.id === selectedId) || nodes[2] || nodes[0]
  const dirty = Object.keys(edits).length > 0

  function change(id, patch) {
    setEdits((prev) => ({ ...prev, [id]: { ...prev[id], ...patch, config: { ...prev[id]?.config, ...patch.config } } }))
  }

  async function save() {
    try {
      await api('/api/workflows/' + wf.id, { method: 'PUT', body: JSON.stringify({ nodes }) })
      setEdits({})
      window.dispatchEvent(new Event('nexus:changed'))
      return true
    } catch (e) {
      toast('Couldn’t save: ' + e.message)
      return false
    }
  }

  async function onSave() {
    if (await save()) toast('Workflow saved.')
  }

  async function runTest() {
    setBusy(true)
    try {
      if (dirty && !(await save())) return
      const { taskId } = await api(`/api/workflows/${wf.id}/runs`, { method: 'POST', body: JSON.stringify(test) })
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
        eyebrow="AUTOMATION DESIGNER"
        title="Workflow builder"
        desc="Build transparent workflows by connecting triggers, AI reasoning, and human decisions."
      >
        <button className="btn" onClick={() => setTestOpen((o) => !o)} disabled={!wf}>
          <Icon name="bolt" /> Test workflow
        </button>
        <button className="btn primary" onClick={onSave} disabled={!dirty}>
          <Icon name="check" /> Save workflow
        </button>
      </PageHeading>

      <LoadState loading={loading || (!!workflowId && !wf)} error={error}>
        {wf && selected ? (
          <>
            {testOpen ? (
              <section className="card" style={{ padding: 16, marginBottom: 14 }}>
                <div className="section-heading">
                  <div>
                    <h2>Test with a sample inquiry</h2>
                    <p>Runs the {dirty ? 'edited' : 'saved'} workflow with demo data. Nothing leaves this workspace.</p>
                  </div>
                </div>
                <div className="config-field">
                  <label>COMPANY</label>
                  <input value={test.company} maxLength={80} onChange={(e) => setTest({ ...test, company: e.target.value })} />
                </div>
                <div className="config-field">
                  <label>FROM</label>
                  <input value={test.from} maxLength={120} onChange={(e) => setTest({ ...test, from: e.target.value })} />
                </div>
                <div className="config-field">
                  <label>MESSAGE</label>
                  <textarea value={test.message} maxLength={1000} onChange={(e) => setTest({ ...test, message: e.target.value })} />
                </div>
                <button className="btn primary small" onClick={runTest} disabled={busy || !test.company.trim() || !test.message.trim()}>
                  {busy ? 'Starting…' : 'Run test'} <Icon name="arrow" size={11} />
                </button>
              </section>
            ) : null}

            <div className="workflow-layout">
              <section className="card workflow-canvas">
                <div className="canvas-toolbar">
                  <div>
                    <span className="card-title">{wf.name}</span>
                    <div className="card-sub">
                      {wf.status} · Last edited by {wf.updatedBy}, {wf.updated}
                      {dirty ? ' · Unsaved changes' : ''}
                    </div>
                  </div>
                </div>
                <div className="canvas-grid">
                  {nodes.map((n) => {
                    const style = TYPE_STYLE[n.type]
                    return (
                      <button
                        key={n.id}
                        className={'flow-node ' + (selected.id === n.id ? 'selected' : '')}
                        onClick={() => setSelectedId(n.id)}
                      >
                        <span className={'agent-icon ' + style.color}>
                          <Icon name={style.icon} />
                        </span>
                        <span>
                          <span className="node-title">{n.name}</span>
                          <span className="node-detail">{n.detail}</span>
                        </span>
                        <span className="node-type">{style.label}</span>
                      </button>
                    )
                  })}
                </div>
                {runs?.runs.length ? (
                  <div style={{ marginTop: 16 }}>
                    <div className="info-label">RECENT RUNS</div>
                    {runs.runs.slice(0, 5).map((r) => (
                      <div
                        key={r.id}
                        onClick={() => navigate('/command?task=' + r.id)}
                        style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 0', cursor: 'pointer', fontSize: 10 }}
                      >
                        <Badge status={r.status} />
                        <span style={{ flex: 1 }}>{r.name}</span>
                        <span style={{ color: '#9097a5' }}>{r.started}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </section>

              <NodeEditor key={selected.id} node={selected} onChange={(patch) => change(selected.id, patch)} />
            </div>
          </>
        ) : null}
      </LoadState>
    </>
  )
}
