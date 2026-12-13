import { expect, test, type Page } from '@playwright/test'

async function seedProject(page: Page) {
  const registration = await page.request.post('/api/v1/auth/register', {
    data: { name: 'Shell operator', email: 'shell-' + crypto.randomUUID() + '@example.com', password: crypto.randomUUID() },
  })
  expect(registration.ok()).toBeTruthy()
  const identity = await registration.json()
  const headers = { Authorization: 'Bearer ' + identity.access_token }
  const workspace = await page.request.post('/api/v1/workspaces', { headers, data: { name: 'Shell workspace' } })
  expect(workspace.ok()).toBeTruthy()
  const workspaceId = (await workspace.json()).id as string
  const project = await page.request.post('/api/v1/projects', {
    headers, data: { workspace_id: workspaceId, name: 'Shell catalog', base_url: 'demo://faulty', environment: 'local' },
  })
  expect(project.ok()).toBeTruthy()
  const id = (await project.json()).id as string
  const contract = await page.request.post('/api/v1/projects/' + id + '/specifications/import', { headers, data: { demo: true } })
  expect(contract.ok()).toBeTruthy()
  const generated = await page.request.post('/api/v1/tests/generate', { headers, data: { project_id: id } })
  expect(generated.ok()).toBeTruthy()
  const cases = await generated.json() as {id: string}[]
  expect(cases.length).toBeGreaterThan(0)
  for (const row of cases) {
    const approval = await page.request.post('/api/v1/tests/' + row.id + '/approve', { headers })
    expect(approval.ok()).toBeTruthy()
  }
  const accepted = await page.request.post('/api/v1/test-runs', { headers, data: { project_id: id } })
  expect(accepted.ok()).toBeTruthy()
  const run = await accepted.json()
  await expect.poll(async () => {
    const result = await page.request.get('/api/v1/test-runs/' + run.id, { headers })
    return (await result.json()).status
  }, {timeout: 15_000}).toBe('failed')
  return { id, workspaceId, headers }
}

test('searches live project records, opens notifications, and updates the environment', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900})
  const { id, headers } = await seedProject(page)
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'Project overview'})).toBeVisible()

  await page.getByRole('button',{name:'Collapse sidebar'}).click()
  await expect(page.getByRole('button',{name:'Expand sidebar'})).toHaveAttribute('aria-expanded','false')
  await page.getByRole('button',{name:'Expand sidebar'}).click()

  await page.keyboard.press('Control+k')
  const search = page.getByRole('combobox',{name:'Search pages and project records'})
  await expect(search).toBeFocused()
  await search.fill('List products')
  await expect(page.getByRole('option',{name:/GET \/products List products/})).toHaveAttribute('aria-selected','true')
  await search.press('Enter')
  await expect(page).toHaveURL(/\/explorer\?endpoint=/)
  await expect(page.getByRole('heading',{name:'API Explorer'})).toBeVisible()

  const bell = page.getByRole('button',{name:'Notifications',exact:true})
  await bell.click()
  const notifications = page.getByRole('dialog',{name:'Notifications'})
  await expect(notifications.getByRole('button',{name:/status_code mismatch/i})).toBeVisible()
  await notifications.getByRole('button',{name:'Mark all read'}).click()
  await expect(notifications.getByRole('button',{name:/status_code mismatch/i})).toHaveAttribute('data-unread','false')
  await notifications.getByRole('button',{name:'Close dialog'}).click()
  await bell.click()
  await expect(notifications.getByRole('button',{name:/status_code mismatch/i})).toHaveAttribute('data-unread','false')
  await notifications.getByRole('button',{name:/status_code mismatch/i}).click()
  await expect(page.getByRole('dialog',{name:'Finding details'})).toBeVisible()
  await page.getByRole('dialog',{name:'Finding details'}).getByRole('button',{name:'Close dialog'}).click()

  await page.getByRole('button',{name:'Project environment: Local'}).click()
  const settings = page.getByRole('dialog',{name:'Project environment'})
  await settings.getByRole('combobox',{name:'Environment',exact:true}).selectOption('staging')
  await settings.getByRole('button',{name:'Apply environment'}).click()
  await expect(page.getByRole('button',{name:'Project environment: Staging'})).toBeVisible()
  const updated = await page.request.get('/api/v1/projects/' + id, {headers})
  expect((await updated.json()).environment).toBe('staging')

  await page.setViewportSize({width: 390, height: 844})
  const menu = page.getByRole('button',{name:'Open menu'})
  await menu.click()
  const close = page.getByRole('button',{name:'Hide menu'})
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Shift+Tab')
  await expect(page.getByRole('button',{name:'Sign out'})).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()
  await expect(menu).toHaveAttribute('aria-expanded','false')
})

test('refreshes endpoint timings after new test executions', async ({ page }) => {
  const { id, headers } = await seedProject(page)
  await page.goto('/analytics')
  const observations = page.getByRole('row')
    .filter({ has: page.getByText('/products', { exact: true }) })
    .getByRole('cell').nth(1)
  await expect(observations).toHaveText('1')

  const response = await page.request.post('/api/v1/test-runs', { headers, data: { project_id: id } })
  await expect(response).toBeOK()
  const run = await response.json() as { id: string }
  await expect.poll(async () => {
    const result = await page.request.get('/api/v1/test-runs/' + run.id, { headers })
    return (await result.json()).status
  }).toBe('failed')

  await page.getByRole('button', { name: 'Refresh project metrics' }).click()
  await expect(observations).toHaveText('2')
})

test('allows viewers to inspect findings while preserving workspace permissions', async ({page}) => {
  const { workspaceId, headers } = await seedProject(page)
  const email = 'viewer-' + crypto.randomUUID() + '@example.com'
  const registration = await page.request.post('/api/v1/auth/register', {
    data: { name: 'Review only', email, password: crypto.randomUUID() },
  })
  await expect(registration).toBeOK()
  const identity = await registration.json()
  const invitation = await page.request.post('/api/v1/workspaces/'+workspaceId+'/invite', {
    headers, data: { email, role: 'viewer' },
  })
  await expect(invitation).toBeOK()
  await expect(await page.request.post('/api/v1/invitations/accept', {
    headers: { Authorization: 'Bearer '+identity.access_token },
    data: { token: (await invitation.json()).token },
  })).toBeOK()

  await page.goto('/runs')
  await expect(page.getByRole('heading',{name:'Test runs',exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'Run approved tests',exact:true})).toBeDisabled()
  await page.getByRole('navigation',{name:'Console navigation'}).getByRole('link',{name:'Bug reports',exact:true}).click()
  await page.getByRole('button',{name:/status_code mismatch/i}).click()
  const finding = page.getByRole('dialog',{name:'Finding details'})
  await expect(finding.getByText('Recorded evidence',{exact:true})).toBeVisible()
  await expect(finding.getByRole('button',{name:'Update status',exact:true})).toHaveCount(0)
})
