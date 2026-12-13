import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Braces, CheckCircle2, ClipboardCheck, FileJson2, Search, Sparkles } from 'lucide-react'
import { api, requestExamples, type Case, type Endpoint, type Project } from './api'
import { Feedback, State, Tag, Title, useData, useProjectWrite, useTask } from './ui'
import { ProviderStatus, StudioEmpty, StudioPanel, StudioSkeleton, type Provider } from './Studio'

type Draft = Pick<Case, 'id' | 'name' | 'endpoint_id' | 'status'>
type DraftBatch = {cases: Draft[]; source: string; notice?: string}

function hasExamples(endpoint: Endpoint) {
  const values = requestExamples(endpoint)
  return endpoint.parameters.every(p=>{
    if (p.in !== 'path' && !p.required) return true
    const section = p.in === 'path' ? values.path_params : p.in === 'query' ? values.params : p.in === 'header' ? values.headers : {}
    return typeof p.name === 'string' && Object.hasOwn(section, p.name)
  })
}

export default function Generation({project}: {project: Project}) {
  const canWrite = useProjectWrite()
  const resource = useData(async ()=>{
    const [provider, endpoints] = await Promise.all([
      api<Provider>('/ai/status'),
      api<Endpoint[]>('/projects/'+project.id+'/endpoints'),
    ])
    return {provider, endpoints}
  }, [project.id])
  const [mode, setMode] = useState<'objective'|'contract'>('objective')
  const [instruction, setInstruction] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const [filter, setFilter] = useState('')
  const [batch, setBatch] = useState<DraftBatch>()
  const task = useTask()
  const contracts = resource.data?.endpoints
  const usable = useMemo(()=>contracts?.filter(endpoint=>['GET','HEAD'].includes(endpoint.method) && !endpoint.eligibility_reason && Boolean(endpoint.expected_status) && hasExamples(endpoint)) ?? [],[contracts])
  const visible = usable.filter(endpoint=>(endpoint.path+' '+endpoint.summary).toLowerCase().includes(filter.trim().toLowerCase()))
  const objectiveContracts = usable.filter(endpoint=>endpoint.method==='GET')
  const suggestions = objectiveContracts.slice(0,3)
  const byId = new Map(contracts?.map(endpoint=>[endpoint.id,endpoint]))
  const selected = chosen.filter(id=>usable.some(endpoint=>endpoint.id===id))
  const canGenerate = mode === 'objective' ? objectiveContracts.length > 0 && instruction.trim().length >= 3 : selected.length > 0
  function generate() {
    if (!canWrite || !canGenerate) return
    void task.go(async ()=>{
      if (mode === 'objective') {
        setBatch(await api<DraftBatch>('/ai/natural-language-test','POST',{project_id: project.id, instruction:instruction.trim()}))
      } else {
        const cases = await api<Case[]>('/tests/generate','POST',{project_id:project.id, endpoint_ids:selected})
        setBatch({cases,source:'Contract rules'})
      }
    })
  }
  return <div className="studio-content">
    <Title name="Generate tests" summary="Turn documented endpoints into checks your team can review and approve.">
      <Link className="secondary" to="/tests"><ClipboardCheck size={15}/>Test cases</Link>
    </Title>
    {resource.loading && !resource.data ? <StudioSkeleton rows={5}/> : <State resource={resource}>{({provider})=><>
      {!canWrite ? <StudioPanel title="Generation setup" icon={Sparkles} action={<ProviderStatus provider={provider}/>}>
        <StudioEmpty icon={ClipboardCheck} title="Test case access" action={<Link className="secondary" to="/tests">Open Test cases</Link>}>
          Generation is available to workspace developers and administrators. You can inspect existing cases.
        </StudioEmpty>
      </StudioPanel> : !usable.length ? <StudioPanel title="Contract source" icon={FileJson2}>
        <StudioEmpty icon={Braces} title="Add an executable contract to get started" action={<Link className="secondary" to="/explorer">Open API Explorer</Link>}>
          Import a specification with a documented success response and example values for required parameters.
        </StudioEmpty>
      </StudioPanel> : <div className="studio-columns studio-generation">
        <StudioPanel title="Generation setup" icon={Sparkles} action={<ProviderStatus provider={provider}/>}>
          <form className="studio-body" onSubmit={event=>{event.preventDefault();generate()}}>
            <div className="studio-segments" role="group" aria-label="Generation method">
              <button type="button" aria-pressed={mode==='objective'} onClick={()=>setMode('objective')}><Sparkles size={15}/>Describe an objective</button>
              <button type="button" aria-pressed={mode==='contract'} onClick={()=>setMode('contract')}><FileJson2 size={15}/>Select endpoints</button>
            </div>
            {mode==='objective' ? <>
              <label>What should SentriQ verify?<textarea value={instruction} onChange={event=>setInstruction(event.target.value)} minLength={3} maxLength={1500} rows={5} placeholder="Check that the product catalog returns the documented response schema." required/></label>
              {suggestions.length > 0 && <div className="studio-chip-row" aria-label="Suggested objectives">
                {suggestions.map(endpoint=><button type="button" className="studio-chip" key={endpoint.id} onClick={()=>setInstruction('Verify the contract for '+endpoint.path+'.')}><Braces size={13}/>{endpoint.path}</button>)}
              </div>}
              <p className="studio-note">{provider.configured?'The configured model selects relevant GET endpoints from your contracts.':'Describe a documented GET endpoint or an area such as inventory. SentriQ matches it against imported contracts.'}</p>
              {!objectiveContracts.length&&<p className="studio-note">Objective-based generation requires a GET contract. Use Select endpoints for HEAD contracts.</p>}
            </> : <>
              <label className="studio-search"><Search size={16}/><input aria-label="Filter endpoints" type="search" value={filter} onChange={event=>setFilter(event.target.value)} placeholder="Filter by path or summary"/></label>
              <div className="studio-endpoint-list" aria-label="Eligible endpoints">
                {visible.map(endpoint=><label className="studio-choice" key={endpoint.id}>
                  <input type="checkbox" checked={selected.includes(endpoint.id)} onChange={event=>setChosen(previous=>event.target.checked?[...previous,endpoint.id]:previous.filter(id=>id!==endpoint.id))} disabled={selected.length>=60 && !selected.includes(endpoint.id)}/>
                  <Tag value={endpoint.method}/><code>{endpoint.path}</code>
                </label>)}
                {visible.length===0&&<p className="studio-note">No endpoints match this filter.</p>}
              </div>
              <p className="studio-note">{selected.length} selected</p>
            </>}
            <Feedback {...task}/>
            {!task.busy && !task.error && batch?.notice && <p role="status" className="studio-note">{batch.notice}</p>}
            <div className="studio-form-footer">
              <span>{usable.length} eligible {usable.length===1?'operation':'operations'}</span>
              <button className="primary" disabled={task.busy||!canGenerate}><Sparkles size={16}/>{task.busy?'Generating…':'Generate drafts'}</button>
            </div>
          </form>
        </StudioPanel>
        <StudioPanel title="Review drafts" icon={ClipboardCheck} action={batch&&<Tag value={batch.source}/>}>
          {task.busy ? <StudioSkeleton/> : batch?.cases.length ? <>
            <div className="studio-draft-list">
              {batch.cases.map(row=><Link className="studio-result-row" to={'/tests?case='+encodeURIComponent(row.id)} key={row.id}>
                <CheckCircle2 size={16} aria-hidden="true"/><span><strong>{row.name}</strong><code>{byId.get(row.endpoint_id)?.path || 'Imported endpoint'}</code></span><Tag value={row.status}/>
              </Link>)}
            </div>
            <div className="studio-body studio-review-footer"><Link className="secondary" to="/tests">Review in Test cases</Link></div>
          </> : <StudioEmpty icon={ClipboardCheck} title={batch?'No matching drafts':'No drafts generated yet'}>
            {batch?'Try a documented endpoint path or select eligible operations directly.':'Generated cases appear here for review. Approve a draft in Test cases before running it.'}
          </StudioEmpty>}
        </StudioPanel>
      </div>}
    </>}</State>}
  </div>
}
