import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'
import { useToast } from '../context/toast'
import { useAuth } from '../auth/context'

function changed() {
  window.dispatchEvent(new Event('nexus:changed'))
}

function formatDate(value, options = { month: 'short', day: 'numeric' }) {
  if (!value) return 'No deadline'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString(undefined, options)
}

function isOverdue(task) {
  return task.dueAt && task.status !== 'done' && new Date(task.dueAt).getTime() < Date.now()
}

function initials(name = '') {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase()
}

function TaskModal({ members, onClose, onSaved }) {
  const [form, setForm] = useState({ title: '', description: '', priority: 'medium', dueAt: '', assigneeId: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }))

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/api/team/tasks', { method: 'POST', body: JSON.stringify({ ...form, assigneeId: form.assigneeId || null, dueAt: form.dueAt || null }) })
      changed()
      onSaved()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="team-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="team-modal" role="dialog" aria-modal="true" aria-labelledby="new-team-task-title">
        <div className="team-modal-head">
          <div><span className="team-kicker">TEAM WORK</span><h2 id="new-team-task-title">Create a task</h2></div>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
        </div>
        <form onSubmit={submit}>
          <label className="team-field">Task name<input autoFocus required maxLength={160} value={form.title} onChange={set('title')} placeholder="e.g. Prepare the weekly operations report" /></label>
          <label className="team-field">Details<textarea maxLength={4000} rows={3} value={form.description} onChange={set('description')} placeholder="Add context, links, or a clear definition of done" /></label>
          <div className="team-form-row">
            <label className="team-field">Priority<select value={form.priority} onChange={set('priority')}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
            <label className="team-field">Due date<input type="datetime-local" value={form.dueAt} onChange={set('dueAt')} /></label>
          </div>
          <label className="team-field">Assign to<select value={form.assigneeId} onChange={set('assigneeId')}><option value="">Unassigned</option>{members.filter((member) => member.active).map((member) => <option key={member.id} value={member.id}>{member.name} · {member.role}</option>)}</select></label>
          {error ? <div className="team-form-error">{error}</div> : null}
          <div className="team-modal-actions"><button type="button" className="btn" onClick={onClose}>Cancel</button><button type="submit" className="btn primary" disabled={busy}><Icon name="plus" />{busy ? 'Creating…' : 'Create task'}</button></div>
        </form>
      </section>
    </div>
  )
}

function MemberModal({ onClose, onSaved }) {
  const [form, setForm] = useState({ name: '', email: '', role: 'Team member' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }))
  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/api/team/members', { method: 'POST', body: JSON.stringify(form) })
      changed()
      onSaved()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="team-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="team-modal team-member-modal" role="dialog" aria-modal="true" aria-labelledby="add-member-title">
        <div className="team-modal-head"><div><span className="team-kicker">PEOPLE</span><h2 id="add-member-title">Add a teammate</h2></div><button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="close" /></button></div>
        <form onSubmit={submit}>
          <label className="team-field">Full name<input autoFocus required maxLength={100} value={form.name} onChange={set('name')} placeholder="Name" /></label>
          <label className="team-field">Work email<input type="email" maxLength={180} value={form.email} onChange={set('email')} placeholder="name@company.com" /></label>
          <label className="team-field">Role<input required maxLength={80} value={form.role} onChange={set('role')} placeholder="Operations" /></label>
          {error ? <div className="team-form-error">{error}</div> : null}
          <div className="team-modal-actions"><button type="button" className="btn" onClick={onClose}>Cancel</button><button type="submit" className="btn primary" disabled={busy}>{busy ? 'Adding…' : 'Add teammate'}</button></div>
        </form>
      </section>
    </div>
  )
}

function TaskDetail({ taskId, members, onClose }) {
  const toast = useToast()
  const { data: task, loading, error } = useApi(taskId ? `/api/team/tasks/${taskId}` : null)
  const [comment, setComment] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const close = (event) => event.key === 'Escape' && onClose()
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [onClose])

  async function update(patch) {
    try {
      await api(`/api/team/tasks/${taskId}`, { method: 'PATCH', body: JSON.stringify(patch) })
      changed()
      toast('Task updated')
    } catch (e) { toast(e.message) }
  }

  async function submitComment(event) {
    event.preventDefault()
    if (!comment.trim()) return
    setBusy(true)
    try {
      await api(`/api/team/tasks/${taskId}/comments`, { method: 'POST', body: JSON.stringify({ body: comment.trim() }) })
      setComment('')
      changed()
    } catch (e) { toast(e.message) } finally { setBusy(false) }
  }

  async function requestApproval() {
    setBusy(true)
    try {
      await api(`/api/team/tasks/${taskId}/approval`, { method: 'POST', body: JSON.stringify({ note }) })
      setNote('')
      changed()
      toast('Sent to the approval queue')
    } catch (e) { toast(e.message) } finally { setBusy(false) }
  }

  async function decide(decision) {
    if (!task?.pendingApproval) return
    setBusy(true)
    try {
      await api(`/api/team/approvals/${task.pendingApproval.id}/${decision}`, { method: 'POST', body: JSON.stringify({ note }) })
      setNote('')
      changed()
      toast(decision === 'approve' ? 'Task approved and completed' : 'Task sent back to in progress')
    } catch (e) { toast(e.message) } finally { setBusy(false) }
  }

  return (
    <div className="team-drawer-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <aside className="team-drawer" role="dialog" aria-modal="true" aria-label="Task details">
        <div className="team-drawer-top"><div><span className="team-kicker">TASK DETAILS</span><h2>{task?.title || (loading ? 'Loading task…' : 'Task')}</h2><span className="team-id">TASK-{taskId}</span></div><button className="icon-btn" onClick={onClose} aria-label="Close task details"><Icon name="close" /></button></div>
        <LoadState loading={loading} error={error}>
          {task ? <>
            <p className="team-detail-description">{task.description || 'No extra details have been added.'}</p>
            <div className="team-detail-fields">
              <label>Status<select value={task.status} onChange={(event) => update({ status: event.target.value })}><option value="todo">To do</option><option value="in_progress">In progress</option><option value="in_review">In review</option><option value="done">Done</option></select></label>
              <label>Priority<select value={task.priority} onChange={(event) => update({ priority: event.target.value })}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
              <label>Assignee<select value={task.assignee?.id || ''} onChange={(event) => update({ assigneeId: event.target.value || null })}><option value="">Unassigned</option>{members.filter((member) => member.active).map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}</select></label>
              <label>Due date<input type="datetime-local" value={task.dueAt || ''} onChange={(event) => update({ dueAt: event.target.value || null })} /></label>
            </div>
            <div className="team-detail-meta">Created by {task.createdBy} · {task.source}{task.completedAt ? ` · Completed ${formatDate(task.completedAt)}` : ''}</div>

            {task.pendingApproval ? <section className="team-review-box"><div className="team-review-title"><Icon name="shield" /> Waiting for approval</div><p>{task.pendingApproval.note || 'No request note was added.'}</p><textarea value={note} onChange={(event) => setNote(event.target.value)} maxLength={600} placeholder="Decision note (optional)" /><div className="team-review-actions"><button className="btn" disabled={busy} onClick={() => decide('reject')}>Send back</button><button className="btn success" disabled={busy} onClick={() => decide('approve')}>Approve & complete</button></div></section>
              : task.status !== 'done' ? <section className="team-request-review"><div><strong>Ready for sign-off?</strong><span>Move this task to the human approval queue.</span></div><textarea value={note} onChange={(event) => setNote(event.target.value)} maxLength={600} placeholder="Add a note for the reviewer (optional)" /><button className="btn" disabled={busy} onClick={requestApproval}><Icon name="shield" /> Request approval</button></section> : null}

            <section className="team-comments"><div className="section-heading"><div><h3>Comments</h3><p>Use @name to notify a teammate.</p></div><span className="team-comment-count">{task.comments.length}</span></div>
              <form className="team-comment-form" onSubmit={submitComment}><textarea value={comment} onChange={(event) => setComment(event.target.value)} maxLength={2000} placeholder="Leave an update or mention @Maya Patel…" /><div><span> {members.filter((member) => member.active).map((member) => `@${member.name}`).join(' · ')}</span><button className="btn primary small" disabled={busy || !comment.trim()}><Icon name="send" /> Send</button></div></form>
              <div className="team-comment-list">{task.comments.length ? task.comments.map((item) => <article className="team-comment" key={item.id}><span className="avatar purple">{initials(item.author)}</span><div><div className="team-comment-head"><strong>{item.author}</strong><span>{item.ago}</span></div><p>{item.body}</p></div></article>) : <div className="team-empty-inline">No comments yet. Add the first update.</div>}</div>
            </section>
          </> : null}
        </LoadState>
      </aside>
    </div>
  )
}

function WorkloadPanel({ members }) {
  const busiest = Math.max(...members.filter((m) => m.active).map((m) => m.openTasks), 1)
  return (
    <section className="card team-panel team-workload">
      <div className="section-heading"><div><h2>Team workload</h2><p>Open work by owner</p></div><Icon name="users" /></div>
      <div className="team-workload-list">{members.filter((member) => member.active).map((member) => <div className="team-workload-row" key={member.id}><span className="avatar purple">{member.initials}</span><div className="team-workload-person"><div><strong>{member.name}</strong><small>{member.role}</small></div><span>{member.openTasks} open</span><div className="team-workload-track"><i style={{ width: `${Math.max(member.openTasks ? 7 : 0, member.openTasks / busiest * 100)}%` }} /></div><small className="team-workload-foot">{member.overdueTasks ? <b>{member.overdueTasks} overdue</b> : 'On track'} · {member.completedTasks} completed</small></div></div>)}{members.filter((member) => member.active).length === 0 ? <div className="team-empty-inline">Add your first teammate to see workload.</div> : null}</div>
    </section>
  )
}

function CompletionPanel({ completion = [] }) {
  const max = Math.max(...completion.map((day) => day.count), 1)
  return <section className="card team-panel team-completion"><div className="section-heading"><div><h2>Completion trend</h2><p>Tasks completed over the last 7 days</p></div><span className="team-trend-total">{completion.reduce((sum, day) => sum + day.count, 0)}<small> this week</small></span></div><div className="team-chart" role="img" aria-label="Tasks completed per day over the last seven days">{completion.map((day) => <div className="team-chart-day" key={day.date} title={`${day.count} completed`}><div className="team-chart-bar-wrap"><i style={{ height: `${day.count ? Math.max(day.count / max * 100, 8) : 2}%` }} /></div><strong>{day.count}</strong><span>{day.label}</span></div>)}</div></section>
}

function TaskRows({ tasks, onOpen }) {
  return <div className="table-wrap"><table className="team-task-table"><thead><tr><th>TASK</th><th>OWNER</th><th>PRIORITY</th><th>DEADLINE</th><th>STATUS</th><th /></tr></thead><tbody>{tasks.map((task) => <tr key={task.id} onClick={() => onOpen(task.id)} tabIndex={0} onKeyDown={(event) => event.key === 'Enter' && onOpen(task.id)}>
    <td><div className="team-task-cell"><strong>{task.title}</strong><span>{task.description || task.source}{task.source.startsWith('AI agent') ? <i className="team-ai-tag"><Icon name="spark" /> AI task</i> : null}</span></div></td>
    <td>{task.assignee ? <span className="team-owner"><span className="avatar purple">{task.assignee.initials}</span>{task.assignee.name}</span> : <span className="team-unassigned">Unassigned</span>}</td>
    <td><span className={`team-priority ${task.priority}`}>{task.priority}</span></td>
    <td><span className={isOverdue(task) ? 'team-overdue' : 'team-deadline'}>{isOverdue(task) ? 'Overdue · ' : ''}{formatDate(task.dueAt)}</span></td>
    <td><span className={`team-task-status ${task.status}`}>{task.status.replace('_', ' ')}</span></td>
    <td><span className="team-row-meta">{task.commentsCount ? <><Icon name="chat" />{task.commentsCount}</> : null}<Icon name="arrow" /></span></td>
  </tr>)}</tbody></table>{tasks.length === 0 ? <div className="team-empty">No tasks found. Create one or adjust the filters.</div> : null}</div>
}

function TaskBoard({ members, onOpen, onCreate }) {
  const [status, setStatus] = useState('all')
  const [priority, setPriority] = useState('all')
  const [assignee, setAssignee] = useState('all')
  const [query, setQuery] = useState('')
  const params = useMemo(() => {
    const search = new URLSearchParams()
    if (status !== 'all') search.set('status', status)
    if (priority !== 'all') search.set('priority', priority)
    if (assignee !== 'all') search.set('assignee', assignee)
    if (query.trim()) search.set('q', query.trim())
    return search.toString()
  }, [status, priority, assignee, query])
  const { data, loading, error } = useApi(`/api/team/tasks${params ? `?${params}` : ''}`)
  const tasks = data?.tasks ?? []
  return <section className="card team-task-board">
    <div className="team-board-head"><div><h2>Tasks</h2><p>Plan the work, set clear ownership, and keep each deadline visible.</p></div><button className="btn primary" onClick={onCreate}><Icon name="plus" /> New task</button></div>
    <div className="team-toolbar"><label className="filter-search"><Icon name="search" size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search tasks, owners…" /></label><select className="select" value={status} onChange={(event) => setStatus(event.target.value)}><option value="all">All statuses</option><option value="todo">To do</option><option value="in_progress">In progress</option><option value="in_review">In review</option><option value="done">Done</option></select><select className="select" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="all">All priorities</option><option value="urgent">Urgent</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select><select className="select" value={assignee} onChange={(event) => setAssignee(event.target.value)}><option value="all">Anyone</option><option value="unassigned">Unassigned</option>{members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}</select><span className="team-result-count">{tasks.length} tasks</span></div>
    <LoadState loading={loading} error={error}><TaskRows tasks={tasks} onOpen={onOpen} /></LoadState>
  </section>
}

function ApprovalQueue({ onOpen }) {
  const [status, setStatus] = useState('pending')
  const { data, loading, error } = useApi(`/api/team/approvals?status=${status}`)
  const toast = useToast()
  const approvals = data?.approvals ?? []
  async function decide(item, decision) {
    try {
      await api(`/api/team/approvals/${item.id}/${decision}`, { method: 'POST', body: JSON.stringify({}) })
      changed()
      toast(decision === 'approve' ? 'Task approved and completed' : 'Task returned to the assignee')
    } catch (e) { toast(e.message) }
  }
  return <section className="card team-approval-panel"><div className="team-board-head"><div><h2>Approval queue</h2><p>Review completed work and unblock the next step.</p></div><span className="team-pending-count">{data?.counts?.pending ?? 0} pending</span></div><div className="tabs team-approval-tabs">{['pending', 'approved', 'rejected'].map((item) => <button key={item} className={'tab' + (status === item ? ' active' : '')} onClick={() => setStatus(item)}>{item[0].toUpperCase() + item.slice(1)}{item === 'pending' ? <span className="count-pill">{data?.counts?.pending ?? 0}</span> : null}</button>)}</div>
    <LoadState loading={loading} error={error}><div className="team-approval-list">{approvals.map((item) => <article className="team-approval-card" key={item.id}><button className="team-approval-main" onClick={() => onOpen(item.taskId)}><span className="team-approval-icon"><Icon name="shield" /></span><span><strong>{item.title}</strong><small>{item.assignee ? `Assigned to ${item.assignee} · ` : ''}Requested by {item.requestedBy} · {formatDate(item.requestedAt, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</small>{item.note ? <em>{item.note}</em> : null}</span><span className={`team-approval-state ${item.status}`}>{item.status}</span></button>{item.status === 'pending' ? <div className="team-approval-actions"><button className="btn small" onClick={() => decide(item, 'reject')}>Send back</button><button className="btn success small" onClick={() => decide(item, 'approve')}>Approve & complete</button></div> : item.decisionNote ? <p className="team-decision-note">Decision note: {item.decisionNote}</p> : null}</article>)}{approvals.length === 0 ? <div className="team-empty">{status === 'pending' ? 'The approval queue is clear.' : `No ${status} task approvals yet.`}</div> : null}</div></LoadState>
  </section>
}

function PeoplePanel({ members, onAdd }) {
  const auth = useAuth()
  const canManage = auth.can('team.manage')
  const { data: rolesData } = useApi('/api/auth/roles')
  const roles = (rolesData?.roles ?? []).filter((r) => r.assignable)
  const toast = useToast()
  async function setRole(member, role) {
    try {
      await api(`/api/auth/members/${member.id}/role`, { method: 'PUT', body: JSON.stringify({ role }) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast(`${member.name} is now ${roles.find((r) => r.key === role)?.label || role}.`)
    } catch (e) {
      toast(e.message)
    }
  }
  async function toggle(member) {
    try {
      await api(`/api/team/members/${member.id}`, { method: 'PATCH', body: JSON.stringify({ active: !member.active }) })
      changed()
      toast(member.active ? `${member.name} marked inactive` : `${member.name} reactivated`)
    } catch (e) { toast(e.message) }
  }
  return <section className="card team-people-panel"><div className="team-board-head"><div><h2>People</h2><p>Manage who can own and receive team tasks.</p></div>{canManage ? <button className="btn primary" onClick={onAdd}><Icon name="plus" /> Add teammate</button> : null}</div><div className="team-member-grid">{members.map((member) => <article className={'team-member-card' + (!member.active ? ' inactive' : '')} key={member.id}><div className="team-member-card-head"><span className="avatar purple">{member.initials}</span><span className={'team-member-active ' + (member.active ? 'active' : '')}>{member.active ? 'Active' : 'Inactive'}</span></div><h3>{member.name}</h3><p>{member.role}</p><label className="team-access"><span>Access</span>{canManage && member.id !== auth.me?.id ? <select value={member.roleKey} onChange={(e) => setRole(member, e.target.value)} aria-label={`Access role for ${member.name}`}>{member.roleKey === 'pending' ? <option value="pending">Pending: no access</option> : null}{roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</select> : <b>{member.accessRole}</b>}{member.signedUp ? null : <small> · hasn’t signed in</small>}</label><a href={member.email ? `mailto:${member.email}` : undefined} className={!member.email ? 'no-email' : ''}>{member.email || 'No email added'}</a><div className="team-member-stats"><div><strong>{member.openTasks}</strong><span>Open</span></div><div><strong>{member.overdueTasks}</strong><span>Overdue</span></div><div><strong>{member.completedTasks}</strong><span>Done</span></div></div><button className="team-member-toggle" onClick={() => toggle(member)}>{member.active ? 'Mark inactive' : 'Reactivate member'} <Icon name="arrow" /></button></article>)}</div></section>
}

export default function Team() {
  const toast = useToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const [tab, setTab] = useState(() => ['tasks', 'approvals', 'people'].includes(searchParams.get('view')) ? searchParams.get('view') : 'tasks')
  const [showTaskModal, setShowTaskModal] = useState(false)
  const [showMemberModal, setShowMemberModal] = useState(false)
  const selectedTask = searchParams.get('task')
  const { data: dashboard } = useApi('/api/team/dashboard')
  const { data: membersData } = useApi('/api/team/members')
  const members = membersData?.members ?? dashboard?.members ?? []

  function openTask(id) {
    setTab('tasks')
    const next = new URLSearchParams(searchParams)
    next.set('task', id)
    next.delete('view')
    setSearchParams(next)
  }
  function changeTab(view) {
    setTab(view)
    const next = new URLSearchParams(searchParams)
    if (view === 'tasks') next.delete('view')
    else next.set('view', view)
    setSearchParams(next)
  }
  function closeTask() {
    const next = new URLSearchParams(searchParams)
    next.delete('task')
    setSearchParams(next)
  }
  function savedTask() {
    setShowTaskModal(false)
    toast('Task created')
  }
  function savedMember() {
    setShowMemberModal(false)
    toast('Teammate added')
  }

  const metrics = [
    { label: 'Active teammates', value: dashboard?.activeMembers ?? '—', note: 'People in the workspace', icon: 'users' },
    { label: 'Open tasks', value: dashboard?.openTasks ?? '—', note: 'Work still in progress', icon: 'tasks' },
    { label: 'Overdue', value: dashboard?.overdueTasks ?? '—', note: 'Needs a deadline check', icon: 'clock', tone: 'amber' },
    { label: 'Waiting for review', value: dashboard?.pendingApprovals ?? '—', note: 'Tasks in the approval queue', icon: 'shield', tone: 'blue' },
    { label: 'Completion rate', value: dashboard ? `${dashboard.completionRate}%` : '—', note: `${dashboard?.completedThisWeek ?? '—'} completed this week`, icon: 'check', tone: 'green' },
  ]

  return <div className="team-page">
    <PageHeading eyebrow="OPERATIONS · PEOPLE" title="Team & tasks" desc="Assign work, track deadlines, and resolve approvals with a shared view of your team.">
      <button className="btn" onClick={() => changeTab('people')}><Icon name="users" /> Team members</button>
      <button className="btn primary" onClick={() => setShowTaskModal(true)}><Icon name="plus" /> New task</button>
    </PageHeading>
    <div className="team-metrics">{metrics.map((metric) => <article key={metric.label} className={`card team-metric ${metric.tone || ''}`}><div className="team-metric-top"><span>{metric.label}</span><i><Icon name={metric.icon} /></i></div><strong>{metric.value}</strong><small>{metric.note}</small></article>)}</div>
    <div className="team-insights"><WorkloadPanel members={dashboard?.members ?? members} /><CompletionPanel completion={dashboard?.completion ?? []} /></div>
    <div className="team-tabs"><button className={tab === 'tasks' ? 'active' : ''} onClick={() => changeTab('tasks')}><Icon name="tasks" /> Tasks</button><button className={tab === 'approvals' ? 'active' : ''} onClick={() => changeTab('approvals')}><Icon name="shield" /> Approval queue{dashboard?.pendingApprovals ? <span>{dashboard.pendingApprovals}</span> : null}</button><button className={tab === 'people' ? 'active' : ''} onClick={() => changeTab('people')}><Icon name="users" /> People</button></div>
    {tab === 'tasks' ? <TaskBoard members={members} onOpen={openTask} onCreate={() => setShowTaskModal(true)} /> : null}
    {tab === 'approvals' ? <ApprovalQueue onOpen={openTask} /> : null}
    {tab === 'people' ? <PeoplePanel members={members} onAdd={() => setShowMemberModal(true)} /> : null}
    {showTaskModal ? <TaskModal members={members} onClose={() => setShowTaskModal(false)} onSaved={savedTask} /> : null}
    {showMemberModal ? <MemberModal onClose={() => setShowMemberModal(false)} onSaved={savedMember} /> : null}
    {selectedTask ? <TaskDetail key={selectedTask} taskId={selectedTask} members={members} onClose={closeTask} /> : null}
  </div>
}
