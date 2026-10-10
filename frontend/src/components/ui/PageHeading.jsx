export default function PageHeading({ eyebrow, title, desc, children }) {
  return (
    <div className="page-head">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{desc}</p>
      </div>
      <div className="head-actions">{children}</div>
    </div>
  )
}
