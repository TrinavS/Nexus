import { useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'

// `to` makes the tile a link to the page behind the number.
export default function Metric({ label, value, note, icon, tag, to }) {
  const navigate = useNavigate()
  return (
    <div
      className="metric card"
      style={to ? { cursor: 'pointer' } : undefined}
      role={to ? 'link' : undefined}
      tabIndex={to ? 0 : undefined}
      onClick={to ? () => navigate(to) : undefined}
      onKeyDown={to ? (e) => e.key === 'Enter' && navigate(to) : undefined}
    >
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
