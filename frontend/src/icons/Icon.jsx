import { iconPaths } from './iconPaths'

export default function Icon({ name, size = 16, strokeWidth = 1.7 }) {
  const inner = iconPaths[name] || iconPaths.spark
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: inner }}
    />
  )
}
