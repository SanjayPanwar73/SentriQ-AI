import { useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  Braces, ChevronDown, Code2, Copy, FileUp, Folder, History, ListFilter, LockKeyhole, Play,
  Plus, Radio, Search, Send, Sparkles, Terminal, Timer,
} from 'lucide-react'
import { api, date, json, requestExamples, scoped, type Endpoint, type Exchange, type Project } from './api'
import CodeEditor from './RequestCodeEditor'
import { Empty, Feedback, Modal, State, Tag, Title, useData, useProjectWrite, useTask, useWorkspaceDemo } from './ui'
import './requests.css'

type Specification = {
  id: string
  created_at: string
  changes: { added: string[]; changed: string[]; removed: string[] }
}
type ParameterValue = string | number | boolean
type RequestSection = 'path_params' | 'params' | 'headers'
type RequestFields = Record<RequestSection, Record<string, ParameterValue>>
type RequestTab = RequestSection | 'json'
type ResponseTab = 'body' | 'raw' | 'headers'
type ViewedExchange = { exchange: Exchange; selector: string | null; target: string; saved: boolean }
const contractHeaders = ['Accept', 'Accept-Language', 'If-None-Match']
const sectionNames: Record<RequestSection, string> = {
  path_params: 'Path parameters', params: 'Query parameters', headers: 'Request headers',
}

function updateSearch(search: URLSearchParams, key: string, value?: string) {
  const next = new URLSearchParams(search)
  if (value) next.set(key, value)
  else next.delete(key)
  return next
}

function filterEndpoints(endpoints: Endpoint[], query: string, method: string) {
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  return endpoints.filter(endpoint => {
    if (method && endpoint.method !== method) return false
    const label = [endpoint.method, endpoint.path, endpoint.summary, endpoint.description].join(' ').toLowerCase()
    return terms.every(term => label.includes(term))
  })
}

function resourceName(path: string) {
  const first = path.split('/').find(Boolean)
  return first ? '/' + first : '/'
}

function groupEndpoints(list: Endpoint[]) {
  const groups = new Map<string, Endpoint[]>()
  for (const endpoint of list) {
    const key = resourceName(endpoint.path)
    const items = groups.get(key) ?? []
    items.push(endpoint)
    groups.set(key, items)
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))
}

function SegmentBar<T extends string>({ label, options, value, onChange }: {
  label: string
  options: readonly { key: T; title: string; count?: number }[]
  value: T
  onChange: (value: T) => void
}) {
  return <div className="request-tabs" role="group" aria-label={label}>
    {options.map(option => <button
      type="button" key={option.key} aria-pressed={value === option.key}
      onClick={() => onChange(option.key)}
    >{option.title}{option.count !== undefined && <span className="request-count">{option.count}</span>}</button>)}
  </div>
}

/** Resizable on desktop with both pointer and keyboard controls. */
function ResizablePanels({ left, right, label, initial = 50, min = 28, max = 65 }: {
  left: ReactNode; right: ReactNode; label: string; initial?: number; min?: number; max?: number
}) {
  const frame = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState(initial)
  const resize = (value: number) => setSize(Math.max(min, Math.min(max, value)))

  return <div className="request-split panel" ref={frame} style={{ '--request-split': size + '%' } as CSSProperties}>
    <div className="request-split-pane">{left}</div>
    <div className="request-resize" role="separator" tabIndex={0} aria-orientation="vertical"
      aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(size)}
      onPointerDown={event => event.currentTarget.setPointerCapture(event.pointerId)}
      onPointerMove={event => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId) || !frame.current) return
        const bounds = frame.current.getBoundingClientRect()
        resize((event.clientX - bounds.left) / bounds.width * 100)
      }}
      onKeyDown={event => {
        const target = { ArrowLeft: size - 3, ArrowRight: size + 3, Home: min, End: max }[event.key]
        if (target === undefined) return
        event.preventDefault()
        resize(target)
      }}><span/></div>
    <div className="request-split-pane">{right}</div>
  </div>
}

export function Explorer({ project }: { project: Project }) {
  const canWrite = useProjectWrite()
  const endpoints = useData(() => api<Endpoint[]>('/projects/' + project.id + '/endpoints'), [project.id])
  const specifications = useData(() => api<Specification[]>('/projects/' + project.id + '/specifications'), [project.id])
  const task = useTask()
  const [search, setSearch] = useSearchParams()
  const [query, setQuery] = useState('')
  const [method, setMethod] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [manualOpen, setManualOpen] = useState(false)
  const section = search.get('view') === 'versions' && !search.get('endpoint') ? 'versions' : 'endpoints'
  const list = endpoints.data ?? []
  const filtered = filterEndpoints(list, query, method)
  const selected = list.find(endpoint => endpoint.id === search.get('endpoint')) ?? filtered[0]
  const methods = [...new Set(list.map(endpoint => endpoint.method))].sort()
  const navigation = useNavigate()

  function select(id?: string) {
    setSearch(current => updateSearch(updateSearch(current, 'view'), 'endpoint', id), { replace: true })
  }

  function refresh() {
    endpoints.refresh()
    specifications.refresh()
  }

  return <div className="request-page">
    <Title name="API Explorer" summary="Browse operations, inspect the contract, and turn endpoints into checks.">
      {canWrite && <>
        <button className="secondary" onClick={() => setManualOpen(true)}><Plus size={15}/>Add endpoint</button>
        <button className="primary" onClick={() => setImportOpen(true)}><FileUp size={15}/>Import specification</button>
      </>}
    </Title>
    <Feedback {...task}/>
    <SegmentBar label="Explorer views" options={[
      { key: 'endpoints', title: 'Endpoints', count: endpoints.data?.length },
      { key: 'versions', title: 'Contract history', count: specifications.data?.length },
    ]} value={section} onChange={view => {
      if (view === 'endpoints') select()
      else setSearch(current => updateSearch(updateSearch(current, 'endpoint'), 'view', 'versions'), { replace: true })
    }}/>
    {section === 'endpoints' ? <State resource={endpoints}>{rows =>
      rows.length ? <ResizablePanels initial={32} min={25} max={48} label="Resize endpoint navigator" left={
        <aside className="request-nav" aria-label="Endpoint navigator">
          <div className="request-pane-head"><h2><Folder size={15}/>Operations</h2><span className="request-count">{filtered.length}</span></div>
          <div className="request-filters">
            <label className="search"><Search size={15}/><input aria-label="Search endpoints" placeholder="Find an endpoint" value={query}
              onChange={event => { setQuery(event.target.value); select() }}/></label>
            <label className="request-select"><ListFilter size={14}/><select aria-label="Filter HTTP method" value={method}
              onChange={event => { setMethod(event.target.value); select() }}>
              <option value="">All methods</option>{methods.map(name => <option key={name}>{name}</option>)}
            </select></label>
          </div>
          {filtered.length ? <div className="request-operations">{groupEndpoints(filtered).map(([group, items]) =>
            <details className="request-operation-group" key={group} open>
              <summary><ChevronDown size={13}/><Folder size={14}/><code>{group}</code><span className="request-count">{items.length}</span></summary>
              {items.map(endpoint => <button type="button" key={endpoint.id}
                aria-current={selected?.id === endpoint.id ? 'true' : undefined}
                aria-label={[endpoint.method, endpoint.path, endpoint.summary].join(' ')}
                className="request-operation" onClick={() => select(endpoint.id)}>
                <Tag value={endpoint.method}/><span><code title={endpoint.path}>{endpoint.path}</code><small>{endpoint.summary}</small></span>
              </button>)}
            </details>
          )}</div> : <Empty title="No matching endpoints">Clear a filter or try a different search.</Empty>}
        </aside>
      } right={selected ? <EndpointDetails key={selected.id} endpoint={selected} busy={task.busy}
        onGenerate={canWrite ? () => void task.go(async () => {
          await api('/tests/generate', 'POST', { project_id: project.id, endpoint_ids: [selected.id] })
          navigation('/tests')
        }) : undefined}/> : <Empty title="Select an endpoint to inspect its contract"/>}/>
        : <section className="panel request-empty-panel"><Empty title="No API contract imported">
          {canWrite ? <>
            Import an OpenAPI document or a Postman collection to populate the explorer.
            <button className="secondary" onClick={() => setImportOpen(true)}><FileUp size={15}/>Import a contract</button>
          </> : 'Operations will appear here when a teammate imports a contract.'}
        </Empty></section>
    }</State> : <section className="panel">
      <div className="request-pane-head"><h2><History size={15}/>Imported versions</h2></div>
      <State resource={specifications}>{rows => rows.length ? <div className="request-versions">
        {rows.map(row => <details key={row.id} className="request-version">
          <summary><ChevronDown size={14}/><strong>{date(row.created_at)}</strong><span className="meta">
            {row.changes.added.length} added · {row.changes.changed.length} changed · {row.changes.removed.length} removed
          </span></summary>
          <div className="request-table-wrap"><table>
            <thead><tr><th>Change</th><th>Operation</th></tr></thead>
            <tbody>{Object.entries(row.changes).flatMap(([type, operations]) =>
              operations.map(operation => <tr key={type + operation}><td>{type}</td><td><code>{operation}</code></td></tr>)
            )}</tbody>
          </table></div>
          {!Object.values(row.changes).some(values => values.length) && <p>No operation changes in this version.</p>}
        </details>)}
      </div> : <Empty title="No imported versions">Contract revisions appear here after import.</Empty>}</State>
    </section>}
    {canWrite && importOpen && <ImportSpecification project={project} onClose={() => setImportOpen(false)} onImported={() => {
      setImportOpen(false)
      select()
      refresh()
    }}/>}
    {canWrite && manualOpen && <ManualEndpoint project={project} close={() => setManualOpen(false)} saved={endpoint => {
      setManualOpen(false)
      select(endpoint.id)
      refresh()
    }}/>}
  </div>
}

function EndpointDetails({ endpoint, busy, onGenerate }: { endpoint: Endpoint; busy: boolean; onGenerate?: () => void }) {
  const [section, setSection] = useState<'details' | 'schema'>('details')
  return <div className="request-endpoint">
    <div className="request-pane-head"><h2><Braces size={15}/>Operation contract</h2>
      <span className={'request-operation-status ' + (endpoint.eligibility_reason ? 'restricted' : 'runnable')}>
        {endpoint.eligibility_reason ? <LockKeyhole size={13}/> : <Radio size={13}/>}
        {endpoint.eligibility_reason ? 'Documentation only' : 'Executable'}
      </span>
    </div>
    <div className="request-endpoint-hero">
      <div className="request-route"><Tag value={endpoint.method}/><code>{endpoint.path}</code></div>
      <h3>{endpoint.summary}</h3>
      {endpoint.description && endpoint.description !== endpoint.summary && <p>{endpoint.description}</p>}
      {endpoint.eligibility_reason ? <p className="request-restricted"><LockKeyhole size={14}/>{endpoint.eligibility_reason}</p>
        : <div className="actions">
          <Link className="secondary" to={'/playground?endpoint=' + encodeURIComponent(endpoint.id)}><Terminal size={15}/>Open in playground</Link>
          {onGenerate && <button className="secondary" disabled={busy} onClick={onGenerate}><Sparkles size={15}/>Generate test cases</button>}
        </div>}
    </div>
    <SegmentBar label="Contract sections" options={[
      { key: 'details', title: 'Parameters', count: endpoint.parameters.length },
      { key: 'schema', title: 'Response schema' },
    ]} value={section} onChange={setSection}/>
    {section === 'details' ? <div className="request-endpoint-detail">
      <div className="request-note"><span>Expected status</span><code>{endpoint.expected_status ?? 'Undocumented'}</code></div>
      {endpoint.parameters.length ? <div className="request-table-wrap"><table>
        <thead><tr><th>Parameter</th><th>Location</th><th>Type</th><th>Required</th></tr></thead>
        <tbody>{endpoint.parameters.map(parameter => {
          const schema = parameter.schema && typeof parameter.schema === 'object' ? parameter.schema as { type?: string } : {}
          return <tr key={String(parameter.in) + String(parameter.name)}>
            <td title={typeof parameter.description === 'string' ? parameter.description : undefined}><code>{String(parameter.name)}</code></td>
            <td>{String(parameter.in)}</td><td>{schema.type || '—'}</td><td>{parameter.required ? 'Yes' : 'No'}</td>
          </tr>
        })}</tbody>
      </table></div> : <p className="request-inline-empty">This operation has no documented parameters.</p>}
    </div> : <div className="request-editor-area">{endpoint.response_schema == null
      ? <Empty title="No response schema">The operation can still check its documented status when executable.</Empty>
      : <CodeEditor value={json(endpoint.response_schema)} height={255} label="Response schema JSON"/>}</div>}
  </div>
}

function ImportSpecification({ project, onClose, onImported }: { project: Project; onClose: () => void; onImported: () => void }) {
  const workspaceDemo = useWorkspaceDemo()
  const [format, setFormat] = useState('openapi')
  const [content, setContent] = useState('')
  const [fileName, setFileName] = useState('')
  const task = useTask()

  async function submit(demo = false) {
    await api('/projects/' + project.id + '/specifications/import', 'POST', demo ? { demo: true } : { content, format })
    onImported()
  }

  return <Modal title="Import API specification" onClose={onClose}>
    <form className="request-dialog" onSubmit={event => { event.preventDefault(); void task.go(() => submit()) }}>
      <div className="two-col">
        <label>Format<select value={format} onChange={event => setFormat(event.target.value)}>
          <option value="openapi">OpenAPI JSON or YAML</option><option value="postman">Postman collection JSON</option>
        </select></label>
        <label>Specification file<input type="file" accept={format === 'postman' ? '.json' : '.json,.yaml,.yml'}
          onChange={event => {
            const file = event.target.files?.[0]
            if (!file) return
            void task.go(async () => {
              if (file.size > 800000) throw new Error('Choose a file under 800 KB.')
              setContent(await file.text())
              setFileName(file.name)
            })
          }}/></label>
      </div>
      <div>
        <div className="request-label"><span>Specification content</span>{fileName && <code>{fileName}</code>}</div>
        <CodeEditor value={content} onChange={setContent}
          language={format === 'postman' || content.trimStart().startsWith('{') ? 'json' : 'text'}
          height={239} label="Specification content"/>
      </div>
      <Feedback {...task}/>
      <div className="actions end">
        {workspaceDemo && project.base_url.startsWith('demo://') && <button type="button" className="secondary" disabled={task.busy}
          onClick={() => void task.go(() => submit(true))}>Import demo contract</button>}
        <button className="primary" disabled={task.busy || !content.trim()}><FileUp size={15}/>Import file</button>
      </div>
    </form>
  </Modal>
}

function ManualEndpoint({ project, close, saved }: { project: Project; close: () => void; saved: (endpoint: Endpoint) => void }) {
  const [method, setMethod] = useState('GET')
  const [path, setPath] = useState('')
  const [summary, setSummary] = useState('')
  const [status, setStatus] = useState(200)
  const [schema, setSchema] = useState('')
  const [parameters, setParameters] = useState('[]')
  const [requiresAuth, setRequiresAuth] = useState(false)
  const task = useTask()

  async function save() {
    const endpoint = await api<Endpoint>('/endpoints', 'POST', {
      project_id: project.id, method, path, summary, expected_status: status,
      response_schema: schema.trim() ? JSON.parse(schema) : null,
      parameters: JSON.parse(parameters), authentication_required: requiresAuth,
    })
    saved(endpoint)
  }

  return <Modal title="Add an endpoint" onClose={close}>
    <form className="request-dialog" onSubmit={event => { event.preventDefault(); void task.go(save) }}>
      <label>Summary<input required maxLength={160} value={summary} onChange={event => setSummary(event.target.value)}/></label>
      <div className="two-col">
        <label>Method<select value={method} onChange={event => setMethod(event.target.value)}>
          {['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'].map(verb => <option key={verb}>{verb}</option>)}
        </select></label>
        <label>Expected status<input type="number" min={200} max={299} required value={status} onChange={event => setStatus(Number(event.target.value))}/></label>
      </div>
      <label>Path<input required maxLength={512} value={path} onChange={event => setPath(event.target.value)} placeholder="/products/{sku}"/></label>
      <div><div className="request-label">Parameters (JSON)</div><CodeEditor value={parameters} onChange={setParameters} height={104} label="Endpoint parameters JSON"/></div>
      <div><div className="request-label">Response schema (JSON)</div><CodeEditor value={schema} onChange={setSchema} height={108} label="Endpoint response schema JSON"/></div>
      <label className="checkline"><input type="checkbox" checked={requiresAuth} onChange={event => setRequiresAuth(event.target.checked)}/>Requires authentication</label>
      <Feedback {...task}/>
      <div className="actions end"><button className="primary" disabled={task.busy}>Save endpoint</button></div>
    </form>
  </Modal>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function parseRequest(source: string): RequestFields {
  let value: unknown
  try { value = JSON.parse(source) } catch { throw new Error('Request JSON has a syntax error.') }
  if (!isRecord(value)) throw new Error('Request JSON must contain a JSON object.')
  const sections: RequestSection[] = ['path_params', 'params', 'headers']
  if (Object.keys(value).some(key => !sections.includes(key as RequestSection))) {
    throw new Error('Use path_params, params, or headers in the request JSON.')
  }
  const result: RequestFields = { path_params: {}, params: {}, headers: {} }
  for (const key of sections) {
    const section = value[key] ?? {}
    if (!isRecord(section) || Object.values(section).some(item => !['string', 'number', 'boolean'].includes(typeof item))) {
      throw new Error(sectionNames[key] + ' must use string, number, or boolean values.')
    }
    result[key] = section as Record<string, ParameterValue>
  }
  return result
}

export function Playground({ project }: { project: Project }) {
  const endpoints = useData(() => api<Endpoint[]>('/projects/' + project.id + '/endpoints'), [project.id])
  const history = useData(() => api<Exchange[]>(scoped('/requests/history', project)), [project.id])
  const [search, setSearch] = useSearchParams()
  const [viewed, setViewed] = useState<ViewedExchange>()
  const [historyOpen, setHistoryOpen] = useState(false)
  const id = search.get('endpoint')
  const response = viewed?.selector === id && viewed.target === project.base_url ? viewed : undefined

  function view(exchange: Exchange, saved: boolean) {
    setViewed({ exchange, selector: id, target: project.base_url, saved })
  }

  return <div className="request-page">
    <Title name="API Playground" summary="Compose contract requests and inspect the actual response.">
      <Link className="secondary" to="/explorer"><Braces size={15}/>API Explorer</Link>
      <button className="secondary" aria-pressed={historyOpen} onClick={() => setHistoryOpen(open => !open)}><History size={15}/>History</button>
    </Title>
    <State resource={endpoints}>{rows => {
      const selected = rows.find(endpoint => endpoint.id === id) ?? rows.find(endpoint => !endpoint.eligibility_reason) ?? rows[0]
      return selected ? <RequestWorkspace key={selected.id + '|' + project.base_url}
        project={project} endpoint={selected} options={rows} viewed={response}
        onSelect={endpoint => { setViewed(undefined); setSearch(current => updateSearch(current, 'endpoint', endpoint), { replace: true }) }}
        onResponse={exchange => { view(exchange, false); history.refresh() }}/> :
        <section className="panel request-empty-panel"><Empty title="No endpoints available"><Link to="/explorer">Import an API contract</Link> to make your first request.</Empty></section>
    }}</State>
    {historyOpen && <section className="panel">
      <div className="request-pane-head"><h2><History size={15}/>Request history</h2><button className="link" onClick={history.refresh}>Refresh</button></div>
      <State resource={history}>{rows => rows.length ? <div className="request-table-wrap"><table>
        <thead><tr><th>Operation</th><th>Status</th><th>Duration</th><th>Sent</th><th><span className="request-sr-only">Actions</span></th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}>
          <td><div className="request-route"><Tag value={row.method}/><code>{row.path}</code></div></td>
          <td><HttpStatus status={row.status_code}/></td><td><code>{row.duration_ms} ms</code></td><td>{date(row.created_at)}</td>
          <td><button className="link" aria-pressed={response?.exchange.id === row.id} onClick={() => view(row, true)}>View response</button></td>
        </tr>)}</tbody>
      </table></div> : <Empty title="No requests yet">Sent requests appear here.</Empty>}</State>
    </section>}
  </div>
}

function RequestWorkspace({ project, endpoint, options, viewed, onSelect, onResponse }: {
  project: Project; endpoint: Endpoint; options: Endpoint[]; viewed?: ViewedExchange
  onSelect: (endpointId: string) => void; onResponse: (response: Exchange) => void
}) {
  const canWrite = useProjectWrite()
  const [request, setRequest] = useState<RequestFields>(() => requestExamples(endpoint))
  const [requestTab, setRequestTab] = useState<RequestTab>('params')
  const [source, setSource] = useState<string>()
  const task = useTask()
  const allowed = {
    params: endpoint.parameters.filter(parameter => parameter.in === 'query').map(parameter => String(parameter.name)),
    path_params: [...new Set([...endpoint.path.matchAll(/\{([^}]+)\}/g)].map(match => match[1]))],
    headers: contractHeaders,
  }
  const tabs = [
    { key: 'params', title: 'Query', count: Object.keys(request.params).length },
    { key: 'path_params', title: 'Path', count: Object.keys(request.path_params).length },
    { key: 'headers', title: 'Headers', count: Object.keys(request.headers).length },
    { key: 'json', title: 'JSON' },
  ] as const
  const requestText = source ?? json(request)

  function changeTab(next: RequestTab) {
    void task.go(async () => {
      if (requestTab === 'json' && source !== undefined && next !== 'json') {
        setRequest(parseRequest(source))
        setSource(undefined)
      }
      setRequestTab(next)
    })
  }

  async function sendRequest() {
    if (!canWrite || endpoint.eligibility_reason) return
    const inputs = requestTab === 'json' ? parseRequest(requestText) : request
    const response = await api<Exchange>('/requests/execute', 'POST', {
      project_id: project.id, endpoint_id: endpoint.id, ...inputs,
    })
    onResponse(response)
  }

  return <form className="request-workspace" onSubmit={event => { event.preventDefault(); void task.go(sendRequest) }}>
    <section className="panel request-address">
      <div className="request-address-control">
        <label className="request-label" htmlFor="playground-operation">Operation</label>
        <div className="request-address-select"><Tag value={endpoint.method}/><select id="playground-operation" value={endpoint.id}
          onChange={event => onSelect(event.target.value)}>
          {options.map(option => <option key={option.id} value={option.id}>{option.method} {option.path}</option>)}
        </select></div>
      </div>
      <div className="request-address-target"><span>Project target</span><code title={project.base_url}>{project.base_url}</code></div>
      <button className="primary" disabled={!canWrite || task.busy || Boolean(endpoint.eligibility_reason)} type="submit">
        <Send size={15}/>{task.busy ? 'Sending…' : 'Send request'}
      </button>
    </section>
    <Feedback {...task}/>
    <ResizablePanels label="Resize request and response panels" left={
      <section className="request-editor-pane" aria-label="Request">
        <div className="request-pane-head"><h2><Terminal size={15}/>Request</h2><span className="meta">{canWrite ? 'Contract inputs' : 'Viewer access'}</span></div>
        {endpoint.eligibility_reason ? <div className="request-unavailable">
          <LockKeyhole size={17}/><div><h3>Documentation only</h3><p>{endpoint.eligibility_reason}</p></div>
        </div> : <>
          <SegmentBar label="Request sections" options={tabs} value={requestTab} onChange={changeTab}/>
          {requestTab === 'json'
            ? <div className="request-editor-area"><CodeEditor value={requestText} onChange={setSource} readOnly={!canWrite} height={248} label="Request JSON"/></div>
            : <ParameterInputs section={requestTab} options={allowed[requestTab]}
              required={endpoint.parameters.filter(parameter => parameter.required).map(parameter => String(parameter.name))}
              values={request[requestTab]} readOnly={!canWrite} onChange={(key, value) => setRequest(current => {
                const section = { ...current[requestTab] }
                if (value === '') delete section[key]
                else section[key] = value
                return { ...current, [requestTab]: section }
              })}/>}
        </>}
      </section>
    } right={<ResponsePanel viewed={viewed} sending={task.busy}/>}/>
  </form>
}

function ParameterInputs({ section, options, required, values, readOnly, onChange }: {
  section: RequestSection
  options: string[]
  required: string[]
  values: Record<string, ParameterValue>
  readOnly: boolean
  onChange: (key: string, value: string) => void
}) {
  if (!options.length) {
    return <Empty title={'No ' + sectionNames[section].toLowerCase()}>This operation has no documented fields in this section.</Empty>
  }

  return <div className="request-parameter-area">
    <div className="request-table-wrap"><table>
      <thead><tr><th>Name</th><th>Value</th></tr></thead>
      <tbody>{options.map(name => {
        const matched = Object.keys(values).find(key => section === 'headers' ? key.toLowerCase() === name.toLowerCase() : key === name)
        return <tr key={name}><td><code>{name}</code>
          {(section === 'path_params' || required.includes(name)) && <small>Required</small>}</td>
          <td><input aria-label={name + ' value'} readOnly={readOnly} maxLength={512} value={matched === undefined ? '' : String(values[matched])}
            placeholder={section === 'headers' && name === 'Accept' ? 'application/json' : 'Enter value'}
            onChange={event => onChange(matched ?? name, event.target.value)}/></td></tr>
      })}</tbody>
    </table></div>
    <p className="request-inline-help">{section === 'headers' ? 'The runner accepts these headers for read-only requests.' : 'Use {{VARIABLE_NAME}} to reference a configured environment variable.'}</p>
  </div>
}

function HttpStatus({ status }: { status: number }) {
  const severity = status >= 400 ? ' error' : status >= 300 ? ' warning' : ' ok'
  return <span className={'request-http-status' + severity}><span/>{status} HTTP</span>
}

function ResponsePanel({ viewed, sending }: { viewed?: ViewedExchange; sending: boolean }) {
  const [tab, setTab] = useState<ResponseTab>('body')
  const copy = useTask()
  const response = viewed?.exchange
  const tabs: { key: ResponseTab; title: string; count?: number }[] = [
    { key: 'body', title: 'Body' }, { key: 'raw', title: 'Raw' },
    { key: 'headers', title: 'Headers', count: response ? Object.keys(response.headers).length : undefined },
  ]
  const value = response?.body
  const content = typeof value === 'string' ? value : json(value)

  return <section className="request-editor-pane" aria-label="Response">
    <div className="request-pane-head"><h2><Code2 size={15}/>{viewed?.saved ? 'Saved response' : 'Response'}</h2>{response &&
      <div className="request-response-meta" aria-live="polite"><HttpStatus status={response.status_code}/><span><Timer size={13}/>{response.duration_ms} ms</span></div>}</div>
    <SegmentBar label="Response sections" options={tabs} value={tab} onChange={setTab}/>
    <div aria-busy={sending} className="request-response-content">
      {sending ? <div className="request-response-skeleton" role="status"><span className="request-sr-only">Waiting for response</span><i/><i/><i/></div>
        : !response ? <Empty title="No response yet"><Play size={14}/>Send a request to inspect the response body and headers.</Empty>
        : <>
          <div className="request-response-title"><code>{response.method} {response.path}</code>
            <button type="button" className="secondary request-copy" disabled={copy.busy || (value == null && tab !== 'headers')}
              onClick={() => void copy.go(async () => {
                await navigator.clipboard.writeText(tab === 'headers' ? json(response.headers) : content)
              }, 'Copied to clipboard.')}><Copy size={13}/>Copy {tab === 'headers' ? 'headers' : 'body'}</button>
          </div>
          {tab === 'headers' ? <div className="request-table-wrap"><table>
            <thead><tr><th>Header</th><th>Value</th></tr></thead>
            <tbody>{Object.entries(response.headers).map(([name, header]) => <tr key={name}><td><code>{name}</code></td><td><code>{header}</code></td></tr>)}</tbody>
          </table>{!Object.keys(response.headers).length && <p className="request-inline-empty">No response headers were recorded.</p>}</div>
            : value == null ? <p className="request-inline-empty">The API returned an empty body.</p>
              : tab === 'raw' ? <pre className="request-raw" aria-label="Raw response body">{content}</pre>
                : <div className="request-editor-area"><CodeEditor value={content} height={262}
                  language={typeof value === 'string' ? 'text' : 'json'} label="Response body"/></div>}
          <Feedback {...copy}/>
        </>}
    </div>
  </section>
}
