import { useApi } from '../../hooks/useApi'

export default function AudienceEditor({ audience, editable, onChange, preview }) {
  const { data: meta } = useApi('/api/marketing/meta')
  const toggle = (stage) => onChange({ ...audience, stages: audience.stages.includes(stage) ? audience.stages.filter((s) => s !== stage) : [...audience.stages, stage] })
  const left = preview?.leftOut

  return (
    <>
      <div className="mk-chips" role="group" aria-label="Stages">
        {(meta?.stages ?? []).map((s) => (
          <button key={s} className={'mk-chip' + (audience.stages.includes(s) ? ' on' : '')} disabled={!editable} aria-pressed={audience.stages.includes(s)} onClick={() => toggle(s)}>
            {s}
          </button>
        ))}
      </div>
      <div className="mk-note" style={{ marginBottom: 10 }}>
        {audience.stages.length ? 'Contacts in the selected stages.' : 'No stage selected: every open stage (everything except Lost).'}
      </div>
      <div className="mk-field" style={{ maxWidth: 320 }}>
        <label htmlFor="aud-owner">OWNER (OPTIONAL)</label>
        <input id="aud-owner" value={audience.owner} disabled={!editable} maxLength={60} placeholder="Only contacts owned by…" onChange={(e) => onChange({ ...audience, owner: e.target.value })} />
      </div>
      <div className="config-toggle" style={{ marginTop: 12, maxWidth: 420 }}>
        <span>Skip contacts already in a sales conversation</span>
        <span
          role="switch"
          aria-checked={audience.excludeActive}
          tabIndex={editable ? 0 : -1}
          className={'toggle ' + (audience.excludeActive ? 'on' : '')}
          style={editable ? undefined : { opacity: 0.6, pointerEvents: 'none' }}
          onClick={() => onChange({ ...audience, excludeActive: !audience.excludeActive })}
          onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), onChange({ ...audience, excludeActive: !audience.excludeActive }))}
        />
      </div>
      <div className="mk-aud" aria-live="polite">
        {!preview ? (
          'Counting…'
        ) : (
          <>
            <b>{preview.count} contact{preview.count === 1 ? '' : 's'}</b> would receive this.
            {preview.sample.length ? <> For example {preview.sample.map((s) => s.name).join(', ')}{preview.count > preview.sample.length ? '…' : ''}.</> : null}
            {left && (left.noEmail || left.optedOut || left.inConversation) ? (
              <div className="mk-note" style={{ marginTop: 4 }}>
                Left out: {[left.noEmail && `${left.noEmail} with no email`, left.optedOut && `${left.optedOut} unsubscribed`, left.inConversation && `${left.inConversation} in a sales conversation`].filter(Boolean).join(', ')}.
              </div>
            ) : null}
          </>
        )}
      </div>
    </>
  )
}
