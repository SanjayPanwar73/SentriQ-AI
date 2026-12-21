import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, matchPath, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import {
  Bell, BookOpen, Boxes, Braces, Bug, ChartNoAxesCombined, Check, ChevronDown, ChevronRight, ClipboardCheck,
  ExternalLink, FolderClosed, GitBranch, Layers3, LayoutDashboard, LogOut, Menu, Moon, PanelLeftClose,
  PanelLeftOpen, Play, Plus, Search, Settings2, Sparkles, SquareTerminal, Sun, Trash2, Workflow,
} from 'lucide-react'
import { api, clearIdentity, restore, type Project, type User, type Workspace } from './api'
import { Empty, Feedback, Loading, Logo, Modal, ProjectWriteContext, State, Tag, Title, useData, useTask, useWorkspaceDemo, WorkspaceDemoContext } from './ui'
import { workspaceDemoEnabled } from './DemoPreview'
import Auth from './Auth'
import { CommandPalette, Notifications, navigation } from './ShellOverlays'
import './shell.css'

const Dashboard = lazy(() => import('./Dashboard'))
const Quality = lazy(() => import('./Quality'))
const Automation = lazy(() => import('./Automation'))
const Intelligence = lazy(() => import('./Intelligence'))
const Generation = lazy(() => import('./Generation'))
const Settings = lazy(() => import('./Settings'))

const environments = ['local', 'development', 'staging', 'production'] as const
const capital = (value: string) => value.charAt(0).toUpperCase() + value.slice(1)
const navGroups = [
  { label: 'Workspace', items: [
    { name: 'Overview', path: '/overview', icon: LayoutDashboard },
    { name: 'Projects', path: '/projects', icon: FolderClosed },
    { name: 'Analytics', path: '/analytics', icon: ChartNoAxesCombined },
  ] },
  { label: 'API testing', items: [
    { name: 'API Explorer', path: '/explorer', icon: Braces },
    { name: 'Playground', path: '/playground', icon: SquareTerminal },
    { name: 'AI generation', path: '/generate', icon: Sparkles },
    { name: 'Test cases', path: '/tests', icon: ClipboardCheck },
    { name: 'Test suites', path: '/suites', icon: Layers3 },
    { name: 'Test runs', path: '/runs', icon: Play },
    { name: 'Workflows', path: '/workflows', icon: Workflow },
  ] },
  { label: 'Intelligence', items: [
    { name: 'Bug reports', path: '/bugs', icon: Bug },
    { name: 'Repository', path: '/repository', icon: GitBranch },
    { name: 'AI assistant', path: '/assistant', icon: Sparkles },
    { name: 'Integrations', path: '/integrations', icon: Boxes },
  ] },
]
const navItems = navigation(navGroups)

export default function App() {
  const [user, setUser] = useState<User | null>()
  const [theme, setTheme] = useState(() => localStorage.getItem('sentriq:theme') === 'light' ? 'light' : 'dark')
  useEffect(() => {
    restore().then(data => setUser(data.user)).catch(() => setUser(null))
    const logout = () => setUser(null)
    window.addEventListener('sentriq:logout', logout)
    return () => window.removeEventListener('sentriq:logout', logout)
  }, [])
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('sentriq:theme', theme)
  }, [theme])
  function toggleTheme() { setTheme(current => current === 'light' ? 'dark' : 'light') }
  if (user === undefined) return <div className="boot"><Logo/><Loading/></div>
  if (user === null) return <Auth onLogin={setUser} theme={theme} toggleTheme={toggleTheme}/>
  return <Console key={user.id} user={user} setUser={setUser} theme={theme} toggleTheme={toggleTheme}/>
}

type ConsoleProps = { user: User; setUser: (user: User | null) => void; theme: string; toggleTheme: () => void }
type Overlay = '' | 'workspace' | 'project' | 'edit' | 'delete' | 'palette' | 'notifications' | 'environment'

function Console({user, setUser, theme, toggleTheme}: ConsoleProps) {
  const workspaceDemo = useData(workspaceDemoEnabled, [])
  const workspaces = useData(() => api<Workspace[]>('/workspaces'), [])
  const [workspaceId, setWorkspaceId] = useState(() => localStorage.getItem('sentriq:w:' + user.id) || '')
  const workspace = workspaces.data?.find(row => row.id === workspaceId) ?? workspaces.data?.[0]
  const projects = useData(() => workspace
    ? api<Project[]>('/projects?workspace_id=' + encodeURIComponent(workspace.id))
    : Promise.resolve([]), [workspace?.id])
  const [projectId, setProjectId] = useState(() => localStorage.getItem('sentriq:p:' + user.id) || '')
  const project = projects.data?.find(row => row.id === projectId) ?? projects.data?.[0]
  const [editingProject, setEditingProject] = useState<Project>()
  const [overlay, setOverlay] = useState<Overlay>('')
  const [navOpen, setNavOpen] = useState(false)
  const sidebar = useRef<HTMLElement>(null)
  const navigationToggle = useRef<HTMLButtonElement>(null)
  const navigationClose = useRef<HTMLButtonElement>(null)
  const searchToggle = useRef<HTMLButtonElement>(null)
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sentriq:sidebar') === 'collapsed')
  const location = useLocation()
  const navigate = useNavigate()
  const path = '/' + (location.pathname.split('/')[1] || 'overview')
  const active = navItems.find(item => item.path === path)?.name ?? 'Overview'
  const canManage = workspace && workspace.role !== 'viewer'
  const task = useTask()
  const [setupMessage, setSetupMessage] = useState(() => {
    const message = sessionStorage.getItem('sentriq:setup-message') || ''
    sessionStorage.removeItem('sentriq:setup-message')
    return message
  })

  useEffect(() => {
    document.title = active + ' · SentriQ'
  }, [active])
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k') return
      if (overlay && overlay !== 'palette') return
      if (!overlay && document.querySelector('dialog[open], [role="dialog"]')) return
      event.preventDefault()
      setNavOpen(false)
      setOverlay(current => current === 'palette' ? '' : 'palette')
      if (overlay === 'palette') requestAnimationFrame(() => searchToggle.current?.focus())
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [overlay])
  useEffect(() => {
    if (!navOpen) return
    navigationClose.current?.focus()
    const media = window.matchMedia('(max-width: 57rem)')
    const resize = () => { if (!media.matches) setNavOpen(false) }
    function mobileKeys(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        setNavOpen(false)
        requestAnimationFrame(() => navigationToggle.current?.focus())
      }
      if (event.key === 'Tab') {
        const controls = sidebar.current?.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), select:not(:disabled)')
        const enabled = Array.from(controls ?? []).filter(control => control.getClientRects().length > 0)
        const first = enabled[0]
        const last = enabled.at(-1)
        if (first && last && (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
          event.preventDefault()
          const next = event.shiftKey ? last : first
          next.focus()
        }
      }
    }
    media.addEventListener('change', resize)
    window.addEventListener('keydown', mobileKeys)
    return () => {
      media.removeEventListener('change', resize)
      window.removeEventListener('keydown', mobileKeys)
    }
  }, [navOpen])

  function toggleSidebar() {
    const next = !collapsed
    setCollapsed(next)
    localStorage.setItem('sentriq:sidebar', next ? 'collapsed' : 'expanded')
  }
  function setProject(id: string) {
    setProjectId(id)
    if (id) localStorage.setItem('sentriq:p:' + user.id, id)
    else localStorage.removeItem('sentriq:p:' + user.id)
  }
  function selectWorkspace(id: string) {
    setWorkspaceId(id)
    localStorage.setItem('sentriq:w:' + user.id, id)
    setProject('')
    setNavOpen(false)
    navigate('/overview')
  }
  function selectProject(id: string) {
    setProject(id)
    setNavOpen(false)
    navigate('/overview')
  }
  function editProject(row?: Project) {
    setEditingProject(row ?? project)
    setOverlay('edit')
  }
  function removeProject(row: Project) {
    setEditingProject(row)
    setOverlay('delete')
  }
  function close() {
    setOverlay('')
    if (overlay === 'palette') requestAnimationFrame(() => searchToggle.current?.focus())
  }
  function closeNavigation() {
    setNavOpen(false)
    requestAnimationFrame(() => navigationToggle.current?.focus())
  }
  function visit(url: string) {
    setOverlay('')
    setNavOpen(false)
    navigate(url)
    requestAnimationFrame(() => document.getElementById('console-content')?.focus())
  }
  function logout() {
    void task.go(async () => {
      await api('/auth/logout', 'POST')
      clearIdentity()
      navigate('/?access=login', { replace: true })
      setUser(null)
    })
  }
  const initials = user.name.trim().split(/\s+/).slice(0, 2).map(word => word[0]?.toUpperCase()).join('') || 'S'

  return <WorkspaceDemoContext.Provider value={workspaceDemo.data === true}>
    <div className={'sq-shell' + (collapsed ? ' sq-shell--collapsed' : '')}>
    <a className="sq-skip" href="#console-content">Skip to content</a>
    {navOpen && <button className="sq-scrim" type="button" tabIndex={-1} aria-label="Close navigation" onClick={closeNavigation}/>}
    <aside ref={sidebar} id="sq-sidebar" className={'sq-sidebar' + (navOpen ? ' sq-sidebar--open' : '')}>
      <div className="sq-side-brand">
        <Link to="/overview" aria-label="SentriQ home" onClick={() => setNavOpen(false)}><Logo/></Link>
        <button ref={navigationClose} className="icon-btn sq-mobile" type="button" aria-label="Hide menu" onClick={closeNavigation}>
          <PanelLeftClose size={17}/>
        </button>
      </div>
      <label className="sq-workspace" title="Workspace">
        <span className="sq-workspace-mark"><Layers3 size={15}/></span>
        <span className="sq-workspace-name">{workspace?.name ?? 'Select workspace'}</span>
        <ChevronDown className="sq-workspace-chevron" size={13}/>
        <select aria-label="Workspace" value={workspace?.id ?? ''} onChange={event => {
          if (event.target.value === 'new') { setNavOpen(false); setOverlay('workspace') }
          else selectWorkspace(event.target.value)
        }}>
          {!workspace && <option value="">Select workspace</option>}
          {workspaces.data?.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          <option value="new">+ New workspace</option>
        </select>
      </label>
      <nav aria-label="Console navigation" className="sq-nav">
        {navGroups.map(group => <div className="sq-nav-group" key={group.label}>
          <h2>{group.label}</h2>
          {group.items.map(({ name, path, icon: Icon }) => <NavLink
            to={path} key={path} title={collapsed ? name : undefined} aria-label={name} onClick={() => setNavOpen(false)}
          ><Icon size={16}/><span>{name}</span></NavLink>)}
        </div>)}
      </nav>
      <footer className="sq-side-footer" role="contentinfo">
        <NavLink to="/settings" aria-label="Settings" title={collapsed ? 'Settings' : undefined} onClick={() => setNavOpen(false)}>
          <Settings2 size={16}/><span>Settings</span>
        </NavLink>
        <a href="/docs" target="_blank" rel="noreferrer" aria-label="API documentation" title={collapsed ? 'API documentation' : undefined}>
          <BookOpen size={16}/><span>API documentation</span><ExternalLink className="sq-link-end" size={12}/>
        </a>
        <div className="sq-account">
          <span className="sq-avatar" aria-hidden="true">{initials}</span>
          <Link to="/settings" title={user.email} onClick={() => setNavOpen(false)}>
            <strong>{user.name}</strong><small>{user.email}</small>
          </Link>
          <button className="icon-btn" type="button" onClick={logout} title="Sign out" aria-label="Sign out">
            <LogOut size={15}/>
          </button>
        </div>
      </footer>
    </aside>
    <div className="sq-main" inert={navOpen}>
      <header className="sq-topbar">
        <div className="sq-crumbs" aria-label="Breadcrumb">
          <button ref={navigationToggle} className="icon-btn sq-mobile" type="button" onClick={() => setNavOpen(true)}
            aria-label="Open menu" aria-controls="sq-sidebar" aria-expanded={navOpen}><Menu size={18}/></button>
          <button className="icon-btn sq-desktop" type="button" onClick={toggleSidebar} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-controls="sq-sidebar" aria-expanded={!collapsed}>
            {collapsed ? <PanelLeftOpen size={17}/> : <PanelLeftClose size={17}/>}
          </button>
          <span className="sq-crumb-root">{workspace?.name ?? 'Workspace'}</span>
          <ChevronRight size={13} className="sq-crumb-divider" aria-hidden="true"/>
          <strong>{active}</strong>
        </div>
        <div className="sq-top-controls">
          {project && <label className="sq-project-select" title="Switch project">
            <FolderClosed size={15}/>
            <span>{project.name}</span>
            <ChevronDown size={13}/>
            <select aria-label="Active project" value={project.id} onChange={event => {
              if (event.target.value === 'new') setOverlay('project')
              else selectProject(event.target.value)
            }}>
              {projects.data?.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
              {canManage && <option value="new">+ New project</option>}
            </select>
          </label>}
          {project && <button className="sq-env-trigger" type="button" title="Project environment"
            aria-label={'Project environment: ' + capital(project.environment)} onClick={() => setOverlay('environment')}>
            <span className={'sq-env-dot ' + project.environment}/><span>{capital(project.environment)}</span><ChevronDown size={13}/>
          </button>}
          <button ref={searchToggle} className="sq-command-trigger" type="button" onClick={() => setOverlay('palette')} aria-label="Search workspace">
            <Search size={15}/><span>Search</span><kbd>{navigator.userAgent.includes('Macintosh') ? '⌘ K' : 'Ctrl K'}</kbd>
          </button>
          <button className="icon-btn" type="button" title="Notifications" aria-label="Notifications" onClick={() => setOverlay('notifications')}>
            <Bell size={17}/>
          </button>
          <button className="icon-btn" type="button" onClick={toggleTheme} title="Toggle theme" aria-label="Toggle theme">
            {theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}
          </button>
        </div>
      </header>

      <main className="page sq-page" id="console-content" key={workspace?.id} tabIndex={-1}>
        {setupMessage && <div className="alert">Demo setup needs attention. {setupMessage}<button className="link" onClick={() => setSetupMessage('')}>Dismiss</button></div>}
        <Feedback {...task}/>
        {matchPath('/settings', location.pathname) ? <Suspense fallback={<Loading/>}>
          <Settings user={user} workspace={workspace} project={project} setUser={setUser} editProject={() => editProject()}
            onUpdated={projects.refresh} onWorkspaceUpdated={workspaces.refresh} onLogout={logout}/>
        </Suspense> : <State resource={workspaces}>{() => !workspace
          ? <GettingStarted what="workspace" action={() => setOverlay('workspace')} onJoined={id => { workspaces.refresh(); selectWorkspace(id) }}/>
          : <State resource={projects}>{list => <ProjectWriteContext.Provider value={Boolean(canManage)}><Suspense fallback={<Loading/>}><Routes>
            <Route path="/projects" element={<Projects
              workspace={workspace} rows={list} current={project} create={() => setOverlay('project')}
              open={selectProject} edit={editProject} remove={removeProject}
            />}/>
            {!project ? <Route path="*" element={<GettingStarted what="project" canCreate={Boolean(canManage)} action={() => setOverlay('project')}/>}/> : <>
              <Route path="/overview" element={<Dashboard key={project.id} project={project}/>}/>
              <Route path="/analytics" element={<Dashboard key={project.id} project={project} analytics/>}/>
              <Route path="/workflows" element={<Automation key={project.id} project={project}/>}/>
              <Route path="/generate" element={<Generation key={project.id} project={project}/>}/>
              {['explorer', 'playground', 'tests', 'suites', 'runs', 'bugs'].map(page => <Route key={page} path={'/' + page + '/*'}
                element={<Quality key={page + project.id} page={page} project={project}/>}/>)}
              {['assistant', 'repository', 'integrations'].map(page => <Route key={page} path={'/' + page}
                element={<Intelligence key={page + project.id} page={page} project={project}/>}/>)}
              <Route path="*" element={<Navigate to="/overview" replace/>}/>
            </>}
          </Routes></Suspense></ProjectWriteContext.Provider>}</State>}
        </State>}
      </main>
    </div>
    {(overlay === 'workspace' || overlay === 'project' || overlay === 'edit') && <Creation
      variant={overlay} workspace={workspace} project={overlay === 'edit' ? editingProject : project} close={close} saved={id => {
        if (overlay === 'workspace') {
          workspaces.refresh()
          selectWorkspace(id)
        } else {
          projects.refresh()
          if (overlay === 'project') selectProject(id)
        }
        close()
      }}
    />}
    {overlay === 'environment' && project && <EnvironmentPicker key={project.id} project={project} canManage={Boolean(canManage)}
      close={close} updated={projects.refresh} settings={() => visit('/settings?section=environment')}/>}
    {overlay === 'delete' && editingProject && <DeleteProject project={editingProject} close={close} removed={id => {
      if (project?.id === id) setProject('')
      projects.refresh()
      close()
    }}/>}
    {overlay === 'palette' && <CommandPalette entries={navItems} projects={projects.data ?? []} project={project} close={close}
      navigate={visit} switchProject={id => { close(); selectProject(id) }}/>}
    {overlay === 'notifications' && <Notifications key={project?.id} userId={user.id} project={project} close={close} navigate={visit}/>}
    </div>
  </WorkspaceDemoContext.Provider>
}

type ProjectsProps = {
  workspace: Workspace; rows: Project[]; current?: Project
  create: () => void; open: (id: string) => void; edit: (project: Project) => void; remove: (project: Project) => void
}
function Projects({workspace, rows, current, create, open, edit, remove}: ProjectsProps) {
  const [query, setQuery] = useState('')
  const [environment, setEnvironment] = useState('')
  const canEdit = workspace.role !== 'viewer'
  const canDelete = workspace.role === 'owner' || workspace.role === 'admin'
  const visible = rows.filter(project => (!environment || project.environment === environment)
    && [project.name, project.description, project.base_url].some(value => value.toLowerCase().includes(query.toLowerCase().trim())))
  return <>
    <Title name="Projects" summary={'API contracts and execution environments in ' + workspace.name + '.'}>
      {canEdit && <button className="primary" onClick={create}><Plus size={16}/>New project</button>}
    </Title>
    <section className="panel sq-projects">
      <div className="sq-project-toolbar">
        <label className="search"><Search size={15}/><input aria-label="Search projects" placeholder="Filter projects"
          value={query} onChange={event => setQuery(event.target.value)}/></label>
        <select aria-label="Filter projects by environment" value={environment} onChange={event => setEnvironment(event.target.value)}>
          <option value="">All environments</option>{environments.map(value => <option key={value} value={value}>{capital(value)}</option>)}
        </select>
      </div>
      {visible.length ? <div className="table-wrap"><table>
        <thead><tr><th scope="col">Project</th><th scope="col">API target</th><th scope="col">Environment</th><th scope="col">Actions</th></tr></thead>
        <tbody>{visible.map(row => <tr key={row.id}>
          <td><div className="sq-project-cell"><span className="sq-project-icon"><FolderClosed size={16}/></span><div>
            <button className="sq-project-name" onClick={() => open(row.id)}>{row.name}</button>
            {row.description && <small>{row.description}</small>}
          </div></div></td>
          <td><code>{row.base_url}</code></td><td><Tag value={row.environment}/></td>
          <td><div className="sq-project-actions">
            {row.id === current?.id && <span className="sq-current"><Check size={14}/>Active</span>}
            {canEdit && <button type="button" className="icon-btn" onClick={() => edit(row)} title={'Edit ' + row.name} aria-label={'Edit ' + row.name}><Settings2 size={15}/></button>}
            {canDelete && <button type="button" className="icon-btn" onClick={() => remove(row)} title={'Delete ' + row.name} aria-label={'Delete ' + row.name}><Trash2 size={15}/></button>}
          </div></td>
        </tr>)}</tbody>
      </table></div> : <Empty title={rows.length ? 'No matching projects' : 'No projects yet'}>
        {rows.length ? 'Clear the filters to see your projects.' : 'Create a project to import and test an API contract.'}
      </Empty>}
    </section>
  </>
}

function DeleteProject({project, close, removed}: {project: Project; close: () => void; removed: (id: string) => void}) {
  const task = useTask()
  return <Modal title="Delete project" onClose={close}>
    <div className="sq-delete-body">
      <p>Delete <strong>{project.name}</strong> and its stored contracts, tests, runs, and findings. This action is permanent.</p>
      <Feedback {...task}/>
      <div className="actions end">
        <button className="secondary" type="button" autoFocus onClick={close}>Cancel</button>
        <button className="secondary sq-delete-action" type="button" disabled={task.busy} onClick={() => void task.go(async () => {
          await api('/projects/' + project.id, 'DELETE')
          removed(project.id)
        })}>Delete project</button>
      </div>
    </div>
  </Modal>
}

type GettingStartedProps = { what: 'workspace' | 'project'; action: () => void; canCreate?: boolean; onJoined?: (id: string) => void }
function GettingStarted({what, action, canCreate = true, onJoined}: GettingStartedProps) {
  const workspaceDemo = useWorkspaceDemo()
  const [joinOpen, setJoinOpen] = useState(false)
  const [invitation, setInvitation] = useState('')
  const task = useTask()
  const needsWorkspace = what === 'workspace'
  return <section className="sq-onboarding">
    <div className="sq-onboarding-progress" aria-label="Setup progress">
      <div className={needsWorkspace ? 'sq-step sq-step--current' : 'sq-step sq-step--complete'}><span>{needsWorkspace ? '1' : <Check size={13}/>}</span>Workspace</div>
      <div className={needsWorkspace ? 'sq-step' : 'sq-step sq-step--current'}><span>2</span>Project</div>
      <div className="sq-step"><span>3</span>API contract</div>
    </div>
    <div className="panel sq-onboard-card">
      <span className="sq-onboard-icon">{needsWorkspace ? <Layers3 size={23}/> : <FolderClosed size={23}/>}</span>
      <h1>{needsWorkspace ? 'Create your workspace' : 'Add your first project'}</h1>
      <p>{needsWorkspace ? 'Give your team one place to manage API contracts, runs, and findings.'
        : !canCreate ? 'Ask a workspace owner or developer to add a project.'
        : workspaceDemo ? 'Choose an API target for your contract checks. You can use the bundled demo to explore SentriQ.'
        : 'Add an API base URL, then import your contract to start reviewing checks.'}</p>
      <div className="actions">
        {canCreate && <button className="primary" onClick={action}><Plus size={16}/>Create {what}</button>}
        {onJoined && <button className="secondary" onClick={() => setJoinOpen(true)}>Join workspace</button>}
      </div>
    </div>
    {joinOpen && onJoined && <Modal title="Join a workspace" onClose={() => setJoinOpen(false)}>
      <form onSubmit={event => {
        event.preventDefault()
        void task.go(async () => {
          const joined = await api<Workspace>('/invitations/accept', 'POST', {token: invitation.trim()})
          onJoined(joined.id)
          setJoinOpen(false)
        })
      }}>
        <label>Invitation token<input required value={invitation} maxLength={256} onChange={event => setInvitation(event.target.value)}/></label>
        <Feedback {...task}/>
        <button className="primary" disabled={task.busy}>Accept invitation</button>
      </form>
    </Modal>}
  </section>
}

type CreationProps = {
  variant: 'workspace' | 'project' | 'edit'; workspace?: Workspace; project?: Project
  close: () => void; saved: (id: string) => void
}
function Creation({variant, workspace, project, close, saved}: CreationProps) {
  const workspaceDemo = useWorkspaceDemo()
  const editing = variant === 'edit'
  const isWorkspace = variant === 'workspace'
  const [name, setName] = useState(editing ? project?.name ?? '' : '')
  const [description, setDescription] = useState(editing ? project?.description ?? '' : '')
  const [enteredTarget, setTarget] = useState<string>()
  const initialTarget = editing ? project?.base_url : 'demo://faulty'
  const target = enteredTarget ?? (!workspaceDemo && initialTarget?.startsWith('demo://') ? '' : initialTarget ?? '')
  const [environment, setEnvironment] = useState(editing ? project?.environment ?? 'local' : 'local')
  const task = useTask()
  function submit(event: FormEvent) {
    event.preventDefault()
    void task.go(async () => {
      const url = isWorkspace ? '/workspaces' : editing ? '/projects/' + project?.id : '/projects'
      const body = isWorkspace ? {name} : {
        ...(!editing && {workspace_id: workspace?.id}), name, description, base_url: target, environment,
      }
      const row = await api<{id: string}>(url, editing ? 'PATCH' : 'POST', body)
      saved(row.id)
    })
  }
  return <Modal title={editing ? 'Edit project' : isWorkspace ? 'New workspace' : 'New project'} onClose={close}>
    <form onSubmit={submit}>
      <label>Name<input required autoFocus value={name} onChange={event => setName(event.target.value)} maxLength={100}/></label>
      {!isWorkspace && <>
        <label>Description<textarea rows={2} value={description} maxLength={4000} onChange={event => setDescription(event.target.value)}/></label>
        <label>API base URL<input required type="url" pattern={workspaceDemo ? undefined : 'https?://.+'}
          placeholder="https://api.example.com" value={target} maxLength={2048} onChange={event => setTarget(event.target.value)}/>
          <small>{workspaceDemo ? 'Use demo://faulty or demo://corrected for the bundled catalog.'
            : 'Enter an HTTP or HTTPS URL. Running tests requires an operator-approved HTTPS origin.'}</small></label>
        <label>Environment<select value={environment} onChange={event => setEnvironment(event.target.value)}>
          {environments.map(value => <option key={value} value={value}>{capital(value)}</option>)}
        </select></label>
      </>}
      <Feedback {...task}/>
      <div className="actions end"><button type="button" className="secondary" onClick={close}>Cancel</button>
        <button className="primary" disabled={task.busy}>{editing ? 'Save changes' : 'Create ' + variant}</button></div>
    </form>
  </Modal>
}

type EnvironmentProps = { project: Project; canManage: boolean; close: () => void; updated: () => void; settings: () => void }
function EnvironmentPicker({project, canManage, close, updated, settings}: EnvironmentProps) {
  const [environment, setEnvironment] = useState(project.environment)
  const task = useTask()
  return <Modal title="Project environment" onClose={close}>
    <form onSubmit={event => {
      event.preventDefault()
      void task.go(async () => {
        await api<Project>('/projects/' + project.id, 'PATCH', {environment})
        updated()
        close()
      })
    }}>
      <p>Choose the environment for {project.name}. Environment variables follow this setting.</p>
      <label>Environment<select disabled={!canManage} value={environment} onChange={event => setEnvironment(event.target.value)}>
        {environments.map(value => <option key={value} value={value}>{capital(value)}</option>)}
      </select></label>
      <Feedback {...task}/>
      <div className="actions end">
        <button className="secondary" type="button" onClick={settings}>Open settings</button>
        {canManage && <button className="primary" disabled={task.busy || environment === project.environment}>Apply environment</button>}
      </div>
    </form>
  </Modal>
}
