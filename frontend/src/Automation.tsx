import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeChangeset, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { CalendarClock, ClipboardCheck, Clock3, Layers3, Play, Plus, Save, Trash2, Workflow as WorkflowIcon } from 'lucide-react'
import { api, date, scoped, type Case, type Project } from './api'
import { Feedback, Modal, State, Tag, Title, useData, useProjectWrite, useTask } from './ui'
import { StudioEmpty, StudioPanel, StudioSkeleton } from './Studio'

type Condition = 'passed'|'failed'|'always'
type Binding = {from_step:string; field:string; section:'params'|'path_params'; parameter:string}
type Point = {x:number;y:number}
type Step = {key:string; test_id:string; depends_on:string[]; when:Condition; bindings?:Binding[]; position?:Point|null}
type Graph = {id:string; name:string; steps:Step[]}
type Timer = {id:string; name:string; next_at:string; interval_minutes:number; enabled:boolean; last_error?:string; last_run_id?:string}
type Execution = {id:string; workflow_id:string; status:string; created_at:string; results:{key:string;test_id:string;status:string;error?:string}[]}
type FlowNode = Node<{title:string; method?:string; path?:string; order:number; readOnly:boolean},'contract'>
type PositionMap = Record<string,Point>
const active = (status:string) => status==='queued'||status==='running'

function ContractNode({data, selected}: NodeProps<FlowNode>) {
  return <div className={'studio-flow-node'+(selected?' is-selected':'')}>
    {data.order>0&&<Handle type="target" position={Position.Left} isConnectable={!data.readOnly}/>}
    <div className="studio-node-meta"><span>Step {data.order+1}</span>{data.method&&<Tag value={data.method}/>}</div>
    <strong title={data.title}>{data.title}</strong>
    {data.path&&<code title={data.path}>{data.path}</code>}
    <Handle type="source" position={Position.Right} isConnectable={!data.readOnly}/>
  </div>
}
const nodeTypes = {contract:ContractNode}

function buildNodes(steps: Step[], cases: Map<string, Case>, positions: PositionMap, current: string, readOnly: boolean): FlowNode[] {
  const depth: Record<string,number> = {}
  const lanes: Record<number,number> = {}
  return steps.map((step,index)=>{
    const test = cases.get(step.test_id)
    const column = step.depends_on.length ? Math.max(...step.depends_on.map(parent=>(depth[parent]??0)+1)) : 0
    const lane = lanes[column] ?? 0
    lanes[column] = lane+1
    depth[step.key] = column
    return {
      id: step.key,
      type: 'contract',
      selected: current===step.key,
      position: positions[step.key] ?? step.position ?? {x:36+column*248,y:42+lane*125},
      data: {title:test?.name || 'Unavailable test case', method:test?.method, path:test?.path, order:index, readOnly},
    }
  })
}

export default function Automation({project}: {project: Project}) {
  const canWrite = useProjectWrite()
  const data = useData(async ()=>{
    const [cases, graphs, timers] = await Promise.all([
      api<Case[]>(scoped('/tests',project)+'&limit=200'),
      api<Graph[]>(scoped('/workflows',project)),
      api<Timer[]>(scoped('/schedules',project)),
    ])
    return {cases,graphs,timers}
  }, [project.id])
  const history = useData(()=>api<Execution[]>(scoped('/workflow-runs',project)), [project.id])
  const task = useTask()
  const [params,setParams]=useSearchParams()
  const pane = params.get('view') === 'runs' ? 'runs' : params.get('view') === 'schedules' ? 'schedules' : 'builder'
  const saved = data.data?.graphs.find(graph=>graph.id===params.get('workflow'))
  const [name,setName]=useState('')
  const [draft,setDraft]=useState<Step[]>([])
  const [inspected,setInspected]=useState('')
  const [positions,setPositions]=useState<PositionMap>({})
  const [choice,setChoice]=useState('')
  const [watch,setWatch]=useState('')
  const [createSchedule,setCreateSchedule]=useState(false)
  const [removeSchedule,setRemoveSchedule]=useState<Timer>()
  const [notice,setNotice]=useState('')
  const cases = data.data?.cases
  const approved = cases?.filter(test=>test.status==='approved') ?? []
  const selectedCase = approved.find(test=>test.id===choice)?.id ?? approved[0]?.id
  const isProduction = project.environment.toLowerCase() === 'production'
  const canRun = canWrite && !isProduction
  const lookup = useMemo(()=>new Map(cases?.map(test=>[test.id,test])),[cases])
  const readOnly = !canWrite || Boolean(saved)
  const steps = saved?.steps ?? draft
  const currentStep = steps.find(step=>step.key===inspected) ?? steps[steps.length-1]
  const nodes = useMemo(()=>buildNodes(steps,lookup,readOnly?{}:positions,currentStep?.key || '',readOnly),[steps,lookup,positions,currentStep?.key,readOnly])
  const edges: Edge[] = steps.flatMap(step=>step.depends_on.map(parent=>({id:parent+'-'+step.key,source:parent,target:step.key,type:'smoothstep',label:step.when==='passed'?undefined:step.when})))
  const runs = history.data ?? []
  const knownWatch = runs.find(run=>run.id===watch)
  const refreshing = (watch && (!knownWatch || active(knownWatch.status))) || runs.some(run=>active(run.status))
  useEffect(()=>{
    if (pane!=='runs' || !refreshing || history.loading || history.error) return
    const timer = window.setTimeout(history.refresh,1400)
    return ()=>window.clearTimeout(timer)
  },[history.error,history.loading,history.refresh,pane,refreshing])

  function changePane(next: 'builder'|'runs'|'schedules', graph?: string) {
    const values = new URLSearchParams()
    if (next!=='builder') values.set('view',next)
    if (graph) values.set('workflow',graph)
    setParams(values)
  }
  function move(changes: NodeChangeset<FlowNode>) {
    if (readOnly) return
    const updated = changes.applyTo(nodes)
    if (updated.some((node,index)=>node.position.x!==nodes[index]?.position.x||node.position.y!==nodes[index]?.position.y)) {
      setPositions(Object.fromEntries(updated.map(node=>[node.id,node.position])))
    }
  }
  function addStep() {
    if (readOnly || !selectedCase || draft.length>=16) return
    const key = 'step_'+crypto.randomUUID().slice(0,8)
    setDraft(previous=>[...previous,{key,test_id:selectedCase,depends_on:previous.length?[previous[previous.length-1].key]:[],when:'passed'}])
    setInspected(key)
  }
  function updateStep(key: string, changes: Partial<Step>) {
    setDraft(previous=>previous.map(step=>step.key===key?{...step,...changes}:step))
  }
  function connect(source: string|null, target: string|null) {
    if (!source || !target || readOnly) return
    const from = draft.findIndex(step=>step.key===source)
    const to = draft.findIndex(step=>step.key===target)
    if (from<0 || to<=from) {
      setNotice('Connect an earlier step to a later step.')
      return
    }
    setNotice('')
    updateStep(target,{depends_on:[...new Set([...draft[to].depends_on,source])]})
  }
  function removeStep(key: string) {
    setDraft(previous=>previous.filter(step=>step.key!==key).map(step=>({
      ...step,
      depends_on:step.depends_on.filter(parent=>parent!==key),
      bindings:step.bindings?.filter(binding=>binding.from_step!==key),
    })))
  }
  function save() {
    if (!canRun) return
    void task.go(async()=>{
      const savedSteps = draft.map(step=>({...step,position:positions[step.key] ?? step.position}))
      const graph = await api<Graph>('/workflows','POST',{project_id:project.id,name:name.trim(),steps:savedSteps})
      setDraft([]);setName('');setPositions({})
      changePane('builder',graph.id)
      data.refresh()
    },'Workflow saved.')
  }
  function run(graph: Graph) {
    if (!canRun) return
    void task.go(async()=>{
      const execution = await api<Execution>('/workflows/'+graph.id+'/execute','POST')
      setWatch(execution.id)
      changePane('runs',graph.id)
      history.refresh()
    },'Workflow queued.')
  }
  function duplicate(graph: Graph) {
    setDraft(graph.steps)
    setName((graph.name+' copy').slice(0,120))
    setPositions({})
    setInspected('')
    changePane('builder')
  }
  return <div className="studio-content">
    <Title name="Workflows" summary="Connect approved checks and schedule regression runs.">
      {canWrite&&pane==='schedules'&&<button className="primary" disabled={!canRun||!approved.length} onClick={()=>setCreateSchedule(true)}><CalendarClock size={16}/>New schedule</button>}
      {canWrite&&pane==='builder'&&saved&&<button className="primary" disabled={!canRun||task.busy} onClick={()=>run(saved)}><Play size={16}/>Run workflow</button>}
    </Title>
    {canWrite&&isProduction&&<p className="notice">Switch to a non-production project environment to create or run workflows and schedules.</p>}
    <div className="studio-segments" role="group" aria-label="Workflow sections">
      <button type="button" aria-pressed={pane==='builder'} onClick={()=>changePane('builder',saved?.id)}><WorkflowIcon size={15}/>Builder</button>
      <button type="button" aria-pressed={pane==='runs'} onClick={()=>changePane('runs',saved?.id)}><Clock3 size={15}/>Execution history</button>
      <button type="button" aria-pressed={pane==='schedules'} onClick={()=>changePane('schedules')}><CalendarClock size={15}/>Schedules</button>
    </div>
    <Feedback {...task}/>
    {data.loading&&!data.data ? <StudioSkeleton rows={5}/> : <State resource={data}>{({graphs,timers})=><>
      {pane==='builder'&&<div className="studio-flow-layout">
        <StudioPanel title="Saved workflows" icon={Layers3}>
          <div className="studio-workflow-list">
            {canWrite&&<button className={'studio-workflow-link '+(!saved?'is-active':'')} aria-pressed={!saved} onClick={()=>changePane('builder')}><Plus size={15}/>New workflow</button>}
            {graphs.map(graph=><button key={graph.id} className={'studio-workflow-link '+(saved?.id===graph.id?'is-active':'')} aria-pressed={saved?.id===graph.id} onClick={()=>{setInspected('');changePane('builder',graph.id)}}>
              <WorkflowIcon size={15}/><span>{graph.name}</span><small>{graph.steps.length}</small>
            </button>)}
            {!graphs.length&&<p className="studio-note">Saved workflows will appear here.</p>}
          </div>
        </StudioPanel>
        <StudioPanel title={saved?.name || 'Workflow canvas'} icon={WorkflowIcon} className="studio-canvas-panel"
          action={canWrite && saved && <button className="secondary" onClick={()=>duplicate(saved)}>Duplicate</button>}>
          {!readOnly&&<div className="studio-canvas-toolbar">
            <label><span className="studio-visually-hidden">Test case to add</span><select value={selectedCase||''} disabled={!approved.length} onChange={event=>setChoice(event.target.value)}>
              {!approved.length&&<option value="">No approved test cases</option>}
              {approved.map(test=><option key={test.id} value={test.id}>{test.name}</option>)}
            </select></label>
            <button className="secondary" disabled={!approved.length||draft.length>=16} onClick={addStep}><Plus size={15}/>Add step</button>
          </div>}
          <div className="studio-flow-canvas">
            <ReactFlow key={saved?.id||'draft'} nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={move}
              onNodeClick={(_,node)=>setInspected(node.id)} onConnect={connection=>connect(connection.source,connection.target)}
              edgesReconnectable={false} deleteKeyCode={null} fitView fitViewOptions={{padding:.2,maxZoom:1}} minZoom={.3}
              nodesDraggable={!readOnly} nodesConnectable={!readOnly} defaultViewport={{x:10,y:10,zoom:.92}}
              aria-label="Workflow canvas">
              <Background gap={19} size={1.2} color="var(--line-strong)"/><Controls showInteractive={false}/>
            </ReactFlow>
            {!steps.length&&<div className="studio-flow-empty"><StudioEmpty icon={WorkflowIcon} title={!canWrite?'Select a saved workflow':approved.length?'Add the first step':'Approve a test to build a workflow'}
              action={canWrite&&!approved.length&&<Link className="secondary" to="/tests">Open Test cases</Link>}>
              {canWrite&&(approved.length?'Choose an approved case, then use the inspector to set dependencies and execution conditions.':'Workflow steps use approved cases from this project.')}
            </StudioEmpty></div>}
          </div>
          {notice&&<p role="status" className="studio-note studio-body">{notice}</p>}
          {!readOnly&&<form className="studio-canvas-footer" onSubmit={event=>{event.preventDefault();save()}}>
            <label>Workflow name<input value={name} onChange={event=>setName(event.target.value)} placeholder="Catalog contract checks" maxLength={120} required/></label>
            <button className="primary" disabled={!canRun||task.busy||!name.trim()||!steps.length}><Save size={15}/>Save workflow</button>
          </form>}
        </StudioPanel>
        <StudioPanel title="Step inspector" icon={ClipboardCheck}>
          {currentStep?<Inspector step={currentStep} steps={steps} lookup={lookup} readOnly={readOnly}
            inspect={setInspected} update={changes=>updateStep(currentStep.key,changes)} remove={()=>removeStep(currentStep.key)}/>
            :<p className="studio-note studio-body">Select a step on the canvas to configure it.</p>}
        </StudioPanel>
      </div>}
      {pane==='runs'&&<StudioPanel title="Workflow runs" icon={Clock3} action={saved&&<button className="secondary" onClick={()=>changePane('runs')}>Show all workflows</button>}>
        <State resource={history}>{rows=>{
          const visible = rows.filter(row=>!saved||row.workflow_id===saved.id)
          return visible.length ? <div className="studio-results">
          {visible.map(row=><details key={row.id} open={row.id===watch||undefined}>
            <summary><span><strong>{graphs.find(graph=>graph.id===row.workflow_id)?.name||'Workflow'}</strong><small>{date(row.created_at)}</small></span><Tag value={row.status}/></summary>
            {row.results.length?<ol>{row.results.map(result=><li key={result.key}><span>{lookup.get(result.test_id)?.name||result.key}{result.error&&<small>{result.error}</small>}</span><Tag value={result.status}/></li>)}</ol>:<p className="studio-note">{active(row.status)?'Waiting for step results…':'No step results were recorded.'}</p>}
          </details>)}
        </div>:<StudioEmpty icon={Clock3} title="No workflow runs yet" action={<button className="secondary" onClick={()=>changePane('builder')}>Open builder</button>}/>
        }}</State>
      </StudioPanel>}
      {pane==='schedules'&&<StudioPanel title="Scheduled checks" icon={CalendarClock}>
        {timers.length?<div className="studio-results">{timers.map(timer=><div className="studio-result-row" key={timer.id}>
          <CalendarClock size={16}/><span><strong>{timer.name}</strong><small>Every {timer.interval_minutes} min · {timer.enabled?'Next '+date(timer.next_at):'Paused'}</small>{timer.last_error&&<small>{timer.last_error}</small>}</span>
          {timer.last_run_id&&<Link className="secondary" to={'/runs/'+timer.last_run_id}>Last run</Link>}
          {canWrite&&<button className="icon-btn" aria-label={'Remove '+timer.name} title="Remove schedule" onClick={()=>setRemoveSchedule(timer)}><Trash2 size={15}/></button>}
        </div>)}</div>:<StudioEmpty icon={CalendarClock} title="No scheduled checks" action={canRun&&approved.length>0&&<button className="secondary" onClick={()=>setCreateSchedule(true)}>Create a schedule</button>}>
          {canWrite&&(approved.length?'Schedule approved cases to run at an interval.':'Approve test cases before creating a schedule.')}
        </StudioEmpty>}
      </StudioPanel>}
    </>}</State>}
    {canRun&&createSchedule&&<ScheduleDialog project={project} cases={approved} close={()=>setCreateSchedule(false)} saved={()=>data.refresh()}/>}
    {canWrite&&removeSchedule&&<Modal title="Remove schedule" onClose={()=>setRemoveSchedule(undefined)}>
      <div className="studio-body"><p>{removeSchedule.name} will stop launching new runs.</p><Feedback {...task}/>
      <div className="actions end"><button className="secondary" onClick={()=>setRemoveSchedule(undefined)}>Cancel</button>
        <button className="primary" disabled={task.busy} onClick={()=>void task.go(async()=>{await api('/schedules/'+removeSchedule.id,'DELETE');setRemoveSchedule(undefined);data.refresh()},'Schedule removed.')}>Remove schedule</button>
      </div>
      </div>
    </Modal>}
  </div>
}

function Inspector({step,steps,lookup,readOnly,inspect,update,remove}: {
  step:Step; steps:Step[]; lookup:Map<string,Case>; readOnly:boolean; inspect:(id:string)=>void; update:(changes:Partial<Step>)=>void; remove:()=>void
}) {
  const earlier = steps.slice(0,steps.findIndex(row=>row.key===step.key))
  const eligible = earlier.filter(row=>step.depends_on.includes(row.key))
  const bindings = step.bindings || []
  function substitute(index:number, value:Partial<Binding>) {
    update({bindings:bindings.map((binding,i)=>i===index?{...binding,...value}:binding)})
  }
  return <div className="studio-body studio-inspector">
    <label>Selected step<select value={step.key} onChange={event=>inspect(event.target.value)}>
      {steps.map((row,index)=><option value={row.key} key={row.key}>{index+1}. {lookup.get(row.test_id)?.name||'Unavailable case'}</option>)}
    </select></label>
    {earlier.length>0&&<fieldset>
      <legend>Dependencies</legend>
      {earlier.map(row=><label className="checkline" key={row.key}><input type="checkbox" checked={step.depends_on.includes(row.key)} disabled={readOnly}
        onChange={event=>{
          const depends_on = event.target.checked?[...step.depends_on,row.key]:step.depends_on.filter(id=>id!==row.key)
          update({depends_on,bindings:bindings.filter(binding=>depends_on.includes(binding.from_step))})
        }}/>{lookup.get(row.test_id)?.name||row.key}</label>)}
    </fieldset>}
    {eligible.length>0&&<>
      <label>Run when<select value={step.when} disabled={readOnly} onChange={event=>update({when:event.target.value as Condition})}>
        <option value="passed">All dependencies pass</option><option value="failed">A dependency fails</option><option value="always">Always</option>
      </select></label>
      <details className="studio-binding"><summary>Response field bindings{bindings.length>0?' ('+bindings.length+')':''}</summary>
        <p className="studio-note">Use a value from an earlier response in this request.</p>
        {bindings.map((binding,index)=><div key={index} className="studio-binding-fields">
          <label>From step<select value={binding.from_step} disabled={readOnly} onChange={event=>substitute(index,{from_step:event.target.value})}>
            {eligible.map(parent=><option value={parent.key} key={parent.key}>{lookup.get(parent.test_id)?.name||parent.key}</option>)}
          </select></label>
          <label>Response field<input value={binding.field} disabled={readOnly} maxLength={100} placeholder="0.id" onChange={event=>substitute(index,{field:event.target.value})}/></label>
          <label>Parameter location<select value={binding.section} disabled={readOnly} onChange={event=>substitute(index,{section:event.target.value as Binding['section']})}>
            <option value="path_params">Path</option><option value="params">Query</option>
          </select></label>
          <label>Parameter name<input value={binding.parameter} disabled={readOnly} maxLength={80} placeholder="item_id" onChange={event=>substitute(index,{parameter:event.target.value})}/></label>
          {!readOnly&&<button type="button" className="secondary" onClick={()=>update({bindings:bindings.filter((_,i)=>i!==index)})}>Delete binding</button>}
        </div>)}
        {!readOnly&&bindings.length<8&&<button className="secondary" onClick={()=>update({bindings:[...bindings,{from_step:eligible[0].key,field:'',section:'path_params',parameter:''}]})}><Plus size={14}/>Add binding</button>}
      </details>
    </>}
    {!readOnly&&<button className="secondary studio-remove-step" onClick={remove}><Trash2 size={15}/>Remove step</button>}
  </div>
}

function ScheduleDialog({project,cases,close,saved}: {project:Project;cases:Case[];close:()=>void;saved:()=>void}) {
  const [name,setName]=useState('')
  const [interval,setInterval]=useState(60)
  const [selected,setSelected]=useState<string[]>([])
  const task=useTask()
  return <Modal title="Schedule approved checks" onClose={close}>
    <form onSubmit={event=>{event.preventDefault();void task.go(async()=>{
      await api('/schedules','POST',{project_id:project.id,name:name.trim(),test_ids:selected,interval_minutes:interval})
      saved()
      close()
    })}}>
      <label>Name<input required maxLength={120} value={name} onChange={event=>setName(event.target.value)} placeholder="Catalog regressions"/></label>
      <label>Interval in minutes<input type="number" min={15} max={43200} value={interval} required onChange={event=>setInterval(Number(event.target.value))}/></label>
      <fieldset className="studio-schedule-choice"><legend>Approved test cases</legend>{cases.map(test=><label className="checkline" key={test.id}>
        <input type="checkbox" checked={selected.includes(test.id)} disabled={selected.length>=60&&!selected.includes(test.id)} onChange={event=>setSelected(previous=>event.target.checked?[...previous,test.id]:previous.filter(id=>id!==test.id))}/>{test.name}
      </label>)}</fieldset>
      <Feedback {...task}/><div className="actions end"><button type="button" className="secondary" onClick={close}>Cancel</button><button disabled={task.busy||!selected.length||!name.trim()} className="primary">Create schedule</button></div>
    </form>
  </Modal>
}
