import { statusClass } from '../../utils/status'

export default function Badge({ status }) {
  return <span className={'status ' + statusClass(status)}>{status}</span>
}
