import { useState } from 'react'
import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { nodes } from '../data/workflowNodes'

export default function Workflows() {
  const toast = useToast()
  const [selectedNode, setSelectedNode] = useState('AI Agent')
  const selected = nodes.find((n) => n.type === selectedNode) || nodes[2]

  return (
    <>
      <PageHeading
        eyebrow="AUTOMATION DESIGNER"
        title="Workflow builder"
        desc="Build transparent workflows by connecting triggers, AI reasoning, and human decisions."
      >
        <button className="btn" onClick={() => toast('Workflow test queued · Demo only')}>
          <Icon name="bolt" /> Test workflow
        </button>
        <button className="btn primary" onClick={() => toast('Workflow saved · Demo only')}>
          <Icon name="check" /> Save workflow
        </button>
      </PageHeading>

      <div className="workflow-layout">
        <section className="card workflow-canvas">
          <div className="canvas-toolbar">
            <div>
              <span className="card-title">Inbound lead qualification</span>
              <div className="card-sub">Draft · Last edited by Sarah Chen, 10:14 AM</div>
            </div>
            <button className="btn small">
              <Icon name="more" />
            </button>
          </div>
          <div className="canvas-grid">
            {nodes.map((n) => (
              <button
                key={n.type}
                className={'flow-node ' + (selectedNode === n.type ? 'selected' : '')}
                onClick={() => setSelectedNode(n.type)}
              >
                <span className={'agent-icon ' + n.color}>
                  <Icon name={n.icon} />
                </span>
                <span>
                  <span className="node-title">{n.name}</span>
                  <span className="node-detail">{n.detail}</span>
                </span>
                <span className="node-type">{n.type}</span>
              </button>
            ))}
          </div>
        </section>

        <aside className="card config-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <span className="agent-icon">
              <Icon name={selected.icon} />
            </span>
            <div>
              <h3>{selected.name}</h3>
              <div className="card-sub">{selected.type}</div>
            </div>
          </div>
          <div className="config-field">
            <label>STEP NAME</label>
            <input key={selected.type} defaultValue={selected.name} />
          </div>
          <div className="config-field">
            <label>INSTRUCTIONS</label>
            <textarea
              key={selected.type}
              defaultValue={
                selected.type === 'AI AGENT'
                  ? 'Review the customer message and CRM context. Classify the lead and draft a helpful response. Do not send without approval.'
                  : selected.detail + '. Use the configured demo workspace only.'
              }
            />
            <div className="config-help">Be specific about allowed actions and when to ask for a person.</div>
          </div>
          <div className="config-field">
            <label>APPROVAL RULE</label>
            <div className="config-toggle">
              <span>Require manager approval</span>
              <span className="toggle on"></span>
            </div>
          </div>
          <div className="config-field">
            <label>CONNECTED DATA</label>
            <select>
              <option>CRM demo workspace</option>
              <option>Email demo workspace</option>
            </select>
          </div>
          <div className="notice">
            Sensitive actions pause here until a manager explicitly approves. This workflow is a non-connected demo.
          </div>
        </aside>
      </div>
    </>
  )
}
