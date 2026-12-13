import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, BookOpen, Bot, Braces, ChevronRight, Cpu, FileCode2, FileUp, GitBranch, Github, ListTree, Search, Send, Sparkles } from 'lucide-react'
import { api, date, pretty, scoped, type Project } from './api'
import { Feedback, Json, Modal, State, Title, useData, useProjectWrite, useTask } from './ui'
import { ProviderStatus, StudioEmpty, StudioPanel, StudioSkeleton, type Provider } from './Studio'

const CodeEditor = lazy(()=>import('./CodeEditor'))
type Message = { id:string; role:string; content:string; sources:string[] }
type Trace = { id:string; kind:string; source:string; steps:string[]; usage:Record<string,unknown>; created_at:string }
type Source = { path:string; lines:number; revision:string }
type Hit = { path:string; start_line:number; end_line:number; excerpt:string; score:number }
type Snapshot = { indexed:number; unchanged:number; excluded:number; removed:number; revision?:string; omitted?:number }

export default function Intelligence({page,project}: {page:string;project:Project}) {
  if (page==='assistant') return <Assistant project={project}/>
  if (page==='repository') return <Repository project={project}/>
  return <Integrations project={project}/>
}

const suggestions = [
  {title:'Summarize the API',prompt:'What endpoints and response contracts are imported in this project?',icon:Braces},
  {title:'Review open findings',prompt:'Which findings are open, and what does their recorded evidence show?',icon:Activity},
  {title:'Locate implementation code',prompt:'Which indexed source files are most relevant to the imported API endpoints?',icon:FileCode2},
]

function Assistant({project}: {project:Project}) {
  const data = useData(async () => {
    const [provider,messages,traces] = await Promise.all([
      api<Provider>('/ai/status'),
      api<Message[]>(scoped('/ai/chat',project)),
      api<Trace[]>(scoped('/ai/agent-runs',project)),
    ])
    return {provider,messages,traces}
  },[project.id])
  const [question,setQuestion] = useState('')
  const [pending,setPending] = useState('')
  const task = useTask()
  const transcript = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const messages = data.data?.messages
  useEffect(()=>{
    const target = transcript.current
    if (target) target.scrollTop = target.scrollHeight
  },[messages,pending])
  function send() {
    const message = question.trim()
    if (message.length < 2 || task.busy) return
    void task.go(async ()=>{
      setPending(message)
      try {
        await api('/ai/chat','POST',{project_id:project.id,message})
        setQuestion('')
        data.refresh()
      } finally {
        setPending('')
      }
    })
  }
  return <div className="studio-content">
    <Title name="AI assistant" summary="Ask about this project’s API contracts, findings, and indexed code.">
      <Link className="secondary" to="/generate"><Sparkles size={15}/>Generate tests</Link>
    </Title>
    {data.loading&&!data.data?<StudioSkeleton rows={5}/>:<State resource={data}>{({provider,messages,traces})=><div className="studio-columns studio-chat-layout">
      <StudioPanel title="Project conversation" icon={Bot} action={<ProviderStatus provider={provider}/>} className="studio-chat">
        <div className="studio-transcript" ref={transcript} aria-label="Conversation" role="log" aria-live="polite">
          {messages.length===0&&!pending?<div className="studio-chat-start">
            <StudioEmpty icon={Sparkles} title="What would you like to inspect?">Use a suggested question or ask about a contract, a run, or a finding.</StudioEmpty>
            <div className="studio-suggestions">{suggestions.map(({title,prompt,icon:Icon})=><button type="button" key={title} onClick={()=>{setQuestion(prompt);input.current?.focus()}}><Icon size={16}/>{title}<ChevronRight size={15}/></button>)}</div>
          </div>:messages.map(entry=><ChatMessage key={entry.id} entry={entry}/>)}
          {pending&&<><ChatMessage entry={{id:'pending',role:'user',content:pending,sources:[]}}/><div className="studio-thinking" role="status"><Bot size={15}/>Looking through project records…</div></>}
        </div>
        <form className="studio-chat-form" onSubmit={event=>{event.preventDefault();send()}}>
          <label><span className="studio-visually-hidden">Your question</span><textarea ref={input} value={question} onChange={event=>setQuestion(event.target.value)} maxLength={2000} required rows={3}
            onKeyDown={event=>{if((event.metaKey||event.ctrlKey)&&event.key==='Enter'){event.preventDefault();send()}}}
            placeholder="Ask a question about this project…"/></label>
          <Feedback {...task}/>
          <div className="studio-form-footer">
            <span>{provider.configured?'Uses project records and the configured model':'Uses local project records'}</span>
            <button className="primary" disabled={task.busy||question.trim().length<2}><Send size={15}/>{task.busy?'Sending…':'Send'}</button>
          </div>
        </form>
      </StudioPanel>
      <StudioPanel title="Agent activity" icon={Activity}>
        {traces.length?<div className="studio-results studio-traces">
          {traces.map(trace=><details key={trace.id}>
            <summary><span><strong>{pretty(trace.kind)}</strong><small>{trace.source} · {date(trace.created_at)}</small></span><ChevronRight size={15}/></summary>
            <ol>{trace.steps.map((step,index)=><li key={step+index}>{pretty(step)}</li>)}</ol>
            {Object.keys(trace.usage).length>0&&<Json value={trace.usage}/>}
          </details>)}
        </div>:<StudioEmpty icon={Activity} title="No agent activity">Generation and assistant requests appear here.</StudioEmpty>}
      </StudioPanel>
    </div>}</State>}
  </div>
}

function ChatMessage({entry}: {entry:Message}) {
  const assistant = entry.role!=='user'
  return <article className={'studio-message '+(assistant?'is-assistant':'is-human')}>
    <header><span className="studio-message-avatar">{assistant?<Bot size={15}/>:<span aria-hidden="true">Y</span>}</span><strong>{assistant?'SentriQ':'You'}</strong></header>
    <p>{entry.content}</p>
    {entry.sources.length>0&&<ul aria-label="Response sources">{entry.sources.map((source,index)=><li key={source+index}><BookOpen size={13}/>{source}</li>)}</ul>}
  </article>
}

function suffixLanguage(path: string) {
  const suffix = path.split('.').pop()?.toLowerCase()
  if (suffix==='py') return 'python'
  if (suffix==='js'||suffix==='jsx') return 'javascript'
  if (suffix==='ts'||suffix==='tsx') return 'typescript'
  return suffix==='json'?'json':'text'
}

function Repository({project}: {project:Project}) {
  const canWrite = useProjectWrite()
  const files = useData(()=>api<Source[]>(scoped('/repositories/files',project)),[project.id])
  const [params,setParams] = useSearchParams()
  const submitted = params.get('q') || ''
  const targetFile = params.get('file') || ''
  const search = useData(()=>submitted.trim().length>=2
    ? api<Hit[]>('/repositories/search','POST',{project_id:project.id,query:submitted,...(targetFile&&{path:targetFile})})
    : Promise.resolve(undefined),[project.id,submitted,targetFile])
  const [fileFilter,setFileFilter] = useState('')
  const [showUpload,setShowUpload] = useState(false)
  const [snapshot,setSnapshot] = useState<Snapshot>()
  const entries = files.data?.filter(file=>file.path.toLowerCase().includes(fileFilter.trim().toLowerCase())) ?? []
  function submit(text: string, file?:string) {
    const next = new URLSearchParams({q:text})
    if (file) next.set('file',file)
    if (text === submitted && (file||'') === targetFile) search.refresh()
    else setParams(next)
  }
  const hits = search.data ?? []
  return <div className="studio-content">
    <Title name="Repository intelligence" summary="Search indexed source and inspect relevant code with file and line references.">
      {canWrite&&<>
        <Link className="secondary" to="/integrations"><Github size={16}/>Import from GitHub</Link>
        <button className="primary" onClick={()=>setShowUpload(true)}><FileUp size={16}/>Index files</button>
      </>}
    </Title>
    {snapshot&&<p className="notice" role="status">{snapshot.indexed} indexed · {snapshot.unchanged} unchanged · {snapshot.excluded} excluded</p>}
    <div className="studio-columns studio-repo-layout">
      <StudioPanel title="Source files" icon={ListTree}>
        {files.data&&files.data.length>0&&<label className="studio-search studio-file-filter"><Search size={15}/><input aria-label="Filter source files" type="search" value={fileFilter} onChange={event=>setFileFilter(event.target.value)} placeholder="Find a file"/></label>}
        {files.loading&&!files.data?<StudioSkeleton/>:<State resource={files}>{all=>entries.length?<div className="studio-file-list">
          {entries.map(file=><button className={'studio-workflow-link '+(targetFile===file.path?'is-active':'')} key={file.path} onClick={()=>submit(file.path,file.path)} aria-pressed={targetFile===file.path} title={file.path}>
            <FileCode2 size={15}/><span><code>{file.path}</code><small>{file.lines} lines{file.revision&&' · '+file.revision.slice(0,10)}</small></span>
          </button>)}
        </div>:<StudioEmpty icon={FileCode2} title={all.length?'No files match the filter':'No source files indexed'}>
          {!all.length&&canWrite&&'Index source files or import a GitHub revision.'}
        </StudioEmpty>}</State>}
      </StudioPanel>
      <StudioPanel title="Code search" icon={Search}>
        <SourceSearch key={submitted} initial={submitted} busy={Boolean(submitted&&search.loading)} submit={submit}/>
        {!submitted ? <StudioEmpty icon={Search} title="Find where an endpoint is implemented">Search for a route, a function name, or a response field.</StudioEmpty>
          : search.loading&&search.data===undefined ? <StudioSkeleton/>
          : search.error ? <div className="studio-body"><Feedback error={search.error}/><button className="secondary" onClick={search.refresh}>Retry</button></div>
          : hits.length ? <div key={submitted+'|'+targetFile} className="studio-results studio-code-results">
            {hits.map((hit,index)=><CodeMatch key={hit.path+':'+hit.start_line} hit={hit} initiallyOpen={index===0}/>)}
          </div> : <StudioEmpty icon={Search} title="No matching source excerpts">{canWrite?'Try a shorter query or index the relevant repository files.':'Try a shorter query or a different search term.'}</StudioEmpty>}
      </StudioPanel>
    </div>
    {canWrite&&showUpload&&<UploadDialog project={project} close={()=>setShowUpload(false)} saved={result=>{setSnapshot(result);files.refresh();if(submitted)search.refresh()}}/>}
  </div>
}

function SourceSearch({initial,busy,submit}: {initial:string;busy:boolean;submit:(value:string)=>void}) {
  const [query,setQuery] = useState(initial)
  return <form className="studio-search-form" onSubmit={event=>{event.preventDefault();submit(query.trim())}}>
    <label className="studio-search"><Search size={16}/><input type="search" aria-label="Search terms" value={query} onChange={event=>setQuery(event.target.value)} minLength={2} maxLength={2000} placeholder="Search endpoints, symbols, or file paths" required/></label>
    <button className="primary" disabled={query.trim().length<2||busy}>{busy?'Searching…':'Search index'}</button>
  </form>
}

function CodeMatch({hit,initiallyOpen}: {hit:Hit;initiallyOpen:boolean}) {
  const [expanded,setExpanded]=useState(initiallyOpen)
  return <details open={expanded} onToggle={event=>setExpanded(event.currentTarget.open)}>
    <summary><span><code>{hit.path}</code><small>Lines {hit.start_line}–{hit.end_line}</small></span><ChevronRight size={15}/></summary>
    {expanded&&<Suspense fallback={<StudioSkeleton rows={2}/>}><CodeEditor value={hit.excerpt} language={suffixLanguage(hit.path)} readOnly height={Math.min(320,Math.max(104,hit.excerpt.split('\n').length*20+30))} label={'Excerpt from '+hit.path}/></Suspense>}
  </details>
}

function UploadDialog({project,close,saved}: {project:Project;close:()=>void;saved:(result:Snapshot)=>void}) {
  const [selected,setSelected] = useState<File[]>([])
  const task = useTask()
  return <Modal title="Index source files" onClose={close}><form onSubmit={event=>{event.preventDefault();void task.go(async()=>{
    if(selected.length>64||selected.some(file=>file.size>64000)||selected.reduce((sum,file)=>sum+file.size,0)>512000) {
      throw new Error('Select up to 64 files, each under 64 KB and 512 KB combined.')
    }
    const source = await Promise.all(selected.map(async file=>({path:file.webkitRelativePath||file.name,content:await file.text()})))
    saved(await api<Snapshot>('/repositories/index','POST',{project_id:project.id,files:source}))
    close()
  })}}>
    <label>Source files<input type="file" multiple accept=".py,.js,.ts,.jsx,.tsx,.go,.java,.rb,.rs" onChange={event=>setSelected(Array.from(event.target.files||[]))}/></label>
    <p className="studio-note">Select source files you are authorized to index. Up to 64 files per import.</p>
    <Feedback {...task}/>
    <div className="actions end"><button type="button" className="secondary" onClick={close}>Cancel</button><button className="primary" disabled={!selected.length||task.busy}><FileUp size={15}/>{task.busy?'Indexing…':'Index selected files'}</button></div>
  </form></Modal>
}

function Integrations({project}: {project:Project}) {
  const canWrite = useProjectWrite()
  const provider = useData(()=>api<Provider>('/ai/status'),[])
  const [repository,setRepository] = useState('')
  const [branch,setBranch] = useState('main')
  const [token,setToken] = useState('')
  const [snapshot,setSnapshot] = useState<Snapshot>()
  const task = useTask()
  return <div className="studio-content">
    <Title name="Integrations" summary="Connect source context and see which model is available to your project."/>
    <div className="studio-columns studio-integrations">
      <StudioPanel title="GitHub" icon={Github}>
        {canWrite?<form className="studio-body" onSubmit={event=>{event.preventDefault();void task.go(async()=>{
          const result = await api<Snapshot>('/repositories/connect','POST',{project_id:project.id,repository:repository.trim(),branch:branch.trim(),...(token&&{token})})
          setSnapshot(result)
          setToken('')
        },'Repository revision imported.')}}>
          <p>Index a repository revision for source search and evidence review.</p>
          <label>Repository<input required value={repository} placeholder="owner/repository" maxLength={201} onChange={event=>setRepository(event.target.value)}/></label>
          <label>Branch<input required value={branch} maxLength={128} onChange={event=>setBranch(event.target.value)}/></label>
          <label>Read token <span className="studio-note">Optional for public repositories</span><input type="password" value={token} autoComplete="off" onChange={event=>setToken(event.target.value)}/></label>
          <p className="studio-note">Use a token scoped to the repository with read access to its contents.</p>
          <Feedback {...task}/>
          <button className="primary" disabled={task.busy||!repository.trim()||!branch.trim()}><GitBranch size={16}/>{task.busy?'Importing…':'Import revision'}</button>
        </form>:<StudioEmpty icon={Github} title="Repository import access" action={<Link className="secondary" to="/repository">View indexed files</Link>}>
          Workspace developers and administrators can import a repository revision.
        </StudioEmpty>}
        {snapshot&&<div className="studio-integration-result">
          <span><strong>{snapshot.indexed} indexed</strong> · {snapshot.unchanged} unchanged · {snapshot.excluded} excluded</span>
          {snapshot.revision&&<code>{snapshot.revision}</code>}
          <Link className="secondary" to="/repository">View indexed files</Link>
        </div>}
      </StudioPanel>
      <StudioPanel title="Model provider" icon={Cpu} action={provider.data&&<ProviderStatus provider={provider.data}/>}>
        {provider.loading&&!provider.data?<StudioSkeleton/>:<State resource={provider}>{model=><div className="studio-body">
          <p>{model.configured?'This project can use model-backed generation, assistant answers, and fix suggestions.':'Configure a supported model on the backend to enable model-backed generation and fix suggestions.'}</p>
          {model.configured?<dl className="studio-description"><div><dt>Provider</dt><dd>{model.provider}</dd></div><div><dt>Model</dt><dd>{model.model||'Default'}</dd></div></dl>
            :<dl className="studio-description"><div><dt>Supported providers</dt><dd>Gemini, OpenAI-compatible, Ollama</dd></div><div><dt>Server configuration</dt><dd><code>LLM_PROVIDER</code>, <code>LLM_MODEL</code></dd></div></dl>}
          <Link className="secondary" to="/generate">Open test generation</Link>
        </div>}</State>}
      </StudioPanel>
    </div>
  </div>
}
