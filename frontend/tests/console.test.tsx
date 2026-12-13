import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Auth from '../src/Auth'
import Dashboard from '../src/Dashboard'
import { Cases } from '../src/Cases'
import { api, type Project } from '../src/api'
import { TooltipProvider } from '../src/components/primitives'

vi.mock('../src/api',async load=>{
  const original=await load<typeof import('../src/api')>()
  return {...original,api:vi.fn()}
})
const mock=vi.mocked(api)
const project:Project={id:'project',workspace_id:'workspace',name:'Catalog',description:'Store API',base_url:'demo://faulty',environment:'local'}
afterEach(()=>{cleanup();mock.mockReset()})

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
