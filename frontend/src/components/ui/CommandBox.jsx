import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

export default function CommandBox({ value, onChange, onStart, textareaRef }) {
  const toast = useToast()

  return (
    <div className="command-box">
      <div className="command-top">
        <div className="command-emblem">
          <Icon name="spark" />
        </div>
        <div className="command-area">
          <textarea
            ref={textareaRef}
            id="main-command"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                onStart(value)
              }
            }}
            placeholder="Ask Nexus to complete a business task…"
            rows={1}
            aria-label="Describe a task"
          />
        </div>
      </div>
      <div className="command-foot">
        <div className="command-tools">
          <button className="btn quiet small" onClick={() => toast('Attach a file · Demo only')}>
            <Icon name="plus" /> Add context
          </button>
          <span className="command-hint">Nexus will show its plan before taking action.</span>
        </div>
        <button className="btn primary small" onClick={() => onStart(value)}>
          Start a task <Icon name="arrow" size={13} />
        </button>
      </div>
    </div>
  )
}
