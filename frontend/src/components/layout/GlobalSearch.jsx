import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useAuth } from '../../auth/context'
import { pages } from '../../data/navigation'
import Icon from '../../icons/Icon'

const MIN = 2
const DEBOUNCE_MS = 180
const RECENT_KEY = 'nexus.recentSearches'

// Where each kind of result opens.
const LINKS = {
  contact: (ref) => '/crm/' + ref,
  conversation: (ref) => '/inbox?c=' + ref,
  order: (ref) => '/orders?order=' + ref,
  task: (ref) => '/command?task=' + ref,
  campaign: (ref) => '/marketing/' + ref,
  webinar: (ref) => '/webinars/' + ref,
  workflow: (ref) => '/workflows?wf=WF-' + ref,
  invoice: () => '/billing',
  team_task: (ref) => '/team?task=' + ref,
  product: () => '/inventory',
}
const ICONS = { contact: 'users', conversation: 'chat', order: 'file', task: 'spark', campaign: 'mail', webinar: 'calendar', workflow: 'workflow', invoice: 'rupee', team_task: 'tasks', product: 'inventory', page: 'arrow' }

function readRecent() {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]').filter((s) => typeof s === 'string').slice(0, 5)
  } catch {
    return []
  }
}

function saveRecent(q) {
  try {
    const next = [q, ...readRecent().filter((s) => s.toLowerCase() !== q.toLowerCase())].slice(0, 5)
    localStorage.setItem(RECENT_KEY, JSON.stringify(next))
  } catch {
    /* private mode: recent searches just aren't remembered */
  }
}

// The matched part of a title in bold, so it is obvious why a result is there.
function Highlight({ text, query }) {
  const q = query.trim()
  const at = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1
  if (at < 0) return text
  return (
    <>
      {text.slice(0, at)}
      <mark>{text.slice(at, at + q.length)}</mark>
      {text.slice(at + q.length)}
    </>
  )
}

export default function GlobalSearch() {
  const navigate = useNavigate()
  const auth = useAuth()
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState(null) // the latest answered search: { query, groups }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [active, setActive] = useState(0)
  const [recent, setRecent] = useState([])
  const inputRef = useRef(null)
  const boxRef = useRef(null)
  const seq = useRef(0)

  const q = query.trim()
  const searching = q.length >= MIN

  // Pages whose name matches ("billing" -> Billing): a shortcut, found without asking the server.
  const pageHits = useMemo(() => {
    if (!searching) return []
    return pages.filter((p) => (!p.permission || auth.can(p.permission)) && p.label.toLowerCase().includes(q.toLowerCase())).slice(0, 3)
  }, [q, searching, auth])

  // Ask the server, a moment after typing stops; an older answer arriving late is ignored.
  useEffect(() => {
    if (!searching) return undefined
    const mine = ++seq.current
    const timer = setTimeout(() => {
      api('/api/search/?q=' + encodeURIComponent(q))
        .then((data) => {
          if (mine !== seq.current) return
          setResult(data)
          setError('')
          setBusy(false)
        })
        .catch((e) => {
          if (mine !== seq.current) return
          setError(e.message)
          setBusy(false)
        })
    }, DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [q, searching])

  // Typing (or clearing) is where the search state is reset: the old answer stays on screen until the new one arrives.
  function change(next) {
    setQuery(next)
    setActive(0)
    setError('')
    setBusy(next.trim().length >= MIN)
  }

  // Everything selectable, in the order it is drawn: page shortcuts, then each group's results (or recent searches when the box is empty).
  const rows = useMemo(() => {
    if (!searching) return recent.map((text) => ({ type: 'recent', key: 'r:' + text, text }))
    const out = pageHits.map((p, i) => ({ type: 'page', key: 'p:' + p.id, label: p.label, to: p.path, header: i === 0 ? 'Go to' : null }))
    for (const g of result?.groups ?? []) {
      g.items.forEach((item, i) => out.push({ type: 'result', key: `${g.kind}:${item.ref}`, kind: g.kind, group: g.label, item, to: (LINKS[g.kind] || (() => '/'))(item.ref), header: i === 0 ? g.label : null }))
    }
    return out
  }, [searching, recent, pageHits, result])

  // Cmd/Ctrl+K from anywhere, and clicking away closes the list.
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        inputRef.current?.focus()
        setOpen(true)
      }
    }
    const away = (e) => boxRef.current && !boxRef.current.contains(e.target) && setOpen(false)
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', away)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', away)
    }
  }, [])

  function pick(row) {
    if (!row) return
    if (row.type === 'recent') {
      change(row.text)
      inputRef.current?.focus()
      return
    }
    if (q) saveRecent(q)
    setOpen(false)
    change('')
    inputRef.current?.blur()
    navigate(row.to)
  }

  function onKeyDown(e) {
    if (e.key === 'Escape') {
      if (query) change('')
      else {
        setOpen(false)
        inputRef.current?.blur()
      }
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      setOpen(true)
      if (rows.length) setActive((a) => (Math.min(a, rows.length - 1) + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      pick(rows[current])
    }
  }

  const showList = open && (searching || recent.length > 0)
  const current = Math.min(active, Math.max(rows.length - 1, 0))

  return (
    <div className="gs" ref={boxRef}>
      <label className="global-search">
        <Icon name="search" size={15} />
        <input
          ref={inputRef}
          id="global-search"
          role="combobox"
          aria-expanded={showList}
          aria-controls="gs-list"
          aria-activedescendant={showList && rows[current] ? 'gs-' + rows[current].key : undefined}
          aria-autocomplete="list"
          autoComplete="off"
          value={query}
          placeholder="Search people, orders, tasks, pages…"
          aria-label="Search the workspace"
          onChange={(e) => {
            change(e.target.value)
            setOpen(true)
            setRecent(readRecent())
          }}
          onFocus={() => {
            setOpen(true)
            setRecent(readRecent())
          }}
          onKeyDown={onKeyDown}
        />
        {query ? (
          <button type="button" className="gs-clear" aria-label="Clear the search" onClick={() => (change(''), inputRef.current?.focus())}>
            <Icon name="close" size={12} />
          </button>
        ) : (
          <span className="gs-kbd">⌘ K</span>
        )}
      </label>

      {showList ? (
        <div className="gs-pop" id="gs-list" role="listbox" aria-label="Search results">
          {!searching ? <div className="gs-head">Recent searches</div> : null}
          {rows.map((row, i) => {
            return (
              <div key={row.key}>
                {row.header ? <div className="gs-head">{row.header}</div> : null}
                <button
                  id={'gs-' + row.key}
                  type="button"
                  role="option"
                  aria-selected={i === current}
                  className={'gs-row' + (i === current ? ' on' : '')}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => pick(row)}
                >
                  <span className="gs-ico">
                    <Icon name={row.type === 'recent' ? 'clock' : ICONS[row.kind || 'page']} size={14} />
                  </span>
                  <span className="gs-text">
                    {row.type === 'result' ? (
                      <>
                        <b>
                          <Highlight text={row.item.title || 'Untitled'} query={q} />
                        </b>
                        {row.item.subtitle ? <small>{row.item.subtitle}</small> : null}
                      </>
                    ) : row.type === 'page' ? (
                      <b>
                        <Highlight text={row.label} query={q} />
                      </b>
                    ) : (
                      <b>{row.text}</b>
                    )}
                  </span>
                  {row.type === 'result' && row.item.meta ? <span className="gs-meta">{row.item.meta}</span> : null}
                </button>
              </div>
            )
          })}
          {searching && busy && !rows.length ? <div className="gs-note">Searching…</div> : null}
          {searching && !busy && !error && !rows.length ? (
            <div className="gs-note">
              <b>No matches for “{q}”</b>
              <span>Try a name, company, email, order number or task ID.</span>
            </div>
          ) : null}
          {error ? <div className="gs-note bad">Couldn’t search: {error}</div> : null}
          {searching && result?.groups?.some((g) => g.more) ? <div className="gs-foot">Showing the best matches. Type more to narrow them down.</div> : null}
        </div>
      ) : null}
    </div>
  )
}
