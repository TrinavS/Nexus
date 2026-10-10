import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'
import { knowledgeSources } from '../data/integrations'

export default function Knowledge() {
  const toast = useToast()

  return (
    <>
      <PageHeading
        eyebrow="TEAM CONTEXT"
        title="Knowledge base"
        desc="Give agents approved business context so their work sounds like your team."
      >
        <button className="btn primary" onClick={() => toast('Knowledge source upload · Demo only')}>
          <Icon name="plus" /> Add source
        </button>
      </PageHeading>
      <DemoBanner />
      <div className="toolbar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input placeholder="Search sources…" />
        </label>
        <select className="select">
          <option>All sources</option>
          <option>Policies</option>
          <option>Playbooks</option>
        </select>
      </div>
      <div className="knowledge-grid">
        {knowledgeSources.map((x) => (
          <article className="card knowledge-card" key={x[0]}>
            <span className="agent-icon">
              <Icon name={x[3]} />
            </span>
            <h3>{x[0]}</h3>
            <p>{x[2]}</p>
            <div className="card-sub" style={{ marginTop: 11 }}>
              {x[1]}
            </div>
          </article>
        ))}
      </div>
    </>
  )
}
