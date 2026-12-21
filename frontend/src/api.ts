export type User = {
  id: string; name: string; email: string; theme?: string; email_notifications?: boolean; run_alert_emails?: boolean
}
export type Workspace = { id: string; name: string; role: string }
export type Project = { id: string; workspace_id: string; name: string; description: string; base_url: string; environment: string }
export type Endpoint = { id: string; method: string; path: string; summary: string; description: string; expected_status: number|null; response_schema: unknown; parameters: Record<string, unknown>[]; eligibility_reason?: string }
export type Case = { id: string; endpoint_id: string; name: string; description: string; method: string; path: string; category: string; priority: string; status: string; expected_status: number; assertions: unknown[]; request: Record<string, unknown>; source: string }
export type Result = { id: string; test_id: string; name: string; method: string; path: string; status: string; duration_ms: number; expected_status: number; actual_status?: number; assertions: unknown[]; response: unknown; request: unknown }
export type Run = { id: string; project_id: string; status: string; passed: number; failed: number; total: number; duration_ms?: number; created_at: string; finished_at?: string; results?: Result[]; error?: string; target?: string }
export type Bug = { id: string; title: string; severity: string; method: string; path: string; status: string; expected: unknown; actual: unknown; evidence: unknown; occurrences: number; created_at: string }
export type Exchange = { id: string; method: string; path: string; status_code: number; duration_ms: number; headers: Record<string,string>; body: unknown; created_at: string }
export type Overview = { endpoints: number; tests: number; runs: number; bugs: number; passed: number; failed: number; pass_rate: number; coverage: number; mean_latency_ms?: number | null; trend: { date: string; passed: number; failed: number }[] }
export type Suite = { id: string; name: string; test_ids: string[] }
export type Identity = { access_token: string; user: User }

let token = ''
let renewal: Promise<Identity> | null = null
export function useIdentity(data: Identity) { token = data.access_token; return data.user }
export function clearIdentity() { token = '' }
const noRefresh = new Set(['/auth/login','/auth/register','/auth/refresh','/auth/logout','/auth/forgot-password','/auth/reset-password'])
const publicDemoRoutes = new Set(['/capabilities', '/demo/preview'])

async function http<T>(path: string, method: string, body?: unknown): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' })
  const anonymous = publicDemoRoutes.has(path)
  if (token && !anonymous) headers.set('Authorization', 'Bearer ' + token)
  if (body !== undefined) headers.set('Content-Type', 'application/json')
  const response = await fetch('/api/v1' + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    credentials: anonymous ? 'omit' : 'same-origin',
    signal: anonymous ? AbortSignal.timeout(15000) : undefined,
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    const detail = payload.detail ?? payload.message ?? payload.error
    const message = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((d: {msg?: string}) => d.msg).join('. ') : response.statusText || 'Request failed'
    throw Object.assign(new Error(message), { status: response.status })
  }
  return response.status === 204 ? undefined as T : response.json()
}
export async function restore() {
  if (!renewal) renewal = http<Identity>('/auth/refresh', 'POST').then(data => { useIdentity(data); return data }).finally(() => { renewal = null })
  return renewal
}
export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  try { return await http<T>(path, method, body) }
  catch (error) {
    if (!publicDemoRoutes.has(path) && !noRefresh.has(path) && error instanceof Error && 'status' in error && error.status === 401) {
      try { await restore() }
      catch { clearIdentity(); window.dispatchEvent(new Event('sentriq:logout')); throw error }
      return http<T>(path, method, body)
    }
    throw error
  }
}
export async function streamRun(id:string, signal:AbortSignal, onRun:(run:Run)=>void) {
  const url='/api/v1/test-runs/'+encodeURIComponent(id)+'/events'
  const open=()=>fetch(url,{signal,credentials:'same-origin',headers:{Accept:'text/event-stream',Authorization:'Bearer '+token}})
  let response=await open()
  if(response.status===401) {
    await response.body?.cancel()
    await restore()
    response=await open()
  }
  if(!response.ok||!response.body) throw new Error('Live execution updates are unavailable.')
  const reader=response.body.getReader()
  const decoder=new TextDecoder()
  let buffer=''
  try {
    for (;;) {
      const {done,value}=await reader.read()
      if(done) break
      buffer+=decoder.decode(value,{stream:true})
      let end=buffer.indexOf('\n\n')
      while(end!==-1) {
        const line=buffer.slice(0,end).split('\n').find(item=>item.startsWith('data: '))
        buffer=buffer.slice(end+2)
        if(line) onRun(JSON.parse(line.slice(6)) as Run)
        end=buffer.indexOf('\n\n')
      }
    }
  } finally {
    reader.releaseLock()
  }
}
export const scoped = (route: string, project: Project) => route + '?project_id=' + encodeURIComponent(project.id)
export const json = (value: unknown) => JSON.stringify(value, null, 2) ?? '—'
export const date = (value: string) => new Date(/(Z|[+-]\d\d:\d\d)$/.test(value) ? value : value + 'Z').toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
export const pretty = (value: string) => value.replaceAll('_', ' ')

export function requestExamples(endpoint?: Endpoint) {
  const inputs:Record<'path_params'|'params'|'headers',Record<string,string|number|boolean>>={path_params:{},params:{},headers:{}}
  for (const parameter of endpoint?.parameters||[]) {
    const {in:location,name,required,schema,example}=parameter
    if (typeof name!=='string'||(!required&&location!=='path')) continue
    const details=schema&&typeof schema==='object'?schema as Record<string,unknown>:{}
    const array=Array.isArray(details.examples)?details.examples:Array.isArray(details.enum)?details.enum:[]
    const value=example??details.example??details.default??array[0]
    const section=location==='path'?'path_params':location==='query'?'params':location==='header'?'headers':null
    if (section&&['string','number','boolean'].includes(typeof value)) {
      inputs[section][name]=value as string|number|boolean
    }
  }
  return inputs
}
