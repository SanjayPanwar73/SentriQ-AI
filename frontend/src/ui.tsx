import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertCircle, ChevronRight, Inbox, LoaderCircle } from 'lucide-react'
import { Dialog } from './components/primitives'

export const ProjectWriteContext = createContext(true)
export const WorkspaceDemoContext = createContext(false)

export function useWorkspaceDemo() {
  return useContext(WorkspaceDemoContext)
}

export function useProjectWrite() {
  return useContext(ProjectWriteContext)
}

export function useData<T>(loader: () => Promise<T>, keys: readonly unknown[]) {
  const [value,setValue] = useState<{keys:readonly unknown[];data:T}>()
  const [error,setError] = useState('')
  const [version,update] = useState(0)
  const [loading,setLoading] = useState(true)
  const refresh = useCallback(() => update(n => n + 1), [])
  const latest = useRef(loader)
  latest.current = loader
  useEffect(() => {
    let alive = true
    setLoading(true); setError('')
    latest.current().then(data => { if (alive) setValue({keys,data}) }).catch(e => { if (alive) setError(e.message) }).finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [...keys,version])
  const matched=Boolean(value&&value.keys.length===keys.length&&keys.every((key,index)=>Object.is(key,value.keys[index])))
  return { data:matched?value?.data:undefined,error,loading,refresh }
}
export function useTask() {
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [notice,setNotice] = useState('')
  const locked = useRef(false)
  const go = async (action: () => Promise<void>, message = '') => {
    if (locked.current) return
    locked.current = true; setBusy(true); setError(''); setNotice('')
    try { await action(); setNotice(message) } catch (e) { setError(e instanceof Error ? e.message : 'The request failed.') }
    finally { locked.current = false; setBusy(false) }
  }
  return { busy,error,notice,go }
}
export function Logo() { return <span className="logo"><img alt="" src="/mark.svg"/>SentriQ</span> }
export function Feedback({error,notice}:{error?:string;notice?:string}) {
  return error ? <div className="alert" role="alert"><AlertCircle size={16}/>{error}</div> : notice ? <p className="notice" role="status">{notice}</p> : null
}
export function Loading({label='Loading…'}:{label?:string} = {}) { return <div className="loading" role="status"><LoaderCircle size={17} className="spin"/>{label}</div> }
export function Skeleton({ label = 'Loading content' }: { label?: string } = {}) {
  return <div className="ui-skeleton" role="status" aria-label={label}><i/><i/><i/></div>
}
export function Empty({title,children}:{title:string;children?:ReactNode}) { return <div className="empty"><Inbox size={26}/><strong>{title}</strong>{children && <span>{children}</span>}</div> }
export function State<T>({resource,children}:{resource:{loading:boolean;error:string;data?:T;refresh:()=>void};children:(item:T)=>ReactNode}) {
  if (resource.loading && resource.data === undefined) return <Skeleton/>
  if (resource.error) return <div><Feedback error={resource.error}/><button type="button" className="secondary" onClick={resource.refresh}>Retry</button></div>
  if (resource.data === undefined) return null
  return children(resource.data)
}
export function Title({name,summary,children}:{name:string;summary:string;children?:ReactNode}) {
  return <div className="page-title"><div><h1>{name}</h1><p>{summary}</p></div><div className="actions">{children}</div></div>
}
export function Tag({value}:{value:string}) { return <span className={'tag '+value.toLowerCase()}>{value.replaceAll('_',' ')}</span> }
export function Json({value}:{value:unknown}) { return <pre className="code">{JSON.stringify(value,null,2) ?? '—'}</pre> }
export function RowLink({name,onClick}:{name:string;onClick:()=>void}) { return <button className="row-link" onClick={onClick}>{name}<ChevronRight size={15}/></button> }
export function Modal({title,onClose,children,wide}:{title:string;onClose:()=>void;children:ReactNode;wide?:boolean}) {
  return <Dialog title={title} onClose={onClose} wide={wide}>{children}</Dialog>
}
