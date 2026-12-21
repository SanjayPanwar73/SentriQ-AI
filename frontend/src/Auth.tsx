import { useEffect, useRef, useState } from 'react'
import {
  Activity, BookOpen, Braces, Check, ClipboardCheck, Code2, FileCode2, GitBranch, Moon, Play, ScanLine, Sun,
} from 'lucide-react'
import { api, useIdentity, type Identity, type Project, type User, type Workspace } from './api'
import { Feedback, Logo, useTask } from './ui'
import { DemoPreview, workspaceDemoEnabled } from './DemoPreview'
import './auth.css'

type Mode = 'login' | 'register' | 'forgot' | 'reset'
type AuthProps = { onLogin: (user: User) => void; theme?: string; toggleTheme?: () => void }

const accessTitles = {
  login: 'Sign in to SentriQ', register: 'Create your account', forgot: 'Reset your password', reset: 'Set a new password',
}
const accessDescription = {
  login: 'Use your workspace account to continue.', register: 'Start a workspace for your API projects.',
  forgot: 'Enter your account email to request a reset code.', reset: 'Enter your single-use reset code.',
}
const accessAction = {login: 'Sign in', register: 'Create account', forgot: 'Send reset code', reset: 'Save password'}

function openingMode(): Mode | null {
  const query = new URLSearchParams(window.location.search)
  if (query.has('reset_token')) return 'reset'
  if (window.location.pathname !== '/' || query.get('access') === 'login') return 'login'
  return null
}

export default function Auth({onLogin, theme = 'dark', toggleTheme}: AuthProps) {
  const [mode, setMode] = useState<Mode | null>(openingMode)
  const [token, setToken] = useState(() => new URLSearchParams(window.location.search).get('reset_token') ?? '')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [resetNotice, setResetNotice] = useState('')
  const [demoInfo, setDemoInfo] = useState('')
  const [previewOpen, setPreviewOpen] = useState(false)
  const [submittedMode, setSubmittedMode] = useState<Mode | 'demo'>()
  const accessPanel = useRef<HTMLElement>(null)
  const task = useTask()

  useEffect(() => {
    document.title = mode ? accessTitles[mode] + ' · SentriQ' : 'SentriQ · API contract testing'
    if (mode) accessPanel.current?.querySelector('input')?.focus({preventScroll: true})
  }, [mode])

  function changeMode(next: Mode | null) {
    setSubmittedMode(undefined)
    setPassword('')
    setMode(next)
  }

  async function submit() {
    if (mode === 'forgot') {
      const recovery = await api<{message: string}>('/auth/forgot-password', 'POST', {email})
      setResetNotice(recovery.message)
      changeMode('reset')
      return
    }
    if (mode === 'reset') {
      await api('/auth/reset-password', 'POST', {token:token.trim(), password})
      setToken('')
      setResetNotice('')
      changeMode('login')
      return
    }
    if (!mode) return
    const account = await api<Identity>('/auth/' + mode, 'POST', mode === 'register' ? {email, password, name} : {email, password})
    onLogin(useIdentity(account))
  }

  async function demo() {
    setDemoInfo('Creating demo workspace…')
    try {
      const nonce = crypto.randomUUID()
      const account = await api<Identity>('/auth/register', 'POST', {
        name: 'Demo operator', email: 'demo-' + nonce + '@example.com', password: crypto.randomUUID() + 'aA1!',
      })
      const user = useIdentity(account)
      try {
        const workspace = await api<Workspace>('/workspaces', 'POST', {name: 'Demo workspace'})
        const project = await api<Project>('/projects', 'POST', {
          workspace_id: workspace.id, name: 'Catalog API', description: 'Synthetic product catalog for contract regression testing.',
          base_url: 'demo://faulty', environment: 'local',
        })
        setDemoInfo('Importing the catalog contract…')
        await api('/projects/' + project.id + '/specifications/import', 'POST', {demo: true})
        await api('/tests/generate', 'POST', {project_id: project.id})
      } catch (error) {
        sessionStorage.setItem('sentriq:setup-message', error instanceof Error ? error.message : 'Demo setup was interrupted.')
      }
      onLogin(user)
    } finally { setDemoInfo('') }
  }

  function launchDemo() {
    setSubmittedMode('demo')
    void task.go(async () => {
      if (!await workspaceDemoEnabled()) {
        setPreviewOpen(true)
        return
      }
      try {
        await demo()
      } catch (error) {
        if (error instanceof Error && 'status' in error && typeof error.status === 'number' && error.status >= 500) {
          throw new Error('The demo could not create an account. Check the SentriQ API and its database connection, then try again.')
        }
        throw error
      }
    })
  }

  return <div className={'sq-auth' + (mode ? ' sq-auth--account' : '')}>
    <header className="sq-auth-header">
      <div className="sq-marketing-container">
        <button className="sq-auth-brand" type="button" onClick={() => changeMode(null)} disabled={task.busy} aria-label="SentriQ home"><Logo/></button>
        <nav aria-label="Public navigation">
          {!mode && <a className="sq-marketing-how" href="#how-it-works">How it works</a>}
          <a href="/docs" target="_blank" rel="noreferrer"><BookOpen size={15}/>API docs</a>
          {toggleTheme && <button className="icon-btn" type="button" onClick={toggleTheme} aria-label="Toggle theme" title="Toggle theme">
            {theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}
          </button>}
          {!mode && <button className="secondary" type="button" onClick={() => changeMode('login')} disabled={task.busy}>Sign in</button>}
        </nav>
      </div>
    </header>

    {!mode ? <main>
      <section className="sq-hero sq-marketing-container">
        <div className="sq-hero-text">
          <span className="sq-hero-label"><ScanLine size={15}/> API contract testing</span>
          <h1>Know what broke.<br/><span>Know why.</span></h1>
          <p>Turn API specifications into reviewable tests. Run them against real endpoints and trace each failure back to its assertion.</p>
          <div className="actions sq-hero-actions">
            <button className="primary" type="button" disabled={task.busy} onClick={launchDemo}>
              <Play size={16}/>{demoInfo || (task.busy ? 'Opening demo…' : 'Try the demo')}
            </button>
            <button className="secondary" type="button" disabled={task.busy} onClick={() => changeMode('register')}>Create an account</button>
          </div>
          <Feedback error={submittedMode === 'demo' ? task.error : undefined}/>
          <small>Explore a sample API contract and the checks it generates.</small>
        </div>
        <ProductPreview/>
      </section>
      <section className="sq-marketing-workflow" id="how-it-works">
        <div className="sq-marketing-container">
          <div className="sq-workflow-intro">
            <h2>From specification to regression check</h2>
            <p>Build a reusable test suite from the contract your API already publishes.</p>
          </div>
          <div className="sq-workflow-grid">
            <article><span><Braces size={20}/></span><div><h3>Import an API contract</h3><p>Explore documented operations, parameters, and response schemas.</p></div></article>
            <article><span><ClipboardCheck size={20}/></span><div><h3>Review the checks</h3><p>Inspect expected statuses and schemas before approving tests for execution.</p></div></article>
            <article><span><Activity size={20}/></span><div><h3>Investigate a failure</h3><p>Read the actual response and rerun the affected checks after a fix.</p></div></article>
          </div>
        </div>
      </section>
      <section className="sq-marketing-cta sq-marketing-container">
        <div><h2>Try a real contract run.</h2><p>Start with the bundled catalog API and inspect the evidence it produces.</p></div>
        <button className="primary" type="button" disabled={task.busy} onClick={launchDemo}><Play size={16}/>Launch demo</button>
      </section>
    </main> : <main className="sq-account-main">
      <div className="sq-access-layout sq-marketing-container">
        <div className="sq-access-context">
          <span className="sq-hero-label"><ScanLine size={15}/> API contract testing</span>
          <h1>Every run leaves evidence.</h1>
          <p>Manage contracts, compare execution results, and keep API fixes tied to the checks that found them.</p>
          <ProductPreview compact/>
        </div>
        <section ref={accessPanel} className="sq-access-card" aria-labelledby="access-title">
          <span className="sq-access-icon"><Braces size={22}/></span>
          <h2 id="access-title">{accessTitles[mode]}</h2>
          <p>{accessDescription[mode]}</p>
          <form onSubmit={event => {
            event.preventDefault()
            setSubmittedMode(mode)
            const notice = mode === 'reset' ? 'Password updated. Sign in to continue.' : ''
            void task.go(submit, notice)
          }}>
            {mode === 'register' && <label>Full name<input required autoComplete="name" value={name}
              onChange={event => setName(event.target.value)} placeholder="Your name"/></label>}
            {mode !== 'reset' && <label>Email address<input required type="email" autoComplete="email" value={email}
              onChange={event => setEmail(event.target.value)} placeholder="you@company.com"/></label>}
            {mode === 'reset' && <label>Reset code<input required value={token} autoComplete="one-time-code"
              onChange={event => setToken(event.target.value)}/></label>}
            {mode !== 'forgot' && <label>Password<input required minLength={mode === 'login' ? 1 : 12} type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={password}
              onChange={event => setPassword(event.target.value)} placeholder={mode === 'login' ? 'Enter your password' : 'At least 12 characters'}/></label>}
            {mode === 'login' && <button type="button" className="link sq-forgot" disabled={task.busy} onClick={() => changeMode('forgot')}>Forgot password?</button>}
            <Feedback error={submittedMode === mode ? task.error : undefined} notice={mode === 'reset' ? resetNotice : task.notice}/>
            <button className="primary sq-access-submit" disabled={task.busy}>{task.busy ? 'Please wait…' : accessAction[mode]}</button>
          </form>
          {mode === 'login' ? <p className="sq-access-switch">New to SentriQ? <button type="button" className="link" disabled={task.busy} onClick={() => changeMode('register')}>Create an account</button></p>
            : <button type="button" className="link sq-access-switch" disabled={task.busy} onClick={() => changeMode('login')}>Back to sign in</button>}
        </section>
      </div>
    </main>}
    <footer className="sq-auth-footer"><div className="sq-marketing-container">
      <Logo/><span>API contracts, execution, and evidence.</span><a href="/docs" target="_blank" rel="noreferrer">API reference</a>
    </div></footer>
    {previewOpen && <DemoPreview close={() => setPreviewOpen(false)} register={() => {
      setPreviewOpen(false)
      changeMode('register')
    }}/>}
  </div>
}

const previewTabs = [
  { id: 'contract', name: 'Contract', icon: FileCode2 },
  { id: 'checks', name: 'Assertions', icon: ClipboardCheck },
  { id: 'workflow', name: 'Workflow', icon: GitBranch },
] as const
type Preview = typeof previewTabs[number]['id']

function ProductPreview({compact = false}: {compact?: boolean}) {
  const [tab, setTab] = useState<Preview>('contract')
  return <div className={'sq-preview' + (compact ? ' sq-preview--compact' : '')}>
    <div className="sq-preview-title"><span><Code2 size={17}/> Catalog API</span><span className="sq-preview-caption">Example contract</span></div>
    <div className="sq-preview-endpoint"><b>GET</b><code>/products/{'{sku}'}</code></div>
    <div className="sq-preview-tabs" aria-label="Example contract views">
      {previewTabs.map(({id, name, icon: Icon}) => <button
        type="button" aria-pressed={id === tab} key={id} className={id === tab ? 'active' : undefined} onClick={() => setTab(id)}
      ><Icon size={15}/>{name}</button>)}
    </div>
    {tab === 'contract' && <pre className="sq-preview-code"><code>{'{'}{'\n'}
      {'  '}<span>"status"</span>: <em>200</em>,{'\n'}
      {'  '}<span>"contentType"</span>: <i>"application/json"</i>,{'\n'}
      {'  '}<span>"required"</span>: [<i>"sku"</i>, <i>"name"</i>]{'\n'}
      {'}'}
    </code></pre>}
    {tab === 'checks' && <dl className="sq-preview-checks">
      <div><dt><Check size={15}/>Status code</dt><dd>Equals 200</dd></div>
      <div><dt><Check size={15}/>Response type</dt><dd>JSON object</dd></div>
      <div><dt><Check size={15}/>Required fields</dt><dd>sku, name</dd></div>
    </dl>}
    {tab === 'workflow' && <ol className="sq-preview-flow" aria-label="Example workflow">
      <li><Braces size={16}/>Import contract</li><li><ClipboardCheck size={16}/>Approve checks</li><li><Play size={16}/>Run against API</li>
    </ol>}
    <div className="sq-preview-foot"><span>Fieldwork Store demonstration</span><span>OpenAPI 3</span></div>
  </div>
}
