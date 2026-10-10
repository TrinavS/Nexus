import { CHANNEL_STYLE } from './inboxFormat'

export default function ChannelBadge({ channel, label, size = 24 }) {
  const [code, bg, fg] = CHANNEL_STYLE[channel] ?? ['?', '#eee', '#555']
  return (
    <span className="ib-ch" title={label} style={{ background: bg, color: fg, width: size, height: size, fontSize: size < 22 ? 7.5 : 8.5 }}>
      {code}
    </span>
  )
}

export function PriorityTag({ priority }) {
  return <span className={'ib-pri ' + priority}>{priority}</span>
}
