import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import Auth from '../src/Auth'
import Dashboard from '../src/Dashboard'
import { Cases } from '../src/Cases'
import { api, restore, type Project } from '../src/api'
import { TooltipProvider } from '../src/components/primitives'

vi.mock('../src/api',async load=>{
  const original=await load<typeof import('../src/api')>()
  return {...original,api:vi.fn(),restore:vi.fn()}
})
const mock=vi.mocked(api)
const project:Project={id:'project',workspace_id:'workspace',name:'Catalog',description:'Store API',base_url:'demo://faulty',environment:'local'}
afterEach(()=>{cleanup();mock.mockReset();vi.mocked(restore).mockReset()})

const demoResponse = {
  operations: 7,
  checks: [{
    method: 'GET', path: '/catalog/items',
    faulty: {passed: false, status_code: 201, failures: ['Expected 200, received 201.']},
    corrected: {passed: true, status_code: 200, failures: []},
  }],
}

describe('Public demo', () => {
  it('compares the actual API results and opens registration without creating an account', async () => {
    mock.mockResolvedValueOnce({workspace_demo: false}).mockResolvedValueOnce(demoResponse)
    const onLogin = vi.fn()
    render(<Auth onLogin={onLogin}/>)
    fireEvent.click(screen.getByRole('button', {name: 'Try the demo'}))
    const preview = within(await screen.findByRole('dialog', {name: /Contract comparison/}))
    expect(await preview.findByText('7 documented operations')).toBeTruthy()
    expect(preview.getByText(/catalog\/items/)).toBeTruthy()
    expect(preview.getByText('HTTP 201')).toBeTruthy()
    expect(preview.getByText('Expected 200, received 201.')).toBeTruthy()
    expect(preview.getByText('HTTP 200')).toBeTruthy()
    expect(preview.getByText('Passed')).toBeTruthy()
    fireEvent.click(preview.getByRole('button', {name:'Create an account'}))
    expect(await screen.findByRole('heading', {name:'Create your account'})).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(mock.mock.calls).toEqual([['/capabilities'], ['/demo/preview']])
    expect(onLogin).not.toHaveBeenCalled()
  })

  it('keeps the demo read-only on capability errors and lets the visitor retry failed checks', async () => {
    mock.mockRejectedValueOnce(new Error('Capabilities unavailable'))
      .mockRejectedValueOnce(new Error('Could not load results.')).mockResolvedValueOnce(demoResponse)
    render(<Auth onLogin={vi.fn()}/>)
    fireEvent.click(screen.getByRole('button', {name:'Launch demo'}))
    const preview = within(await screen.findByRole('dialog'))
    expect((await preview.findByRole('alert')).textContent).toContain('Could not load results.')
    fireEvent.click(preview.getByRole('button', {name:'Retry'}))
    expect(await preview.findByText('Failed')).toBeTruthy()
    expect(mock.mock.calls).toEqual([['/capabilities'], ['/demo/preview'], ['/demo/preview']])
  })

  it.each([false, true])('uses the server demo flag (%s) to select a new project target', async workspaceDemo => {
    vi.mocked(restore).mockResolvedValue({access_token:'test', user:{id:'user', name:'Member', email:'member@example.com'}})
    mock.mockImplementation(async path => {
      if (path === '/capabilities') return {workspace_demo:workspaceDemo}
      if (path === '/workspaces') return [{id:'workspace', name:'Engineering',role:'owner'}]
      return []
    })
    render(<MemoryRouter><App/></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', {name:'Create project'}))
    const target = screen.getByRole<HTMLInputElement>('textbox', {name:/API base URL/})
    expect(target.value).toBe(workspaceDemo ? 'demo://faulty' : '')
    fireEvent.change(target, {target:{value:'demo://corrected'}})
    expect(target.checkValidity()).toBe(workspaceDemo)
    fireEvent.change(target, {target:{value:'http://api.example.com'}})
    expect(target.checkValidity()).toBe(true)
  })
})

describe('SentriQ console',()=>{
  it('renders data returned by the analytics API',async()=>{
    mock.mockImplementation(async path=>path.startsWith('/analytics') ? {
      endpoints:8,tests:4,passed:2,failed:2,pass_rate:50,coverage:50,trend:[],
    } : [])
    render(<TooltipProvider><MemoryRouter><Dashboard project={project}/></MemoryRouter></TooltipProvider>)
    expect(await screen.findByRole('heading',{name:'Project overview'})).toBeTruthy()
    const endpoints = (await screen.findByText('Endpoints',{exact:true})).closest('article')!
    expect(within(endpoints).getByText('8',{exact:true})).toBeTruthy()
    expect(screen.getByRole('img',{name:'50 percent of eligible endpoints have approved checks'})).toBeTruthy()
    expect(await screen.findByText('No execution activity yet')).toBeTruthy()
  })
  it('shows account registration validation errors',async()=>{
    mock.mockRejectedValue(new Error('This email is already in use.'))
    render(<Auth onLogin={vi.fn()}/>)
    fireEvent.click(screen.getByRole('button',{name:'Create an account'}))
    fireEvent.change(screen.getByLabelText('Full name'),{target:{value:'Team operator'}})
    fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'team@example.com'}})
    fireEvent.change(screen.getByLabelText('Password'),{target:{value:'Sample-password-25'}})
    fireEvent.click(screen.getByRole('button',{name:'Create account'}))
    expect((await screen.findByRole('alert')).textContent).toContain('This email is already in use.')
  })
  it('removes surrounding whitespace from pasted password reset codes',async()=>{
    mock.mockResolvedValue({message:'Check your inbox for the reset code.'})
    render(<Auth onLogin={vi.fn()}/>)
    fireEvent.click(screen.getByRole('button',{name:/^Sign in$/}))
    fireEvent.click(screen.getByRole('button',{name:'Forgot password?'}))
    fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'team@example.com'}})
    fireEvent.click(screen.getByRole('button',{name:'Send reset code'}))
    fireEvent.change(await screen.findByLabelText('Reset code'),{target:{value:'  reset-code-from-email  '}})
    fireEvent.change(screen.getByLabelText('Password'),{target:{value:'Updated-password-25'}})
    fireEvent.click(screen.getByRole('button',{name:'Save password'}))
    await waitFor(()=>expect(mock).toHaveBeenCalledWith('/auth/reset-password','POST',{
      token:'reset-code-from-email',password:'Updated-password-25',
    }))
    expect(await screen.findByText('Password updated. Sign in to continue.')).toBeTruthy()
  })
  it('approves explicitly selected drafts',async()=>{
    const draft={id:'draft',name:'Check list',path:'/products',method:'GET',category:'contract',priority:'low',status:'draft',expected_status:200}
    mock.mockImplementation(async path=>path.startsWith('/tests?')?[draft]:draft)
    render(<MemoryRouter><Cases project={project}/></MemoryRouter>)
    fireEvent.click(await screen.findByRole('checkbox',{name:'Select Check list'}))
    fireEvent.click(screen.getByRole('button',{name:'Approve selected'}))
    await waitFor(()=>expect(mock).toHaveBeenCalledWith('/tests/draft/approve','POST'))
  })
})
