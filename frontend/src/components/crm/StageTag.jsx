import { STAGE_STYLE } from './crmFormat'

export default function StageTag({ stage }) {
  const [bg, fg] = STAGE_STYLE[stage] ?? STAGE_STYLE.Lost
  return (
    <span className="crm-tag" style={{ background: bg, color: fg }}>
      {stage}
    </span>
  )
}
