import { useMemo, useState, type ComponentType } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity, ArrowUpRight, Braces, Bug as BugIcon, CheckCircle2, ChevronRight, CircleDot,
  Clock3, FlaskConical, Gauge, Layers3, Play, Radio, RefreshCw,
} from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { api, date, scoped, type Bug, type Overview, type Project, type Run } from './api'
import { Button, Tooltip } from './components/primitives'
import { Empty, State, Tag, Title, useData } from './ui'
import './dashboard.css'

type Performance = { method: string; path: string; observations: number; mean_ms: number; max_ms: number }
type Coverage = { id: string; method: string; path: string; eligible: boolean; eligibility_reason: string; approved_cases: number }
type Flaky = { test_id: string; name: string; target: string; passed: number; failed: number }
type AnalyticsData = { performance: Performance[]; coverage: Coverage[]; flaky: Flaky[] }
type AnalyticsView = 'Performance' | 'Coverage' | 'Flaky checks'

function Stat({ label, value, icon: Icon, detail, tone }: {
  label: string; value: string | number; icon: ComponentType<{size:number}>; detail: string; tone?: string
}) {
  return <article className="operator-stat">
    <span className="stat-heading"><Icon size={16} />{label}</span>
    <strong className={tone}>{value}</strong>
    <small>{detail}</small>
  </article>
}

function rangeData(trend: Overview['trend'], days: number) {
  const start = new Date()
  start.setUTCHours(0, 0, 0, 0)
  start.setUTCDate(start.getUTCDate() - days + 1)
  const byDate = new Map(trend.map(entry => [entry.date, entry]))
  return Array.from({ length: days }, (_, index) => {
    const current = new Date(start)
    current.setUTCDate(current.getUTCDate() + index)
    const key = current.toISOString().slice(0, 10)
    return { date: key, passed: byDate.get(key)?.passed ?? 0, failed: byDate.get(key)?.failed ?? 0 }
  })
}

function ExecutionChart({ trend }: { trend: Overview['trend'] }) {
  const [days, setDays] = useState(14)
  const data = useMemo(() => rangeData(trend, days), [trend, days])
  const totals = data.reduce((total, row) => ({ passed: total.passed + row.passed, failed: total.failed + row.failed }), { passed: 0, failed: 0 })
  return <section className="panel activity-panel">
    <div className="panel-head activity-head">
      <div><h2>Execution activity</h2><p>Recorded test outcomes by day</p></div>
      <div className="period-tabs" role="group" aria-label="Activity date range">
        {[7, 14, 30].map(period => <button key={period} type="button" aria-pressed={period === days} onClick={() => setDays(period)}>{period}d</button>)}
      </div>
    </div>
    <div className="activity-legend"><span><i/>{totals.passed} passed</span><span><i/>{totals.failed} failed</span></div>
    {totals.passed + totals.failed > 0 ? <div className="activity-plot" aria-label={`Execution chart for the last ${days} days`}>
      <ResponsiveContainer height={210} width="100%" minWidth={0}>
        <BarChart data={data} margin={{ top: 7, right: 8, bottom: 0, left: -15 }}>
          <CartesianGrid stroke="var(--line-subtle)" vertical={false} />
          <XAxis dataKey="date" tickFormatter={(key:string) => key.slice(5).replace('-', '/')} tickLine={false} axisLine={false} minTickGap={16} tick={{ fill: 'var(--muted)', fontSize: 11 }} />
          <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }} />
          <ChartTooltip cursor={{ fill: 'var(--inset)' }} contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', borderRadius: 8, color: 'var(--text)' }} />
          <Bar dataKey="passed" name="Passed" fill="var(--chart-passed)" radius={[3,3,0,0]} maxBarSize={20} isAnimationActive={false} />
          <Bar dataKey="failed" name="Failed" fill="var(--chart-failed)" radius={[3,3,0,0]} maxBarSize={20} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div> : <div className="activity-empty"><Empty title="No execution activity yet">Run approved test cases to see outcomes here.</Empty></div>}
  </section>
}

function ProjectCoverage({ project, stats }: { project: Project; stats: Overview }) {
  return <section className="panel project-coverage">
    <div className="panel-head"><h2><Layers3 size={17} />Project health</h2><Link className="link" to="/analytics">Analytics <ChevronRight size={13} /></Link></div>
    <div className="project-health-meta">
      <span className="health-icon"><Radio size={19}/></span>
      <div><strong>{project.name}</strong><code>{project.base_url}</code></div>
      <Tag value={project.environment}/>
    </div>
    <div className="coverage-metrics">
      <div className="coverage-head"><span>Eligible endpoint coverage</span><strong>{stats.coverage}%</strong></div>
      <div role="img" aria-label={stats.coverage + ' percent of eligible endpoints have approved checks'}>
        <progress value={stats.coverage} max={100} />
      </div>
      <small>Share of eligible endpoints with an approved check</small>
    </div>
    <div className="coverage-foot">
      <span><Gauge size={15} /> Mean response</span><strong>{stats.mean_latency_ms == null ? '—' : stats.mean_latency_ms + ' ms'}</strong>
    </div>
  </section>
}

function RecentRuns({ runs }: { runs: Run[] }) {
  return <section className="panel overview-table">
    <div className="panel-head"><h2>Recent runs</h2><Link className="link" to="/runs">All runs <ChevronRight size={13}/></Link></div>
    {runs.length > 0 ? <div className="table-wrap"><table><thead><tr><th>Run</th><th>Status</th><th>Passed</th><th>Failed</th><th>Started</th></tr></thead>
      <tbody>{runs.slice(0, 6).map(run => <tr key={run.id}>
        <td><Link className="trace-link" to={'/runs/'+run.id}><Play size={14}/><code>{run.id.slice(0,8)}</code></Link></td>
        <td><Tag value={run.status}/></td><td>{run.passed}</td><td>{run.failed}</td><td className="meta">{date(run.created_at)}</td>
      </tr>)}</tbody></table></div> : <Empty title="No runs yet"><Link to="/tests">Review your first test cases</Link></Empty>}
  </section>
}

function RecentFindings({ bugs }: { bugs: Bug[] }) {
  return <section className="panel">
    <div className="panel-head"><h2>Recent findings</h2><Link className="link" to="/bugs">All findings <ChevronRight size={13}/></Link></div>
    {bugs.length > 0 ? <div className="list">{bugs.slice(0, 4).map(bug => <Link className="list-row" key={bug.id} to={'/bugs?finding='+bug.id}>
      <span className="finding-symbol"><CircleDot size={15}/></span>
      <div><strong>{bug.title}</strong><small><code>{bug.method} {bug.path}</code></small></div>
      <Tag value={bug.severity}/>
    </Link>)}</div> : <Empty title="No findings recorded">Failed contract assertions appear here after a run.</Empty>}
  </section>
}

function AnalyticsTables({ project, refreshVersion }: { project: Project; refreshVersion: number }) {
  const [view, setView] = useState<AnalyticsView>('Performance')
  const data = useData<AnalyticsData>(async () => {
    const [performance, coverage, flaky] = await Promise.all([
      api<Performance[]>(scoped('/analytics/performance', project)),
      api<Coverage[]>(scoped('/analytics/coverage', project)),
      api<Flaky[]>(scoped('/analytics/flaky', project)),
    ])
    return { performance, coverage, flaky }
  }, [project.id, refreshVersion])
  return <section className="panel analytics-detail">
    <div className="panel-head"><h2>Endpoint insights</h2><div className="period-tabs" role="group" aria-label="Insight view">
      {(['Performance','Coverage','Flaky checks'] as const).map(label => <button key={label} type="button" aria-pressed={view === label} onClick={() => setView(label)}>{label}</button>)}
    </div></div>
    <State resource={data}>{({performance, coverage, flaky}) => {
      if (view === 'Performance') return performance.length > 0 ? <div className="table-wrap">
        <table><thead><tr><th>Operation</th><th>Responses</th><th>Mean</th><th>Slowest</th></tr></thead>
          <tbody>{performance.map(row => <tr key={row.method+row.path}><td><Tag value={row.method}/> <code>{row.path}</code></td><td>{row.observations}</td><td>{row.mean_ms} ms</td><td>{row.max_ms} ms</td></tr>)}</tbody></table>
      </div> : <Empty title="No response timings">Run tests to populate endpoint performance.</Empty>
      if (view === 'Coverage') return coverage.length > 0 ? <div className="table-wrap">
        <table><thead><tr><th>Operation</th><th>Approved cases</th><th>Eligibility</th></tr></thead>
          <tbody>{coverage.map(row => <tr key={row.id}><td><Tag value={row.method}/> <Link to={'/explorer?endpoint='+row.id}><code>{row.path}</code></Link></td><td>{row.approved_cases}</td><td>{row.eligible ? 'Eligible' : row.eligibility_reason}</td></tr>)}</tbody></table>
      </div> : <Empty title="No imported endpoints"><Link to="/explorer">Import an API contract</Link></Empty>
      return flaky.length > 0 ? <div className="table-wrap">
        <table><thead><tr><th>Case</th><th>Target</th><th>Passed</th><th>Failed</th></tr></thead>
          <tbody>{flaky.map((row,index) => <tr key={row.test_id+row.target+index}><td><Link to={'/tests?case='+row.test_id}>{row.name}</Link></td><td><code>{row.target}</code></td><td>{row.passed}</td><td>{row.failed}</td></tr>)}</tbody></table>
      </div> : <Empty title="No flaky checks observed">The same check must have both passing and failing outcomes on the same target.</Empty>
    }}</State>
  </section>
}

export default function Dashboard({ project, analytics = false }: { project: Project; analytics?: boolean }) {
  const [refreshVersion, setRefreshVersion] = useState(0)
  const resource = useData(async () => {
    const [stats, runs, bugs] = await Promise.all([
      api<Overview>(scoped('/analytics/overview', project)),
      api<Run[]>(scoped('/test-runs', project)),
      api<Bug[]>(scoped('/bugs', project)),
    ])
    return { stats, runs, bugs }
  }, [project.id, refreshVersion])

  return <>
    <Title name={analytics ? 'Analytics' : 'Project overview'}
      summary={analytics ? 'Performance, coverage and test reliability.' : 'Contract health and recent activity for ' + project.name + '.'}>
      <Tooltip text="Refresh project metrics"><Button variant="ghost" aria-label="Refresh project metrics" onClick={() => setRefreshVersion(version => version + 1)}><RefreshCw size={16}/></Button></Tooltip>
      <Link className="secondary" to="/explorer"><Braces size={16}/>API Explorer</Link>
      <Link className="primary" to="/tests"><Play size={15}/>Review tests</Link>
    </Title>
    <State resource={resource}>{({ stats, runs, bugs }) => <>
      <section className="operator-stats" aria-label="Project metrics">
        <Stat label="Endpoints" value={stats.endpoints} icon={Braces} detail="Imported operations" />
        <Stat label="Test cases" value={stats.tests} icon={FlaskConical} detail="Drafts and reviewed cases" />
        <Stat label="Pass rate" value={stats.passed+stats.failed ? stats.pass_rate+'%' : '—'} icon={CheckCircle2} detail={`${stats.passed} passed · ${stats.failed} failed`} tone={stats.failed ? undefined : 'positive'} />
        <Stat label="Open findings" value={stats.bugs ?? bugs.filter(bug => ['open','in_progress'].includes(bug.status)).length} icon={BugIcon} detail="Open or in progress" />
      </section>
      <div className="operator-grid">
        <ExecutionChart trend={stats.trend} />
        <ProjectCoverage project={project} stats={stats} />
      </div>
      {analytics ? <AnalyticsTables project={project} refreshVersion={refreshVersion} /> :
        <div className="operator-grid recent-grid"><RecentRuns runs={runs}/><RecentFindings bugs={bugs}/></div>}
      <div className="overview-quick-links">
        <Link to="/playground"><Activity size={15}/> API Playground <ArrowUpRight size={13}/></Link>
        <Link to="/workflows"><Clock3 size={15}/> Workflows and schedules <ArrowUpRight size={13}/></Link>
      </div>
    </>}</State>
  </>
}
