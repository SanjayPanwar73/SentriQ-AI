import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { Bell, Braces, Bug, ClipboardCheck, FileText, FolderClosed, Layers3, Play, RefreshCw, Search, Settings2, type LucideIcon } from 'lucide-react'
import { api, date, pretty, scoped, type Bug as Finding, type Case, type Endpoint, type Project, type Run, type Suite } from './api'
import { Empty, Feedback, Modal, State, Tag, useData } from './ui'

type Entry = { name: string; path: string; icon: LucideIcon; group: string }
type Group = { label: string; items: Omit<Entry, 'group'>[] }

export function navigation(groups: Group[]): Entry[] {
  return [...groups.flatMap(group => group.items.map(item => ({...item, group: group.label}))),
    {name: 'Settings', path: '/settings', icon: Settings2, group: 'Workspace'}]
}

type SearchEntry = Entry & { detail?: string; projectId?: string }
type SearchResults = { entries: SearchEntry[]; incomplete: boolean }
const emptyResults: SearchResults = {entries: [], incomplete: false}
const selectedPath = (path: string, name: string, id: string) => path + '?' + new URLSearchParams({[name]: id})
function fulfilled<T>(result: PromiseSettledResult<T[]>): T[] {
  return result.status === 'fulfilled' ? result.value : []
}

async function searchEntries(project: Project): Promise<SearchResults> {
  const response = await Promise.allSettled([
    api<Endpoint[]>('/projects/' + encodeURIComponent(project.id) + '/endpoints'),
    api<Case[]>(scoped('/tests', project) + '&limit=400'),
    api<Suite[]>(scoped('/test-suites', project) + '&limit=100'),
    api<Run[]>(scoped('/test-runs', project) + '&limit=100'),
    api<Finding[]>(scoped('/bugs', project) + '&limit=100'),
  ])
  const [endpointResult, caseResult, suiteResult, runResult, bugResult] = response
  return {
    incomplete: response.some(item => item.status === 'rejected'),
    entries: [
      ...fulfilled(endpointResult).map(row => ({
        name: row.method + ' ' + row.path, detail: row.summary, group: 'Endpoints',
        path: selectedPath('/explorer', 'endpoint', row.id), icon: Braces,
      })),
      ...fulfilled(caseResult).map(row => ({
        name: row.name, detail: row.method + ' ' + row.path, group: 'Test cases',
        path: selectedPath('/tests', 'case', row.id), icon: ClipboardCheck,
      })),
      ...fulfilled(suiteResult).map(row => ({
        name: row.name, detail: row.test_ids.length + ' tests', group: 'Test suites',
        path: selectedPath('/suites', 'suite', row.id), icon: Layers3,
      })),
      ...fulfilled(runResult).map(row => ({
        name: 'Run ' + row.id.slice(0, 8), detail: pretty(row.status), group: 'Test runs',
        path: '/runs/' + encodeURIComponent(row.id), icon: Play,
      })),
      ...fulfilled(bugResult).map(row => ({
        name: row.title, detail: pretty(row.severity) + ' · ' + row.method + ' ' + row.path, group: 'Findings',
        path: selectedPath('/bugs', 'finding', row.id), icon: Bug,
      })),
    ],
  }
}

type CommandProps = {
  entries: Entry[]; projects: Project[]; project?: Project; close: () => void
  navigate: (path: string) => void; switchProject: (id: string) => void
}

export function CommandPalette({entries, projects, project, close, navigate, switchProject}: CommandProps) {
  const [query, setQuery] = useState('')
  const [cursor, setCursor] = useState(0)
  const listId = useId()
  const activeOption = useRef<HTMLButtonElement>(null)
  const term = query.trim().toLowerCase()
  const searchProject = term.length >= 2 && Boolean(project)
  const records = useData(() => searchProject && project ? searchEntries(project) : Promise.resolve(emptyResults), [project?.id, searchProject])
  const projectEntries = projects.map(row => ({
    name: row.name, detail: row.environment, group: 'Projects', path: '/projects',
    icon: FolderClosed, projectId: row.id,
  }))
  const all: SearchEntry[] = [...entries, ...projectEntries, ...(records.data?.entries ?? [])]
  const matches = term
    ? all.filter(item => [item.name, item.detail, item.group].join(' ').toLowerCase().includes(term)).slice(0, 35)
    : all.slice(0, 20)
  const active = Math.min(cursor, Math.max(0, matches.length - 1))
  const activePath = matches[active]?.path

  useEffect(() => {
    activeOption.current?.scrollIntoView?.({block: 'nearest'})
  }, [active, activePath])

  function open(item: SearchEntry) {
    if (item.projectId) switchProject(item.projectId)
    else navigate(item.path)
  }
  function keys(event: KeyboardEvent<HTMLInputElement>) {
    if (!matches.length || (event.key !== 'ArrowDown' && event.key !== 'ArrowUp')) return
    event.preventDefault()
    const offset = event.key === 'ArrowDown' ? 1 : -1
    setCursor((active + offset + matches.length) % matches.length)
  }
  return <Modal title="Search workspace" onClose={close}>
    <form className="sq-search-form" onSubmit={event => { event.preventDefault(); if (matches[active]) open(matches[active]) }}>
      <label className="search"><Search size={17}/><input aria-label="Search pages and project records" autoFocus
        role="combobox" aria-autocomplete="list" aria-controls={listId} aria-expanded="true"
        aria-activedescendant={matches.length ? listId + '-' + active : undefined}
        value={query} placeholder="Search pages, endpoints, tests, findings…" onKeyDown={keys}
        onChange={event => { setQuery(event.target.value); setCursor(0) }}/></label>
    </form>
    {records.data?.incomplete && <Feedback error="Some project records could not be loaded. Page shortcuts are available."/>}
    <div className="sq-search-matches" id={listId} role="listbox" aria-label="Search results" aria-busy={searchProject && records.loading}>
      {matches.map(({ name, path, icon: Icon, group, projectId, detail }, index) => <button
        className="sq-search-result" type="button" key={projectId ?? path} id={listId + '-' + index}
        role="option" tabIndex={-1} aria-selected={index === active} ref={index === active ? activeOption : undefined}
        data-highlighted={index === active} onClick={() => open({name, path, icon: Icon, group, projectId})}
      >
        <span className="sq-overlay-icon"><Icon size={16}/></span>
        <span className="sq-overlay-content"><strong>{name}</strong>{detail && <small>{detail}</small>}</span>
        <span className="sq-result-kind">{group}</span>
      </button>)}
    </div>
    {!matches.length && <Empty title={searchProject && records.loading ? 'Searching project records…' : 'No results found'}>
      {(!searchProject || !records.loading) && 'Try a page name, endpoint path, or test name.'}
    </Empty>}
    <div className="sq-overlay-footer"><span><kbd>↑</kbd> <kbd>↓</kbd> Navigate</span><span><kbd>Enter</kbd> Open</span><span><kbd>Esc</kbd> Close</span></div>
  </Modal>
}

type Note = {
  id: string; title: string; description: string; status: string; createdAt: string; path: string; icon: LucideIcon
}

async function activity(project?: Project) {
  if (!project) return {notes: [], incomplete: false}
  const [findings, runs] = await Promise.allSettled([
    api<Finding[]>(scoped('/bugs', project) + '&limit=12'),
    api<Run[]>(scoped('/test-runs', project) + '&limit=12'),
  ])
  const notes: Note[] = [
    ...fulfilled(findings)
      .filter(row => ['open', 'in_progress'].includes(row.status))
      .map(row => ({
        id: 'finding:' + row.id, title: row.title, description: row.method + ' ' + row.path,
        status: row.severity, createdAt: row.created_at, path: selectedPath('/bugs', 'finding', row.id), icon: Bug,
      })),
    ...fulfilled(runs)
      .filter(row => ['passed', 'failed', 'error', 'cancelled'].includes(row.status))
      .map(row => ({
        id: 'run:' + row.id, title: 'Run ' + row.id.slice(0, 8) + ' ' + pretty(row.status),
        description: row.passed + ' passed · ' + row.failed + ' failed', status: row.status,
        createdAt: row.finished_at ?? row.created_at, path: '/runs/' + encodeURIComponent(row.id), icon: FileText,
      })),
  ]
  notes.sort((left, right) => right.createdAt.localeCompare(left.createdAt))
  return {notes: notes.slice(0, 18), incomplete: findings.status === 'rejected' || runs.status === 'rejected'}
}

type NotificationProps = { userId: string; project?: Project; close: () => void; navigate: (path: string) => void }

export function Notifications({userId, project, close, navigate}: NotificationProps) {
  const storageKey = 'sentriq:seen:' + userId + ':' + (project?.id ?? '')
  const [read, setRead] = useState<Set<string>>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(storageKey) || '[]')
      return new Set(Array.isArray(saved) ? saved.filter(value => typeof value === 'string') : [])
    } catch { return new Set() }
  })
  const resource = useData(() => activity(project), [project?.id])
  const notes = resource.data?.notes ?? []
  const unread = notes.filter(note => !read.has(note.id)).length
  function mark(ids: string[]) {
    const next = new Set([...read, ...ids].slice(-100))
    localStorage.setItem(storageKey, JSON.stringify([...next]))
    setRead(next)
  }
  return <Modal title="Notifications" onClose={close}>
    <div className="sq-notification-head">
      <p>{project ? 'Recent findings and completed runs for ' + project.name + '.' : 'Choose a project to see activity.'}</p>
      <div className="actions">
        <button type="button" className="icon-btn" aria-label="Refresh notifications" title="Refresh" onClick={resource.refresh}>
          <RefreshCw size={15}/>
        </button>
        {unread > 0 && <button className="secondary" type="button" onClick={() => mark(notes.map(note => note.id))}>Mark all read</button>}
      </div>
    </div>
    <State resource={resource}>{data => <>
      {data.incomplete && <Feedback error="Some project activity could not be loaded."/>}
      {notes.length > 0 ? <div className="sq-notification-list">
        {notes.map(({ id, title, description, createdAt, status, path, icon: Icon }) => <button
          className="sq-search-result" type="button" key={id} data-unread={!read.has(id)}
          onClick={() => { mark([id]); navigate(path) }}
        >
          <span className="sq-overlay-icon"><Icon size={16}/></span>
          <span className="sq-overlay-content"><strong>{title}</strong><small>{description} · {date(createdAt)}</small></span>
          <Tag value={status}/>
        </button>)}
      </div> : <div className="sq-notification-empty"><Bell size={21}/><strong>No recent activity</strong>
        <p>New findings and completed runs will appear here.</p></div>}
    </>}</State>
  </Modal>
}
