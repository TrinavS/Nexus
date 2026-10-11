import { useEffect, useRef, useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import ChannelBadge, { PriorityTag } from './ChannelBadge'
import { STATUS_LABEL } from './inboxFormat'
import EvidenceList from '../ui/EvidenceList'

const changed = () => window.dispatchEvent(new Event('nexus:changed'))

export default function Thread({ c, onStatus, emailTransport }) {
  const toast = useToast()
  const [mode, setMode] = useState('reply')
  const [text, setText] = useState('')
  const [fromAi, setFromAi] = useState(null)   // who wrote the draft currently in the box
  const [draftEvidence, setDraftEvidence] = useState([])
  const [busy, setBusy] = useState('')
  const box = useRef(null)

  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight   // only the thread scrolls, never the page
  }, [c.id, c.messages.length])

  async function draft() {
    setBusy('draft')
    try {
      const r = await api(`/api/inbox/conversations/${c.id}/draft`, { method: 'POST' })
      setText(r.draft)
      setFromAi(r.by)
      setDraftEvidence(r.evidence || [])
      setMode('reply')
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy('')
    }
  }

  async function send() {
    setBusy('send')
    try {
      const path = mode === 'note' ? 'notes' : 'reply'
      const body = mode === 'note' ? { body: text } : { body: text, aiDrafted: !!fromAi, humanReviewed: !!fromAi }
      await api(`/api/inbox/conversations/${c.id}/${path}`, { method: 'POST', body: JSON.stringify(body) })
      setText('')
      setFromAi(null)
      setDraftEvidence([])
      toast(mode === 'note' ? 'Note added. Only your team can see it.' : c.channel === 'email' ? 'Email accepted by SMTP.' : 'Reply sent (simulated).')
      changed()
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy('')
    }
  }

  const resolved = c.status === 'resolved'
  const paused = c.channel === 'whatsapp' || c.channel === 'messenger'
  return (
    <section className="ib-thread card">
      <header className="ib-thread-head">
        <ChannelBadge channel={c.channel} label={c.channelLabel} size={30} />
        <div className="ib-grow">
          <h2>{c.customerName}</h2>
          <div className="crm-sub">
            {c.channelLabel} · {c.handle}
            {c.subject ? ` · ${c.subject}` : ''}
          </div>
        </div>
        <PriorityTag priority={c.priority} />
        <span className={'status ' + (resolved ? 'complete' : c.status === 'pending' ? 'pending' : 'progress')}>{STATUS_LABEL[c.status]}</span>
        <button className="btn small" onClick={() => onStatus(resolved ? 'open' : 'resolved')}>
          <Icon name={resolved ? 'undo' : 'check'} /> {resolved ? 'Reopen' : 'Resolve'}
        </button>
      </header>

      <div className="ib-msgs" aria-live="polite" ref={box}>
        {c.messages.map((m) =>
          m.direction === 'note' ? (
            <div className={'ib-note' + (m.author === 'Nexus' ? ' system' : '')} key={m.id}>
              <b>{m.author === 'Nexus' ? 'Nexus' : `Internal note · ${m.author}`}</b>
              {m.body}
              <small>{m.ago}</small>
            </div>
          ) : (
            <div className={'ib-msg ' + m.direction} key={m.id}>
              <div className="ib-bubble">{m.body}</div>
              <small>
                    {m.author} · {m.ago}
                {m.aiDrafted ? ' · Template draft reviewed by a person' : ''}
              </small>
                  {m.aiDrafted ? <EvidenceList items={m.evidence} /> : null}
            </div>
          ),
        )}
      </div>

      <footer className="ib-composer">
        <div className="crm-seg" role="tablist">
          <button role="tab" aria-selected={mode === 'reply'} className={mode === 'reply' ? 'on' : ''} onClick={() => setMode('reply')}>
            <Icon name="send" size={12} /> Reply to customer
          </button>
          <button role="tab" aria-selected={mode === 'note'} className={mode === 'note' ? 'on' : ''} onClick={() => setMode('note')}>
            <Icon name="file" size={12} /> Internal note
          </button>
        </div>
        {fromAi ? <EvidenceList items={draftEvidence} /> : null}
        {resolved && mode === 'reply' ? (
          <div className="ib-resolved">This conversation is resolved. Reopen it to reply.</div>
        ) : paused && mode === 'reply' ? (
          <div className="ib-resolved">{c.channel === 'whatsapp' ? 'WhatsApp' : 'Facebook Messenger'} is paused. Replies are disabled.</div>
        ) : (
          <>
            <textarea
              className={mode === 'note' ? 'note' : ''}
              value={text}
              maxLength={4000}
              onChange={(e) => {
                setText(e.target.value)
                if (!e.target.value) setFromAi(null)
              }}
              placeholder={mode === 'note' ? 'Write a note for your team. The customer never sees it.' : `Reply on ${c.channelLabel}…`}
              aria-label={mode === 'note' ? 'Internal note' : 'Reply'}
            />
            <div className="ib-composer-foot">
              <span className="crm-sub">
                {mode === 'note'
                  ? 'Private to your team'
                  : fromAi
                    ? `Draft by ${fromAi}. Check it before sending.`
                    : c.channel === 'email'
                      ? emailTransport?.configured
                        ? 'Email replies are submitted through SMTP.'
                        : emailTransport?.smtpConfigured && !emailTransport?.channelEnabled
                          ? 'Switch on the Email connector to send replies.'
                          : 'Configure SMTP in the backend to send email replies.'
                      : 'Sending is simulated. Nothing leaves Nexus.'}
              </span>
              <span className="ib-grow" />
              {mode === 'reply' ? (
                <button className="btn small" onClick={draft} disabled={!!busy}>
                  <Icon name="spark" /> {busy === 'draft' ? 'Preparing…' : 'Draft safe reply'}
                </button>
              ) : null}
              <button className="btn primary small" onClick={send} disabled={!!busy || !text.trim()}>
                <Icon name={mode === 'note' ? 'plus' : 'send'} /> {busy === 'send' ? 'Saving…' : mode === 'note' ? 'Add note' : 'Send reply'}
              </button>
            </div>
          </>
        )}
      </footer>
    </section>
  )
}
