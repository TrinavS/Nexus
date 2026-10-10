import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { RUN_STATUS } from './flowTree'
import { RunDrawer, RunRows } from './RunLog'

const FILTERS = ['', 'running', 'waiting', 'completed', 'failed', 'cancelled', 'rejected']

// Every run of every automation, newest first.
export default function ExecutionLog({ onBack }) {
  const toast = useToast()
  const [status, setStatus] = useState('')
  const [open, setOpen] = useState(null)
  const { data } = useApi('/api/workflows/runs?limit=100' + (status ? '&status=' + status : ''), { until: () => false, intervalMs: 3000 })
  const { data: cat } = useApi('/api/workflows/catalog')
  const runs = data?.runs ?? []
  const counts = data?.counts ?? {}

  async function advance(minutes) {
    try {
      const r = await api('/api/workflows/simulate/advance', { method: 'POST', body: JSON.stringify({ minutes }) })
      toast(r.message)
      window.dispatchEvent(new Event('nexus:changed'))
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <section className="card wf-panel">
        <div className="au-log-head">
          <div>
            <h2>Execution log</h2>
            <p>Every automation run, newest first. Click one to see each step, retry and result.</p>
          </div>
          <button className="btn small" onClick={onBack}>
            <Icon name="workflow" /> Back to the builder
          </button>
        </div>
        <div className="au-filters" role="group" aria-label="Filter by status">
          {FILTERS.map((f) => (
            <button key={f} className={status === f ? 'on' : ''} onClick={() => setStatus(f)}>
              {f ? RUN_STATUS[f] : 'All'}
              {f && counts[f] ? <span className="count-pill">{counts[f]}</span> : null}
            </button>
          ))}
        </div>
        {runs.length === 0 ? <div className="wf-empty">No runs{status ? ` that are ${RUN_STATUS[status].toLowerCase()}` : ' yet'}.</div> : <RunRows runs={runs} showWorkflow onOpen={setOpen} />}
      </section>
      {cat?.simulate ? (
        <section className="card wb-clock" style={{ marginTop: 14 }}>
          <div>
            <b style={{ fontSize: 11 }}>Test clock</b>
            <p>Delays, retries and schedules wait for real time. Jump ahead to see them happen now.</p>
          </div>
          <div className="btns">
            {[[5, '+5 min'], [60, '+1 hour'], [1440, '+1 day']].map(([m, label]) => (
              <button key={m} className="btn" onClick={() => advance(m)}>
                <Icon name="clock" /> {label}
              </button>
            ))}
          </div>
        </section>
      ) : null}
      {open ? <RunDrawer runId={open} onClose={() => setOpen(null)} /> : null}
    </>
  )
}
