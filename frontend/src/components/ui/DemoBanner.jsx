import Icon from '../../icons/Icon'

export default function DemoBanner({ iconName = 'spark', children }) {
  return (
    <div className="demo-banner">
      <Icon name={iconName} />
      {children || 'Demo workspace · All metrics, activity, and connection states shown are illustrative.'}
    </div>
  )
}
