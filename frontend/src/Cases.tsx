import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  Check, CheckCheck, ChevronDown, ClipboardCheck, Layers3, Play, Plus, Search, Sparkles, Trash2,
} from 'lucide-react'
import { api, json, requestExamples, scoped, type Case, type Endpoint, type Project, type Run, type Suite } from './api'
import CodeEditor from './RequestCodeEditor'
import { Empty, Feedback, Modal, State, Tag, Title, useData, useProjectWrite, useTask } from './ui'
import './requests.css'

const statuses = ['draft', 'approved', 'rejected'] as const
const priorities = ['high', 'medium', 'low'] as const
const maxRunCases = 60

function filterCases(cases: Case[], query: string, status: string, priority: string) {
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  return cases.filter(item => {
    if (status && item.status !== status) return false
    if (priority && item.priority !== priority) return false
    const text = [item.name, item.method, item.path, item.category, item.description, item.source].join(' ').toLowerCase()
    return terms.every(term => text.includes(term))
  })
}

function toggleAll(selected: string[], visible: string[], next: boolean) {
  return next ? [...new Set([...selected, ...visible])] : selected.filter(id => !visible.includes(id))
}

function useSelectionQuery(key: 'case' | 'suite') {
  const [search, setSearch] = useSearchParams()
  const id = search.get(key)
  function select(value?: string) {
    setSearch(previous => {
      const next = new URLSearchParams(previous)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    }, { replace: true })
  }
  return { id, select }
}

function CaseSummary({ item }: { item: Case }) {
  return <div className="contract-test-summary">
    <Tag value={item.method}/><code title={item.path}>{item.path}</code>
  </div>
}

export function Cases({ project }: { project: Project }) {
  const canWrite = useProjectWrite()
  const canRun = canWrite && project.environment.toLowerCase() !== 'production'
  const cases = useData(() => api<Case[]>(scoped('/tests', project) + '&limit=400'), [project.id])
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [checked, setChecked] = useState<string[]>([])
  const [creating, setCreating] = useState(false)
  const { id, select } = useSelectionQuery('case')
  const task = useTask()
  const navigation = useNavigate()
  const allCases = cases.data ?? []
  const visible = filterCases(allCases, query, status, priority)
  const selected = allCases.filter(item => checked.includes(item.id))
  const approved = selected.filter(item => item.status === 'approved')
  const drafts = selected.filter(item => item.status === 'draft')
  const visibleIds = visible.map(item => item.id)

  async function generate() {
    await api('/tests/generate', 'POST', { project_id: project.id })
    cases.refresh()
  }

  async function approveSelected() {
    try {
      for (const item of drafts) await api('/tests/' + item.id + '/approve', 'POST')
    } finally { cases.refresh() }
  }

  async function runSelected() {
    const run = await api<Run>('/test-runs', 'POST', { project_id: project.id, test_ids: approved.map(item => item.id) })
    navigation('/runs/' + run.id)
  }

  function closeCase() {
    select()
    cases.refresh()
  }

  return <div className="request-page">
    <Title name="Test cases" summary={canWrite && !canRun
      ? 'Review and approve checks here. Run them in a non-production environment.'
      : 'Review assertions and inspect test cases.'}>
      {canWrite && <>
        <button className="secondary" onClick={() => setCreating(true)}><Plus size={15}/>New test case</button>
        <Link className="secondary" to="/generate"><Sparkles size={15}/>From instruction</Link>
        <button className="primary" disabled={task.busy} onClick={() => void task.go(generate, 'Contract cases generated.')}>
          <ClipboardCheck size={15}/>Generate cases
        </button>
      </>}
    </Title>
    <Feedback {...task}/>
    <section className="panel contract-tests">
      <div className="request-pane-head contract-table-heading"><h2><ClipboardCheck size={15}/>Checks</h2>
        {cases.data && <span className="request-count">{allCases.length}</span>}
      </div>
      <div className="contract-test-toolbar">
        <label className="search"><Search size={15}/><input placeholder="Search test cases" aria-label="Search test cases"
          value={query} onChange={event => setQuery(event.target.value)}/></label>
        <select aria-label="Filter status" value={status} onChange={event => setStatus(event.target.value)}>
          <option value="">All statuses</option>
          {statuses.map(value => <option key={value} value={value}>{value[0].toUpperCase() + value.slice(1)}</option>)}
        </select>
        <select aria-label="Filter priority" value={priority} onChange={event => setPriority(event.target.value)}>
          <option value="">All priorities</option>
          {priorities.map(value => <option key={value} value={value}>{value[0].toUpperCase() + value.slice(1)}</option>)}
        </select>
      </div>
      {canWrite && selected.length > 0 && <div className="contract-bulk">
        <p>{selected.length} selected{approved.length > maxRunCases && ' · Select at most 60 approved cases to run.'}</p>
        <div className="actions">
          <button className="link" onClick={() => setChecked([])}>Clear selection</button>
          <button className="secondary" disabled={task.busy || !drafts.length}
            onClick={() => void task.go(approveSelected, 'Selected cases approved.')}><CheckCheck size={15}/>Approve selected</button>
          <button className="secondary" disabled={!canRun || task.busy || !approved.length || approved.length > maxRunCases}
            title={canRun ? undefined : 'Switch to a non-production environment to run tests'}
            onClick={() => void task.go(runSelected)}><Play size={15}/>Run selected</button>
        </div>
      </div>}
      <State resource={cases}>{() => visible.length ? <>
        <div className="request-table-wrap"><table className="contract-table">
          <thead><tr>
            {canWrite && <th className="contract-checkbox"><input type="checkbox" aria-label="Select visible cases"
              checked={visibleIds.every(item => checked.includes(item))}
              ref={node => { if (node) node.indeterminate = visibleIds.some(item => checked.includes(item)) && !visibleIds.every(item => checked.includes(item)) }}
              onChange={event => setChecked(toggleAll(checked, visibleIds, event.target.checked))}/></th>}
            <th>Test case</th><th>Status</th><th>Priority</th><th>Expected</th><th>Source</th>
          </tr></thead>
          <tbody>{visible.map(item => <tr key={item.id} data-selected={checked.includes(item.id) || undefined}>
            {canWrite && <td className="contract-checkbox"><input type="checkbox" aria-label={'Select ' + item.name}
              checked={checked.includes(item.id)} onChange={event => setChecked(toggleAll(checked, [item.id], event.target.checked))}/></td>}
            <td><button className="text-button contract-test-name" onClick={() => select(item.id)}>{item.name}</button><CaseSummary item={item}/></td>
            <td><Tag value={item.status}/></td><td><Tag value={item.priority}/></td>
            <td><code>{item.expected_status}</code></td><td><span className="meta">{item.source}</span></td>
          </tr>)}</tbody>
        </table></div>
        <div className="contract-table-foot">{visible.length} of {allCases.length} checks</div>
      </> : allCases.length ? <Empty title="No matching test cases">Adjust your search or clear a filter.</Empty>
        : <Empty title="No test cases yet">Import a contract in <Link to="/explorer">API Explorer</Link>, then generate checks to review.</Empty>}</State>
    </section>
    {id && <CaseEditor key={id} project={project} id={id} item={allCases.find(item => item.id === id)}
      close={() => select()} saved={closeCase}/>}
    {canWrite && creating && <NewCase project={project} close={() => setCreating(false)} saved={() => { setCreating(false); cases.refresh() }}/>}
  </div>
}

function NewCase({ project, close, saved }: { project: Project; close: () => void; saved: () => void }) {
  const endpoints = useData(() => api<Endpoint[]>('/projects/' + project.id + '/endpoints'), [project.id])
  return <Modal title="New test case" onClose={close}>
    <State resource={endpoints}>{rows => {
      const eligible = rows.filter(row => !row.eligibility_reason)
      return eligible.length ? <CaseForm project={project} options={eligible} close={close} saved={saved}/>
        : <Empty title="No executable operations"><Link to="/explorer">Inspect your API contract</Link></Empty>
    }}</State>
  </Modal>
}

function CaseEditor({ project, id, item, close, saved }: {
  project: Project; id: string; item?: Case; close: () => void; saved: () => void
}) {
  const detail = useData(async () => {
    if (item) return item
    const test = await api<Case & { project_id: string }>('/tests/' + encodeURIComponent(id))
    if (test.project_id !== project.id) throw new Error('This test case belongs to a different project.')
    return test
  }, [id, item, project.id])
  return <Modal title="Review test case" onClose={close}>
    <State resource={detail}>{test => <CaseForm project={project} item={test} close={close} saved={saved}/>}</State>
  </Modal>
}

function parseJson(source: string, label: string, kind: 'object' | 'array') {
  let value: unknown
  try { value = JSON.parse(source) } catch { throw new Error(label + ' contains invalid JSON.') }
  if (kind === 'object' ? value === null || typeof value !== 'object' || Array.isArray(value) : !Array.isArray(value)) {
    throw new Error(label + ' must be a JSON ' + kind + '.')
  }
  return value
}

function CaseForm({ project, item, options = [], close, saved }: {
  project: Project; item?: Case; options?: Endpoint[]; close: () => void; saved: () => void
}) {
  const canWrite = useProjectWrite()
  const first = options[0]
  const [endpointId, setEndpointId] = useState(item?.endpoint_id || first?.id || '')
  const [name, setName] = useState(item?.name || '')
  const [description, setDescription] = useState(item?.description || '')
  const [priority, setPriority] = useState(item?.priority || 'medium')
  const [status, setStatus] = useState(item?.expected_status || first?.expected_status || 200)
  const [assertions, setAssertions] = useState(json(item?.assertions || []))
  const [request, setRequest] = useState(json(item?.request || requestExamples(first)))
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [editingRequest, setEditingRequest] = useState(false)
  const [editingAssertions, setEditingAssertions] = useState(false)
  const task = useTask()
  const dirty = item && [name, description, priority, status, request, assertions].some((value, index) =>
    value !== [item.name, item.description, item.priority, item.expected_status, json(item.request), json(item.assertions)][index])

  function changeOperation(id: string) {
    const endpoint = options.find(option => option.id === id)
    setEndpointId(id)
    setStatus(endpoint?.expected_status || 200)
    setRequest(json(requestExamples(endpoint)))
  }

  async function save(duplicate = false) {
    const body = {
      name: duplicate ? name.trim().slice(0, 150) + ' copy' : name,
      description, priority, expected_status: status,
      assertions: parseJson(assertions, 'Additional assertions', 'array'),
      request: parseJson(request, 'Request parameters', 'object'),
    }
    if (item && !duplicate) await api('/tests/' + item.id, 'PATCH', body)
    else await api('/tests', 'POST', { ...body, project_id: project.id, endpoint_id: endpointId })
    saved()
  }

  function changeStatus(action: 'approve' | 'reject') {
    if (!item) return
    void task.go(async () => {
      if (action === 'approve') await api('/tests/' + item.id + '/approve', 'POST')
      else await api('/tests/' + item.id, 'PATCH', { status: 'rejected' })
      saved()
    })
  }

  return <form className="request-dialog" onSubmit={event => { event.preventDefault(); if (canWrite) void task.go(() => save()) }}>
    {item ? <div className="request-review-bar"><CaseSummary item={item}/><Tag value={item.status}/><span className="meta">{item.source}</span></div>
      : <label>Operation<select value={endpointId} onChange={event => changeOperation(event.target.value)}>
        {options.map(option => <option key={option.id} value={option.id}>{option.method} {option.path}</option>)}
      </select></label>}
    <label>Test name<input readOnly={!canWrite} required maxLength={160} value={name} onChange={event => setName(event.target.value)}/></label>
    <label>Description<textarea readOnly={!canWrite} rows={2} maxLength={1200} value={description} onChange={event => setDescription(event.target.value)}/></label>
    <div className="two-col">
      <label>Priority<select disabled={!canWrite} value={priority} onChange={event => setPriority(event.target.value)}>
        {priorities.map(value => <option key={value} value={value}>{value[0].toUpperCase() + value.slice(1)}</option>)}
      </select></label>
      <label>Expected status<input readOnly={!canWrite} required type="number" min={100} max={599} value={status}
        onChange={event => setStatus(Number(event.target.value))}/></label>
    </div>
    <div className="request-editor-toggle">
      <button type="button" aria-expanded={editingRequest} onClick={() => setEditingRequest(open => !open)}>
        <ChevronDown size={14}/>Request parameters</button>
      {editingRequest && <CodeEditor value={request} readOnly={!canWrite} onChange={setRequest} height={154} label="Request parameters"/>}
    </div>
    <div className="request-editor-toggle">
      <button type="button" aria-expanded={editingAssertions} onClick={() => setEditingAssertions(open => !open)}>
        <ChevronDown size={14}/>Additional assertions</button>
      {editingAssertions && <CodeEditor value={assertions} readOnly={!canWrite} onChange={setAssertions} height={137} label="Additional assertions"/>}
    </div>
    {dirty && item.status === 'approved' && <p className="request-inline-help">Saving edits returns this approved case to draft.</p>}
    <Feedback {...task}/>
    {!canWrite ? <div className="actions end"><button type="button" className="secondary" onClick={close}>Close</button></div>
      : item && confirmDelete ? <div className="request-confirm">
      <p role="status">Deleting this case also removes it from its saved suites.</p>
      <div className="actions end">
        <button type="button" className="secondary" onClick={() => setConfirmDelete(false)}>Keep case</button>
        <button type="button" className="secondary request-danger" disabled={task.busy} onClick={() => void task.go(async () => {
          await api('/tests/' + item.id, 'DELETE')
          saved()
        })}>Confirm delete</button>
      </div>
    </div> : <div className="request-form-actions">
      {item && <div className="actions">
        <button type="button" className="icon-btn request-danger" aria-label="Delete case" title="Delete case"
          disabled={task.busy} onClick={() => setConfirmDelete(true)}><Trash2 size={15}/></button>
        <button type="button" className="secondary" disabled={task.busy || !name.trim()} onClick={() => void task.go(() => save(true))}>Duplicate</button>
        {item.status !== 'rejected' && <button type="button" className="secondary" disabled={task.busy}
          onClick={() => changeStatus('reject')}>Reject case</button>}
      </div>}
      <div className="actions end">
        <button type="button" className="secondary" onClick={close}>Cancel</button>
        {item && item.status !== 'approved' && <button type="button" className="secondary" disabled={task.busy || Boolean(dirty)}
          title={dirty ? 'Save changes before approving this case' : undefined} onClick={() => changeStatus('approve')}><Check size={15}/>Approve case</button>}
        <button className="primary" disabled={task.busy || !name.trim()}>{item ? 'Save changes' : 'Create draft'}</button>
      </div>
    </div>}
  </form>
}

function suitLabel(count: number) { return String(count) + (count === 1 ? ' test case' : ' test cases') }

function suiteReadiness(suite: Suite, cases: Case[]) {
  const approved = new Set(cases.filter(item => item.status === 'approved').map(item => item.id))
  return suite.test_ids.length > 0 && suite.test_ids.every(id => approved.has(id))
}

export function Suites({ project }: { project: Project }) {
  const canWrite = useProjectWrite()
  const canRun = canWrite && project.environment.toLowerCase() !== 'production'
  const data = useData(async () => {
    const [suites, cases] = await Promise.all([
      api<Suite[]>(scoped('/test-suites', project) + '&limit=100'),
      api<Case[]>(scoped('/tests',project) + '&limit=400'),
    ])
    return { suites, cases }
  }, [project.id])
  const [creating, setCreating] = useState(false)
  const [query, setQuery] = useState('')
  const { id, select } = useSelectionQuery('suite')
  const task = useTask()
  const navigation = useNavigate()
  const selected = data.data?.suites.find(item => item.id === id)

  function execute(suite: Suite) {
    void task.go(async () => {
      const run = await api<Run>('/test-suites/' + suite.id + '/execute', 'POST')
      navigation('/runs/' + run.id)
    })
  }

  return <div className="request-page">
    <Title name="Test suites" summary={canWrite && !canRun
      ? 'Group approved cases into suites. Run them in a non-production environment.'
      : 'Browse approved cases grouped into repeatable test runs.'}>
      {canWrite && <button className="primary" onClick={() => setCreating(true)}><Plus size={15}/>New suite</button>}
    </Title>
    <Feedback {...task}/>
    <section className="panel">
      <div className="request-pane-head contract-table-heading"><h2><Layers3 size={15}/>Saved suites</h2>
        {data.data && <span className="request-count">{data.data.suites.length}</span>}
      </div>
      <div className="contract-test-toolbar">
        <label className="search"><Search size={15}/><input aria-label="Search suites" placeholder="Find a test suite"
          value={query} onChange={event => setQuery(event.target.value)}/></label>
      </div>
      <State resource={data}>{({ suites, cases }) => {
        const found = suites.filter(item => item.name.toLowerCase().includes(query.trim().toLowerCase()))
        if (!found.length) return suites.length ? <Empty title="No matching suites">Try a different name.</Empty>
          : <Empty title="No test suites yet">Group cases from <Link to="/tests">Test cases</Link> after approving them.</Empty>
        return <div className="request-table-wrap"><table className="contract-table contract-suites">
          <thead><tr><th>Name</th><th>Cases</th><th>Readiness</th>{canWrite && <th><span className="request-sr-only">Actions</span></th>}</tr></thead>
          <tbody>{found.map(suite => {
            const ready = suiteReadiness(suite, cases)
            return <tr key={suite.id}>
              <td><button className="text-button contract-test-name" onClick={() => select(suite.id)}>{suite.name}</button></td>
              <td className="meta">{suitLabel(suite.test_ids.length)}</td><td><Tag value={ready ? 'ready' : 'review required'}/></td>
              {canWrite && <td><button className="secondary" disabled={!canRun || task.busy || !ready}
                title={!canRun ? 'Switch to a non-production environment to run tests' : !ready ? 'Approve the remaining cases first' : undefined}
                onClick={() => execute(suite)}><Play size={14}/>Execute suite</button></td>}
            </tr>
          })}</tbody>
        </table></div>
      }}</State>
    </section>
    {selected && <Modal title={selected.name} onClose={() => select()}>
      <div className="request-dialog">
        <div className="request-label">Included cases</div>
        {selected.test_ids.length ? <ul className="contract-suite-case-list">{selected.test_ids.map(caseId => {
          const item = data.data?.cases.find(row => row.id === caseId)
          return <li key={caseId}>{item ? <>
            <Link to={'/tests?case=' + encodeURIComponent(caseId)}>{item.name}</Link><Tag value={item.status}/>
          </> : <span className="meta">Case details unavailable</span>}</li>
        })}</ul> : <Empty title="No cases remain in this suite"/>}
        <Feedback {...task}/>
        <div className="actions end">
          <button className="secondary" onClick={() => select()}>Close</button>
          {canWrite && <button className="primary" disabled={!canRun || task.busy || !suiteReadiness(selected, data.data?.cases ?? [])}
            title={canRun ? undefined : 'Switch to a non-production environment to run tests'}
            onClick={() => execute(selected)}><Play size={14}/>Execute suite</button>}
        </div>
      </div>
    </Modal>}
    {canWrite && creating && <NewSuite project={project} cases={data.data?.cases ?? []} close={() => setCreating(false)}
      saved={() => { setCreating(false); data.refresh() }}/>}
  </div>
}

function NewSuite({ project, cases, close, saved }: {
  project: Project; cases: Case[]; close: () => void; saved: () => void
}) {
  const [name, setName] = useState('')
  const [query, setQuery] = useState('')
  const [ids, setIds] = useState<string[]>([])
  const task = useTask()
  const approved = cases.filter(item => item.status === 'approved')
  const found = filterCases(approved, query, '', '')

  async function save() {
    await api('/test-suites', 'POST', { project_id: project.id, name, test_ids: ids })
    saved()
  }

  return <Modal title="New test suite" onClose={close}>
    <form className="request-dialog" onSubmit={event => { event.preventDefault(); void task.go(save) }}>
      <label>Suite name<input required maxLength={160} autoFocus value={name} onChange={event => setName(event.target.value)}/></label>
      <div className="request-label"><span>Approved cases</span><span className="meta">{ids.length} of 60 selected</span></div>
      {approved.length ? <>
        <label className="search"><Search size={15}/><input aria-label="Find approved cases" placeholder="Find approved cases"
          value={query} onChange={event => setQuery(event.target.value)}/></label>
        {found.length ? <div className="contract-suite-options">{found.map(item =>
          <label className="checkline contract-suite-choice" key={item.id}>
            <input type="checkbox" checked={ids.includes(item.id)} disabled={ids.length >= maxRunCases && !ids.includes(item.id)}
              onChange={event => setIds(toggleAll(ids, [item.id], event.target.checked))}/>
            <span><strong>{item.name}</strong><CaseSummary item={item}/></span>
          </label>
        )}</div> : <Empty title="No approved cases match this search"/>}
      </> : <Empty title="No approved cases"><Link to="/tests">Review and approve a test case first</Link>.</Empty>}
      <Feedback {...task}/>
      <div className="actions end">
        <button type="button" className="secondary" onClick={close}>Cancel</button>
        <button className="primary" disabled={task.busy || !ids.length || !name.trim()}>Save suite</button>
      </div>
    </form>
  </Modal>
}
