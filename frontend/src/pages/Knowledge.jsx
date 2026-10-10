import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'

export default function Knowledge() {
  const toast = useToast()
  const { data, loading, error } = useApi('/api/knowledge')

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
      <LoadState loading={loading} error={error}>
        <div className="knowledge-grid">
          {data?.sources.map((x) => (
            <article className="card knowledge-card" key={x.id}>
              <span className="agent-icon">
                <Icon name={x.icon} />
              </span>
              <h3>{x.name}</h3>
              <p>{x.desc}</p>
              <div className="card-sub" style={{ marginTop: 11 }}>
                {x.status}
              </div>
            </article>
          ))}
        </div>
      </LoadState>
    </>
  )
}
