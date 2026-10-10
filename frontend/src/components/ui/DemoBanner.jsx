import Icon from '../../icons/Icon'

export default function DemoBanner({ iconName = 'spark', children }) {
  return (
    <div className="demo-banner">
      <Icon name={iconName} />
      {children || 'Demo workspace · Connectors are simulated, so nothing leaves this workspace. Every number and event shown comes from work you run here.'}
    </div>
  )
}
