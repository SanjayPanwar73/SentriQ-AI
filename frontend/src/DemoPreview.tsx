import { ArrowRight, CheckCircle2, XCircle } from 'lucide-react'
import { api } from './api'
import { Modal, State, useData } from './ui'

type Outcome = { passed: boolean; status_code: number; failures: string[] }
type Preview = {
  operations: number
  checks: { method: string; path: string; faulty: Outcome; corrected: Outcome }[]
}

// Only an explicit server opt-in permits demo account creation.
export async function workspaceDemoEnabled() {
  const capabilities = await api<{workspace_demo: boolean}>('/capabilities').catch(() => null)
  return capabilities?.workspace_demo === true
}

async function loadPreview() {
  const preview = await api<Preview>('/demo/preview')
  if (!preview?.checks?.length) throw new Error('No contract checks were returned. Try again in a moment.')
  return preview
}

function Result({label, outcome}: {label: string; outcome: Outcome}) {
  const Icon = outcome.passed ? CheckCircle2 : XCircle
  return <div>
    <dt>{label}</dt>
    <dd>
      <span className={outcome.passed ? 'sq-demo-pass' : 'sq-demo-fail'}>
        <Icon size={15} aria-hidden="true"/>{outcome.passed ? 'Passed' : 'Failed'}
      </span>
      <code>HTTP {outcome.status_code}</code>
    </dd>
    {outcome.failures.map((failure, index) => <dd className="sq-demo-evidence" key={index}>{failure}</dd>)}
  </div>
}

export function DemoPreview({close, register}: {close: () => void; register: () => void}) {
  const preview = useData(loadPreview, [])
  return <Modal wide title="Fieldwork Store · Contract comparison" onClose={close}>
    <div className="sq-demo-comparison">
      <p>Compare the same checks against two versions of a sample API. Each result shows the HTTP status and any failed assertions.</p>
      <State resource={preview}>{({operations, checks}) => <>
        <div className="sq-demo-summary">
          <span>{operations} documented {operations === 1 ? 'operation' : 'operations'}</span>
          <span>{checks.length} {checks.length === 1 ? 'check' : 'checks'} per version</span>
        </div>
        <ul aria-label="Contract checks">
          {checks.map(check => <li key={check.method + check.path}>
            <code><b>{check.method}</b> {check.path}</code>
            <dl>
              <Result label="Faulty API" outcome={check.faulty}/>
              <Result label="Corrected API" outcome={check.corrected}/>
            </dl>
          </li>)}
        </ul>
      </>}</State>
      <div className="sq-demo-next">
        <p>Ready to test your own API?</p>
        <button className="primary" type="button" onClick={register}>Create an account<ArrowRight size={15}/></button>
      </div>
    </div>
  </Modal>
}
