export default function EvidenceList({ items = [] }) {
  if (!items?.length) return null
  return <div className="evidence-list" aria-label="Sources">
    <b>Sources</b>
    <ul>{items.map((item, index) => <li key={`${item.sourceType}:${item.sourceId}:${index}`}>
      <span>{item.sourceName}</span>
      {item.excerpt ? <blockquote>{item.excerpt}</blockquote> : null}
      {item.fields ? <small>{Object.entries(item.fields).filter(([, value]) => value !== null && value !== '').map(([key, value]) => `${key}: ${value}`).join(' · ')}</small> : null}
    </li>)}</ul>
  </div>
}
