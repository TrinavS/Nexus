// Renders children only once data has loaded; otherwise a short status line.
export default function LoadState({ loading, error, children }) {
  if (error) {
    return (
      <div className="card" style={{ padding: 24, color: '#b42318' }}>
        Couldn’t reach the Nexus backend: {error}
      </div>
    )
  }
  if (loading) return <div style={{ padding: 24, color: '#9097a5' }}>Loading…</div>
  return children
}
