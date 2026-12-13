import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { Activity, Bug as BugIcon, CheckCircle2, Clock3, GitCompareArrows, History, Play, RotateCcw, Search, Square, Telescope, Wrench, XCircle } from 'lucide-react'
import { motion } from 'motion/react'
import { api, date, pretty, scoped, streamRun, type Bug, type Project, type Run } from './api'
import { Empty, Feedback, Json, Modal, State, Tag, Title, useData, useProjectWrite, useTask } from './ui'
import './evidence.css'

const active = (state?: string) => state === 'running' || state === 'queued'
const bugStates = ['open', 'in_progress', 'resolved', 'false_positive', 'closed']
type Comparison = { changes: {test_id: string; name: string; before: string | null; after: string | null; change: string}[] }
type Investigation = { hypothesis: string; confidence: string; references: {path: string; excerpt: string; start_line: number; end_line: number}[] }
type Patch = { path: string; diff: string; reasoning: string }

export function Runs({project}: {project: Project}) {
  const {pathname} = useLocation()
  const id = pathname.split('/')[2]
  return id ? <RunDetails key={id} id={id} project={project}/> : <RunList project={project}/>
}

function RunList({project}: {project: Project}) {
  const list = useData(() => api<Run[]>(scoped('/test-runs', project)), [project.id])
  const canRun = useProjectWrite() && project.environment !== 'production'
  const [status, setStatus] = useState('')
  const [query, setQuery] = useState('')
  const task = useTask()
  const nav = useNavigate()
  function start() {
    void task.go(async () => {
      const run = await api<Run>('/test-runs','POST',{project_id:project.id})
      nav('/runs/'+run.id)
    })
  }
  return <>
    <Title name="Test runs" summary="Inspect saved request evidence and contract execution outcomes.">
      <button className="primary" onClick={start} disabled={task.busy || !canRun}><Play size={16}/>Run approved tests</button>
    </Title>
    <Feedback {...task}/>
    <section className="panel">
      <div className="panel-head evidence-toolbar"><h2><History size={16}/>Execution history</h2>
        <div className="actions">
          <label className="search"><Search size={15}/><input aria-label="Search runs" placeholder="Filter runs" value={query} onChange={e=>setQuery(e.target.value)}/></label>
          <select value={status} aria-label="Run status filter" onChange={e=>setStatus(e.target.value)}>
            <option value="">All statuses</option>{['queued','running','passed','failed','error','cancelled'].map(value=><option key={value} value={value}>{pretty(value)}</option>)}
          </select>
        </div>
      </div>
      <State resource={list}>{runs => {
        const matching = runs.filter(run => (!status || run.status === status) && (run.id + ' ' + (run.target || '')).toLowerCase().includes(query.trim().toLowerCase()))
        return matching.length ? <div className="table-wrap evidence-table"><table>
          <thead><tr><th>Run</th><th>Status</th><th>Results</th><th>Duration</th><th>Started</th></tr></thead>
          <tbody>{matching.map(run => <tr key={run.id}>
            <td><Link className="run-link" to={'/runs/'+run.id}><Play size={14}/>Run {run.id.slice(0,8)}</Link>{run.target&&<small>{run.target}</small>}</td>
            <td><Tag value={run.status}/></td><td>{run.passed} passed · {run.failed} failed</td>
            <td className="mono">{run.duration_ms == null ? '—' : Math.round(run.duration_ms)+' ms'}</td>
            <td>{date(run.created_at)}</td>
          </tr>)}</tbody>
        </table></div> : <Empty title={runs.length ? 'No matching runs' : 'No test runs yet'}>
          {runs.length ? 'Adjust the search or status filter.' : <Link to="/tests">Review and approve test cases to begin.</Link>}
        </Empty>
      }}</State>
    </section>
  </>
}

function RunDetails({id,project}: {id:string; project:Project}) {
  const canWrite = useProjectWrite()
  const canRun = canWrite && project.environment !== 'production'
  const history = useData(() => api<Run[]>(scoped('/test-runs',project)),[project.id])
  const details = useData(async () => {
    const run = await api<Run>('/test-runs/'+id)
    if (run.project_id !== project.id) throw new Error('This run belongs to a different project. Select its project to inspect it.')
    return run
  },[project.id,id])
  const [progress,setProgress] = useState<Run>()
  const [pollError,setPollError] = useState('')
  const [baseline,setBaseline] = useState('')
  const [comparison,setComparison] = useState<Comparison>()
  const task = useTask()
  const nav = useNavigate()
  const current = progress
    ? {...progress, results: progress.results?.length ? progress.results : details.data?.results}
    : details.data
  const pending = active(current?.status)

  useEffect(() => {
    if (!pending) return
    let stopped = false
    let terminalEvent = false
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const run = await api<Run>('/test-runs/'+id)
        if (stopped) return
        setProgress(run)
        setPollError('')
        if (active(run.status)) timer = setTimeout(poll,1000)
      } catch (error) {
        if (stopped) return
        setPollError(error instanceof Error ? error.message : 'Could not refresh execution progress.')
        timer = setTimeout(poll,3000)
      }
    }
    void streamRun(id,controller.signal,run=>{
      if (stopped) return
      if (active(run.status)) {
        setProgress(run)
      } else if (!terminalEvent) {
        terminalEvent = true
        void poll()
      }
    }).catch(()=>undefined).then(()=>{
      if (!stopped&&!terminalEvent) timer = setTimeout(poll,800)
    })
    return () => { stopped = true; controller.abort(); clearTimeout(timer) }
  },[id,pending])

  return <>
    <Title name={'Run '+id.slice(0,8)} summary="Follow the result of each deterministic assertion.">
      <Link className="secondary" to="/runs">All runs</Link>
      {pending && canWrite && <button className="secondary" disabled={task.busy} onClick={() => void task.go(async () => {
        await api('/test-runs/'+id+'/cancel','POST')
        setProgress(await api<Run>('/test-runs/'+id))
      },'Run cancelled.')}><Square size={15}/>Cancel run</button>}
      {current && !pending && current.failed > 0 && <button className="primary" disabled={task.busy || !canRun} onClick={() => void task.go(async () => {
        const next = await api<Run>('/test-runs/'+id+'/rerun-failed','POST')
        nav('/runs/'+next.id)
      })}><RotateCcw size={15}/>Rerun failed</button>}
    </Title>
    <Feedback {...task}/>
    <Feedback error={pollError || current?.error}/>
    <State resource={details}>{initial => {
      const run = current || initial
      return <>
        <section className="panel run-summary">
          <div className="panel-head"><h2><Activity size={16}/>Execution summary</h2><Tag value={run.status}/></div>
          <div className="run-metrics" role="status" aria-live="polite">
            <div><CheckCircle2 size={16} /><strong>{run.passed} passed</strong></div>
            <div><XCircle size={16} /><strong>{run.failed} failed</strong></div>
            <div><Clock3 size={16} /><strong>{Math.round(run.duration_ms ?? 0)} ms</strong></div>
          </div>
          <div className="run-progress">
            <progress aria-label="Run progress" value={run.passed+run.failed} max={Math.max(run.total,1)}/>
            <div className="meta"><span>{run.passed + run.failed} of {run.total} checks completed</span><span>{date(run.created_at)}{run.target && ' · '+run.target}</span></div>
          </div>
        </section>
        <section className="panel">
          <div className="panel-head"><h2>Endpoint results</h2></div>
          {run.results?.length ? <div className="result-list">
            {run.results.map(result => <details className="result-row" key={result.id}>
              <summary><span><strong>{result.name}</strong><code>{result.method} {result.path}</code></span><Tag value={result.status}/></summary>
              <div className="result-evidence">
                <p>Status {result.actual_status ?? 'unavailable'} · Expected {result.expected_status} · {Math.round(result.duration_ms)} ms</p>
                <h3>Assertions</h3><Json value={result.assertions}/>
                <div className="two-col"><div><h3>Request</h3><Json value={result.request}/></div><div><h3>Response</h3><Json value={result.response}/></div></div>
              </div>
            </details>)}
          </div> : <Empty title={pending ? 'Waiting for endpoint results' : 'No endpoint evidence was recorded'}/>}
        </section>
        {!pending && <section className="panel padded">
          <div className="panel-head"><h2><GitCompareArrows size={17}/>Compare runs</h2></div>
          <div className="actions">
            <label>Baseline run<select value={baseline} onChange={event => {setBaseline(event.target.value);setComparison(undefined)}}>
              <option value="">Select a completed run</option>
              {history.data?.filter(row=>row.id!==id&&!active(row.status)).map(row=><option key={row.id} value={row.id}>
                {row.id.slice(0,8)} · {date(row.created_at)}
              </option>)}
            </select></label>
            <button className="secondary" disabled={!baseline||task.busy} onClick={() => void task.go(async () => {
              setComparison(await api<Comparison>('/test-runs/'+id+'/compare?baseline='+encodeURIComponent(baseline)))
            })}>Compare</button>
          </div>
          {comparison && <div className="table-wrap"><table><thead><tr><th>Test</th><th>Baseline</th><th>Current</th><th>Change</th></tr></thead>
            <tbody>{comparison.changes.map(row => <tr key={row.test_id}><td>{row.name}</td><td>{row.before||'—'}</td><td>{row.after||'—'}</td><td><Tag value={row.change}/></td></tr>)}</tbody>
          </table></div>}
        </section>}
      </>
    }}</State>
  </>
}

export function Bugs({project}: {project:Project}) {
  const list = useData(() => api<Bug[]>(scoped('/bugs',project)+'&limit=100'),[project.id])
  const [filter,setFilter] = useState('')
  const [severity, setSeverity] = useState('')
  const [query, setQuery] = useState('')
  const [params, setParams] = useSearchParams()
  const selected = params.get('finding')
  const listedFinding = list.data?.find(bug=>bug.id===selected)
  const detail = useData(async()=>{
    if (!selected || listedFinding) return undefined
    const item = await api<Bug & {project_id:string}>('/bugs/'+encodeURIComponent(selected))
    if (item.project_id !== project.id) throw new Error('This finding belongs to another project.')
    return item
  },[selected,project.id,Boolean(listedFinding)])
  const finding = listedFinding ?? detail.data
  const closeFinding = () => setParams({}, {replace:true})
  return <>
    <Title name="Bug reports" summary="Review contract discrepancies backed by recorded assertions."/>
    <section className="panel">
      <div className="panel-head evidence-toolbar"><h2><BugIcon size={17}/>Findings</h2>
        <div className="actions">
          <label className="search"><Search size={15}/><input aria-label="Search findings" placeholder="Filter findings" value={query} onChange={event=>setQuery(event.target.value)}/></label>
          <select aria-label="Finding status filter" value={filter} onChange={event=>setFilter(event.target.value)}><option value="">All statuses</option>
            {bugStates.map(state=><option key={state} value={state}>{pretty(state)}</option>)}
          </select>
          <select aria-label="Severity filter" value={severity} onChange={event=>setSeverity(event.target.value)}>
            <option value="">All severities</option>{['critical','high','medium','low','info'].map(value=><option key={value} value={value}>{pretty(value)}</option>)}
          </select>
        </div>
      </div>
      <State resource={list}>{bugs => {
        const results = bugs.filter(bug => (!filter || bug.status === filter) && (!severity || bug.severity === severity) &&
          (bug.title+' '+bug.method+' '+bug.path).toLowerCase().includes(query.trim().toLowerCase()))
        return results.length ? <div className="table-wrap evidence-table"><table>
          <thead><tr><th>Finding</th><th>Severity</th><th>Status</th><th>Occurrences</th><th>Recorded</th></tr></thead>
          <tbody>{results.map(bug => <tr key={bug.id}>
            <td><button className="text-button" onClick={()=>setParams({finding:bug.id})}>{bug.title}</button><small><code>{bug.method} {bug.path}</code></small></td>
            <td><Tag value={bug.severity}/></td><td><Tag value={bug.status}/></td><td>{bug.occurrences}</td><td>{date(bug.created_at)}</td>
          </tr>)}</tbody>
        </table></div> : <Empty title={bugs.length ? 'No findings match these filters' : 'No findings yet'}>
          {bugs.length ? 'Adjust the search, severity, or status.' : 'Failed assertions appear here after execution.'}
        </Empty>
      }}</State>
    </section>
    {finding && <Finding key={finding.id} bug={finding} close={closeFinding} updated={list.refresh}/>}
    {selected && !finding && <Modal title="Finding details" onClose={closeFinding} wide>
      <State resource={detail}>{()=>null}</State>
    </Modal>}
  </>
}

function Finding({bug,close,updated}: {bug:Bug;close:()=>void;updated:()=>void}) {
  const canWrite = useProjectWrite()
  const [status,setStatus] = useState(bug.status)
  const [analysis,setAnalysis] = useState<Investigation>()
  const [patch,setPatch] = useState<Patch>()
  const task = useTask()
  return <Modal title="Finding details" onClose={close} wide>
    <motion.div className="finding-detail" initial={{opacity:.7}} animate={{opacity:1}} transition={{duration:.15}}>
    <h3>{bug.title}</h3><div className="actions wrap"><Tag value={bug.severity}/><code>{bug.method} {bug.path}</code><span className="meta">{date(bug.created_at)}</span></div>
    <div className="two-col"><div><h3>Expected</h3><Json value={bug.expected}/></div><div><h3>Observed</h3><Json value={bug.actual}/></div></div>
    <h3>Recorded evidence</h3><Json value={bug.evidence}/>
    <Feedback {...task}/>
    <div className="actions wrap">
      <button className="secondary" disabled={task.busy} onClick={()=>void task.go(async()=>setAnalysis(await api<Investigation>('/bugs/'+bug.id+'/analyze','POST')))}><Telescope size={15}/>Find related source</button>
      {canWrite && <button className="secondary" disabled={task.busy} onClick={()=>void task.go(async()=>setPatch(await api<Patch>('/bugs/'+bug.id+'/recommend-fix','POST')))}><Wrench size={15}/>Propose fix</button>}
    </div>
    {analysis && <section><h3>Investigation hypothesis</h3><p>{analysis.hypothesis}</p><p className="meta">{analysis.confidence}</p>
      {analysis.references.map(ref=><details key={ref.path+ref.start_line}><summary>{ref.path}:{ref.start_line}–{ref.end_line}</summary><pre className="code">{ref.excerpt}</pre></details>)}</section>}
    {patch && <section><h3>Suggested patch</h3><p>{patch.reasoning}</p><pre className="code">{patch.diff}</pre></section>}
    {canWrite && <form onSubmit={event=>{event.preventDefault();void task.go(async()=>{await api('/bugs/'+bug.id,'PATCH',{status});updated();close()})}}>
      <label>Finding status<select value={status} onChange={event=>setStatus(event.target.value)}>{bugStates.map(state=><option key={state} value={state}>{pretty(state)}</option>)}</select></label>
      <button className="primary" disabled={task.busy||status===bug.status}>Update status</button>
    </form>}
    </motion.div>
  </Modal>
}
