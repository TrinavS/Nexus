import Icon from '../../icons/Icon'

export default function Metric({ label, value, note, icon, tag }) {
  return (
    <div className="metric card">
      <div className="metric-top">
        <span>{label}</span>
        <span className="metric-icon">
          <Icon name={icon} />
        </span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-note">
        {tag}
        {tag ? ' ' : ''}
        {note}
      </div>
    </div>
  )
}
