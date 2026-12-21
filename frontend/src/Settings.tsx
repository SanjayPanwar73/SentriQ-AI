import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Copy, KeyRound, Laptop, LogOut, Server, ShieldCheck, Trash2, UserRound, Users } from 'lucide-react'
import { api, date, pretty, type Project, type User, type Workspace } from './api'
import { Feedback, Modal, State, Tag, Title, useData, useTask, useWorkspaceDemo } from './ui'
import { StudioEmpty, StudioPanel } from './Studio'

type Props = {
  user:User; workspace?:Workspace; project?:Project; setUser:(user:User)=>void; editProject:()=>void;
  onUpdated:()=>void; onWorkspaceUpdated:()=>void; onLogout:()=>void;
}
type Member = {user_id:string; name:string; email:string; role:string}
type Invite = {id:string; email:string; role:string; expires_at:string; token?:string}
type Audit = {id:string; action:string; created_at:string}
type Session = {id:string; created_at:string; expires_at:string}
type Variable = {name:string; secret:boolean; target:string; updated_at:string}
type Confirmation = {title:string; message:string; action:string; perform:()=>Promise<void>}
const managers = (role:string) => role==='owner'||role==='admin'
const sections = [
  {title:'Profile',key:'profile',icon:UserRound},
  {title:'Team',key:'team',icon:Users},
  {title:'Environment',key:'environment',icon:Server},
  {title:'Security',key:'security',icon:ShieldCheck},
]

export default function Settings({user,workspace,project,setUser,editProject,onUpdated,onWorkspaceUpdated,onLogout}: Props) {
  const [params,setParams]=useSearchParams()
  const section = sections.find(item=>item.key===params.get('section'))?.key ?? 'profile'
  return <div className="studio-content">
    <Title name="Settings" summary="Manage account details, workspace access, and project configuration.">
      <button className="secondary" onClick={onLogout}><LogOut size={15}/>Sign out</button>
    </Title>
    <div className="studio-settings-layout">
      <nav className="panel studio-settings-nav" aria-label="Settings sections">
        {sections.map(({title,key,icon:Icon})=><button key={key} className={'studio-workflow-link '+(section===key?'is-active':'')} aria-pressed={section===key} onClick={()=>setParams(key==='profile'?{}:{section:key})}><Icon size={16}/>{title}</button>)}
      </nav>
      <div className="studio-settings-content">
        {section==='profile'&&<Profile key={user.id} user={user} setUser={setUser}/>}
        {section==='team'&&<>
          {workspace&&<Team key={workspace.id} workspace={workspace} onWorkspaceUpdated={onWorkspaceUpdated}/>}
          <JoinWorkspace onWorkspaceUpdated={onWorkspaceUpdated}/>
        </>}
        {section==='environment'&&(project&&workspace
          ? <Environment key={project.id+project.environment} project={project} workspace={workspace} editProject={editProject} onUpdated={onUpdated}/>
          : <StudioPanel title="Project environment" icon={Server}><StudioEmpty icon={Server} title="Select a project to continue"/></StudioPanel>)}
        {section==='security'&&<Security workspace={workspace}/>}
      </div>
    </div>
  </div>
}

function Profile({user,setUser}: {user:User;setUser:(user:User)=>void}) {
  const [name,setName]=useState(user.name)
  const [runAlertEmails,setRunAlertEmails]=useState(Boolean(user.run_alert_emails))
  const task=useTask()
  return <StudioPanel title="Profile" icon={UserRound}>
    <form className="studio-body" onSubmit={event=>{event.preventDefault();void task.go(async()=>{
      setUser(await api<User>('/auth/me','PATCH',{name:name.trim(),run_alert_emails:runAlertEmails}))
    },'Profile saved.')}}>
      <div className="studio-profile-user"><span className="studio-person-avatar">{(name.trim()||user.name).slice(0,1).toUpperCase()}</span><div><strong>{user.name}</strong><p>{user.email}</p></div></div>
      <div className="studio-fields">
        <label>Display name<input required value={name} onChange={event=>setName(event.target.value)} maxLength={100}/></label>
        <label>Email address<input type="email" value={user.email} readOnly/></label>
      </div>
      <label className="checkline">
        <input type="checkbox" checked={runAlertEmails} onChange={event=>setRunAlertEmails(event.target.checked)}/>
        Email me about failed test runs and new bug reports
      </label>
      <Feedback {...task}/>
      <button className="primary" disabled={task.busy||!name.trim()}>Save profile</button>
    </form>
  </StudioPanel>
}

function JoinWorkspace({onWorkspaceUpdated}: {onWorkspaceUpdated:()=>void}) {
  const [token,setToken]=useState('')
  const task=useTask()
  return <StudioPanel title="Join a workspace" icon={KeyRound}><form className="studio-body" onSubmit={event=>{event.preventDefault();void task.go(async()=>{
    await api('/invitations/accept','POST',{token:token.trim()})
    setToken('')
    onWorkspaceUpdated()
  },'Invitation accepted. Select the workspace from the sidebar.')}}>
    <label>Invitation token<input required value={token} onChange={event=>setToken(event.target.value)} maxLength={256}/></label>
    <Feedback {...task}/>
    <button className="secondary" disabled={task.busy||!token.trim()}>Accept invitation</button>
  </form></StudioPanel>
}

function Team({workspace,onWorkspaceUpdated}: {workspace:Workspace;onWorkspaceUpdated:()=>void}) {
  const path='/workspaces/'+workspace.id
  const manager=managers(workspace.role)
  const data=useData(async()=>{
    const [members,invites]=await Promise.all([api<Member[]>(path+'/members'),manager?api<Invite[]>(path+'/invitations'):Promise.resolve([])])
    return {members,invites}
  },[path,manager])
  const [label,setLabel]=useState(workspace.name)
  const [email,setEmail]=useState('')
  const [role,setRole]=useState('developer')
  const [token,setToken]=useState('')
  const [confirm,setConfirm]=useState<Confirmation>()
  const roles=workspace.role==='owner'?['admin','developer','viewer']:['developer','viewer']
  const task=useTask()
  return <StudioPanel title="Workspace team" icon={Users} action={<Tag value={workspace.role}/>}>
    {manager&&<form className="studio-body" onSubmit={event=>{event.preventDefault();void task.go(async()=>{
      await api(path,'PATCH',{name:label.trim()})
      onWorkspaceUpdated()
    },'Workspace saved.')}}>
      <label>Workspace name<input required value={label} onChange={event=>setLabel(event.target.value)} maxLength={100}/></label>
      <button className="secondary" disabled={task.busy||!label.trim()||label.trim()===workspace.name}>Save workspace</button>
    </form>}
    <div className="studio-body studio-table-section"><Feedback {...task}/><h3>Members</h3>
      <State resource={data}>{({members,invites})=><>
        <div className="studio-table-wrap"><table className="studio-table"><thead><tr><th>Member</th><th>Role</th><th><span className="studio-visually-hidden">Actions</span></th></tr></thead>
          <tbody>{members.map(member=>{
            const editable=manager&&member.role!=='owner'&&(workspace.role==='owner'||member.role!=='admin')
            return <tr key={member.user_id}>
              <td><div className="studio-member"><span className="studio-person-avatar">{member.name.slice(0,1).toUpperCase()}</span><span><strong>{member.name}</strong><small>{member.email}</small></span></div></td>
              <td>{editable?<select aria-label={'Role for '+member.name} value={member.role} disabled={task.busy} onChange={event=>{
                const next=event.target.value
                void task.go(async()=>{await api(path+'/members/'+member.user_id,'PATCH',{role:next});data.refresh()},'Role updated.')
              }}>{roles.map(item=><option key={item}>{item}</option>)}</select>:<Tag value={member.role}/>}</td>
              <td>{editable&&<button className="icon-btn" title="Remove member" aria-label={'Remove '+member.name} onClick={()=>setConfirm({
                title:'Remove workspace access',
                message:member.name+' will lose access to '+workspace.name+'.',
                action:'Remove member',
                perform:async()=>{await api(path+'/members/'+member.user_id,'DELETE');data.refresh()},
              })}><Trash2 size={15}/></button>}</td>
            </tr>
          })}</tbody>
        </table></div>
        {manager&&<>
          <h3>Invite a member</h3>
          <form onSubmit={event=>{event.preventDefault();void task.go(async()=>{
            const invitation=await api<Invite>(path+'/invite','POST',{email,role})
            setToken(invitation.token||'')
            setEmail('')
            data.refresh()
          },'Invitation created. Copy the token to share it with the recipient.')}}>
            <div className="studio-fields">
              <label>Email address<input required type="email" value={email} onChange={event=>setEmail(event.target.value)}/></label>
              <label>Role<select value={role} onChange={event=>setRole(event.target.value)}>{roles.map(item=><option key={item}>{item}</option>)}</select></label>
            </div>
            <button className="secondary" disabled={task.busy}>Create invitation</button>
          </form>
          {token&&<div className="studio-invite-token">
            <label>Invitation token<input readOnly value={token} onFocus={event=>event.currentTarget.select()}/></label>
            <button className="secondary" onClick={()=>void task.go(()=>navigator.clipboard.writeText(token),'Invitation token copied.')}><Copy size={15}/>Copy token</button>
          </div>}
          {invites.length>0&&<><h3>Pending invitations</h3><div className="studio-results">{invites.map(invite=><div className="studio-result-row" key={invite.id}>
            <span><strong>{invite.email}</strong><small>{invite.role} · expires {date(invite.expires_at)}</small></span>
            {(workspace.role==='owner'||invite.role!=='admin')&&<button className="secondary" disabled={task.busy} onClick={()=>setConfirm({
              title:'Revoke invitation',
              message:'The invitation to '+invite.email+' will expire immediately.',
              action:'Revoke invitation',
              perform:async()=>{await api(path+'/invitations/'+invite.id,'DELETE');setToken('');data.refresh()},
            })}>Revoke</button>}
          </div>)}</div></>}
        </>}
      </>}</State>
    </div>
    {confirm&&<ConfirmDialog value={confirm} close={()=>setConfirm(undefined)}/>}
  </StudioPanel>
}

function Environment({project,workspace,editProject,onUpdated}: {project:Project;workspace:Workspace;editProject:()=>void;onUpdated:()=>void}) {
  const workspaceDemo=useWorkspaceDemo()
  const path='/projects/'+project.id
  const data=useData(()=>api<Variable[]>(path+'/variables'),[path,project.environment,project.base_url])
  const [name,setName]=useState('')
  const [value,setValue]=useState('')
  const [secret,setSecret]=useState(true)
  const [confirm,setConfirm]=useState<Confirmation>()
  const task=useTask()
  const canEdit=workspace.role!=='viewer'
  return <>
    <StudioPanel title="Project environment" icon={Server} action={<Tag value={project.environment}/>}>
      <div className="studio-body">
        <dl className="studio-description"><div><dt>Project</dt><dd>{project.name}</dd></div><div><dt>API target</dt><dd><code>{project.base_url}</code></dd></div></dl>
        <Feedback {...task}/>
        <div className="actions">
          {canEdit&&<button className="secondary" onClick={editProject}>Edit project</button>}
          {canEdit&&workspaceDemo&&project.base_url.startsWith('demo://')&&<button className="primary" disabled={task.busy} onClick={()=>void task.go(async()=>{
            const base_url=project.base_url==='demo://corrected'?'demo://faulty':'demo://corrected'
            await api(path,'PATCH',{base_url})
            onUpdated()
          },'Project target updated.')}>Switch to {project.base_url==='demo://corrected'?'faulty':'corrected'} demo</button>}
        </div>
      </div>
    </StudioPanel>
    <StudioPanel title="Environment variables" icon={KeyRound}>
      <div className="studio-body">
        <p>Variables are scoped to this project target. Use <code>{'{{NAME}}'}</code> to reference a non-secret variable in a documented request parameter.</p>
        <State resource={data}>{variables=>variables.length?<div className="studio-results">{variables.map(variable=><div className="studio-result-row" key={variable.name}>
          <KeyRound size={16}/><span><strong>{variable.name}</strong><small>{variable.secret?'Secret':'Request parameter'} · {variable.target}</small></span>
          {managers(workspace.role)&&<button className="secondary" disabled={task.busy} onClick={()=>setConfirm({
            title:'Remove variable',
            message:variable.name+' will no longer be available to requests.',
            action:'Remove variable',
            perform:async()=>{await api(path+'/variables/'+encodeURIComponent(variable.name),'DELETE');data.refresh()},
          })}>Remove</button>}
        </div>)}</div>:<StudioEmpty icon={KeyRound} title="No variables saved"/>}</State>
        {managers(workspace.role)&&<form onSubmit={event=>{event.preventDefault();void task.go(async()=>{
          await api(path+'/variables/'+encodeURIComponent(name),'PUT',{value,secret})
          setName('')
          setValue('')
          data.refresh()
        },'Variable saved.')}}>
          <div className="studio-fields">
            <label>Variable name<input required value={name} onChange={event=>setName(event.target.value)} pattern="[A-Za-z_][A-Za-z0-9_]{0,63}" placeholder="CATALOG_ID"/></label>
            <label>Value<input required type={secret?'password':'text'} value={value} onChange={event=>setValue(event.target.value)} autoComplete="off" maxLength={512}/></label>
          </div>
          <label className="checkline"><input type="checkbox" checked={secret} onChange={event=>setSecret(event.target.checked)}/>Store as secret</label>
          <button className="primary" disabled={task.busy}>Save variable</button>
        </form>}
      </div>
    </StudioPanel>
    {confirm&&<ConfirmDialog value={confirm} close={()=>setConfirm(undefined)}/>}
  </>
}

function Security({workspace}: {workspace?:Workspace}) {
  const auditPath=workspace&&managers(workspace.role)?'/workspaces/'+workspace.id+'/audit':undefined
  const data=useData(async()=>{
    const [sessions,audit]=await Promise.all([api<Session[]>('/auth/sessions'),auditPath?api<Audit[]>(auditPath):Promise.resolve([])])
    return {sessions,audit}
  },[auditPath])
  const [confirm,setConfirm]=useState<Confirmation>()
  return <>
    <StudioPanel title="Active sessions" icon={Laptop}>
      <State resource={data}>{({sessions})=>sessions.length?<div className="studio-results">{sessions.map(session=><div className="studio-result-row" key={session.id}>
        <Laptop size={16}/><span><strong>Session {session.id.slice(0,8)}</strong><small>Started {date(session.created_at)} · expires {date(session.expires_at)}</small></span>
        <button className="secondary" onClick={()=>setConfirm({title:'Revoke session',message:'This session will have to sign in again.',action:'Revoke session',
          perform:async()=>{await api('/auth/sessions/'+session.id,'DELETE');data.refresh()}})}>Revoke session</button>
      </div>)}</div>:<StudioEmpty icon={Laptop} title="No active sessions"/>}</State>
    </StudioPanel>
    {auditPath&&<StudioPanel title="Workspace audit log" icon={ShieldCheck}>
      <State resource={data}>{({audit})=>audit.length?<div className="studio-table-wrap"><table className="studio-table">
        <thead><tr><th>Event</th><th>Recorded</th></tr></thead><tbody>{audit.map(entry=><tr key={entry.id}><td>{pretty(entry.action.replaceAll('.',' '))}</td><td>{date(entry.created_at)}</td></tr>)}</tbody>
      </table></div>:<StudioEmpty icon={ShieldCheck} title="No audit events"/>}</State>
    </StudioPanel>}
    {confirm&&<ConfirmDialog value={confirm} close={()=>setConfirm(undefined)}/>}
  </>
}

function ConfirmDialog({value,close}: {value:Confirmation;close:()=>void}) {
  const task=useTask()
  return <Modal title={value.title} onClose={close}><div className="studio-body"><p>{value.message}</p><Feedback {...task}/>
    <div className="actions end"><button className="secondary" onClick={close}>Cancel</button>
      <button className="primary" disabled={task.busy} onClick={()=>void task.go(async()=>{await value.perform();close()})}>{value.action}</button>
    </div></div>
  </Modal>
}
