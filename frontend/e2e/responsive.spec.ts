import { expect, test, type Page } from '@playwright/test'

const consolePages = [
  { link: 'Overview', title: 'Project overview', ready: 'Execution activity' },
  { link: 'Projects', title: 'Projects' },
  { link: 'API Explorer', title: 'API Explorer', ready: 'Operation contract' },
  { link: 'Playground', title: 'API Playground', ready: 'Request' },
  { link: 'AI generation', title: 'Generate tests', ready: 'Generation setup' },
  { link: 'Test cases', title: 'Test cases', ready: 'Checks' },
  { link: 'Test suites', title: 'Test suites', ready: 'Saved suites' },
  { link: 'Test runs', title: 'Test runs', ready: 'Execution history' },
  { link: 'Bug reports', title: 'Bug reports', ready: 'Findings' },
  { link: 'Repository', title: 'Repository intelligence', ready: 'Source files' },
  { link: 'Workflows', title: 'Workflows', ready: 'Workflow canvas' },
  { link: 'AI assistant', title: 'AI assistant', ready: 'Project conversation' },
  { link: 'Analytics', title: 'Analytics', ready: 'Endpoint insights' },
  { link: 'Integrations', title: 'Integrations', ready: 'Model provider' },
  { link: 'Settings', title: 'Settings', ready: 'Profile' },
] as const

const viewports = [
  { label: 'desktop', width: 1440, height: 900, mobile: false },
  { label: 'mobile', width: 390, height: 844, mobile: true },
] as const

function heading(page: Page, name: string, level?: number) {
  return page.getByRole('main').getByRole('heading', { name, exact: true, level })
}

async function expectFitsViewport(page: Page, context: string) {
  await expect.poll(
    () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
    { message: context + ' should keep overflow within its own scroll containers' },
  ).toBeLessThanOrEqual(1)
}

async function navigate(page: Page, link: string, mobile: boolean) {
  const menu = page.getByRole('button', { name: 'Open menu', exact: true })
  if (mobile) await menu.click()
  const sidebar = link === 'Settings'
    ? page.getByRole('contentinfo')
    : page.getByRole('navigation', { name: 'Console navigation' })
  await sidebar.getByRole('link', { name: link, exact: true }).click()
  if (mobile) await expect(menu).toHaveAttribute('aria-expanded', 'false')
}

async function createProject(page: Page) {
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(heading(page, 'Sign in to SentriQ')).toBeVisible()
  await expectFitsViewport(page, 'Sign-in screen')
  await page.getByRole('button', { name: 'Create an account', exact: true }).click()
  await expect(heading(page, 'Create your account')).toBeVisible()
  await expectFitsViewport(page, 'Registration screen')

  const id = crypto.randomUUID()
  await page.getByLabel('Full name').fill('Responsive operator')
  await page.getByLabel('Email address').fill('responsive-' + id + '@example.com')
  await page.getByLabel('Password', { exact: true }).fill('responsive-' + id + '-A1!')
  const accountResponse = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/v1/auth/register' && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Create account', exact: true }).click()
  const account = await accountResponse
  expect(account.ok(), 'The account must be registered by the live backend').toBeTruthy()
  const { access_token: token } = await account.json() as { access_token: string }

  await expect(heading(page, 'Create your workspace', 1)).toBeVisible()
  await expectFitsViewport(page, 'Workspace onboarding')
  await page.getByRole('button', { name: 'Create workspace', exact: true }).click()
  await page.getByRole('dialog').getByLabel('Name', { exact: true }).fill('Responsive workspace')
  await page.getByRole('dialog').getByRole('button', { name: 'Create workspace', exact: true }).click()
  await expect(heading(page, 'Add your first project', 1)).toBeVisible()
  await expectFitsViewport(page, 'Project onboarding')
  await page.getByRole('button', { name: 'Create project', exact: true }).click()
  await page.getByRole('dialog').getByLabel('Name', { exact: true }).fill('Catalog contracts')
  await page.getByRole('dialog').getByRole('button', { name: 'Create project', exact: true }).click()
  await expect(heading(page, 'Project overview', 1)).toBeVisible()
  const project = await page.getByRole('combobox', { name: 'Active project' }).inputValue()
  expect(project).toBeTruthy()
  return { project, token }
}

async function seedRun(page: Page, projectId: string, token: string) {
  const headers = { Authorization: 'Bearer ' + token }
  const draftResponse = await page.request.post('/api/v1/tests/generate', {
    headers, data: { project_id: projectId },
  })
  await expect(draftResponse).toBeOK()
  const drafts = await draftResponse.json() as { id: string }[]
  expect(drafts.length).toBeGreaterThan(0)
  for (const draft of drafts) {
    await expect(await page.request.post('/api/v1/tests/' + draft.id + '/approve', { headers })).toBeOK()
  }
  const suite = await page.request.post('/api/v1/test-suites', {
    headers, data: { project_id: projectId, name: 'Catalog regressions', test_ids: drafts.map(draft => draft.id) },
  })
  await expect(suite).toBeOK()
  const run = await page.request.post('/api/v1/test-runs', {
    headers, data: { project_id: projectId, test_ids: drafts.map(draft => draft.id) },
  })
  await expect(run).toBeOK()
  const { id } = await run.json() as { id: string }
  await expect.poll(async () => {
    const response = await page.request.get('/api/v1/test-runs/' + id, { headers })
    await expect(response).toBeOK()
    return (await response.json() as { status: string }).status
  }).toBe('failed')
  return id
}

for (const viewport of viewports) {
  test('renders all SentriQ pages on ' + viewport.label, async ({ page }, testInfo) => {
    test.setTimeout(90_000)
    const pageErrors: string[] = []
    page.on('pageerror', error => pageErrors.push(error.message))
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    await page.goto('/')
    await expect(page.getByRole('main').getByRole('heading', { level: 1, name: /Know what broke/ })).toBeVisible()
    await expectFitsViewport(page, 'Landing page')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    if (viewport.mobile) {
      await page.getByRole('button', { name: 'Toggle theme' }).click()
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    }
    const landing = testInfo.outputPath('sentriq-landing.png')
    await page.screenshot({ path: landing })
    await testInfo.attach('SentriQ landing', { path: landing, contentType: 'image/png' })

    const { project, token } = await createProject(page)
    await navigate(page, 'API Explorer', viewport.mobile)
    await page.getByRole('button', { name: 'Import specification', exact: true }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Import demo contract', exact: true }).click()
    await expect(page.getByRole('button', { name: 'GET /products List products', exact: true })).toBeVisible()
    const run = await seedRun(page, project, token)

    for (const route of consolePages) {
      await test.step(route.title, async () => {
        await navigate(page, route.link, viewport.mobile)
        await expect(heading(page, route.title, 1)).toBeVisible()
        if ('ready' in route) await expect(heading(page, route.ready)).toBeVisible()
        else await expect(page.getByRole('main').getByRole('button', { name: 'Catalog contracts', exact: true })).toBeVisible()
        await expectFitsViewport(page, route.title)
        if (route.link === 'Overview') {
          const dashboard = testInfo.outputPath('sentriq-dashboard.png')
          await page.screenshot({ path: dashboard })
          await testInfo.attach('SentriQ dashboard', { path: dashboard, contentType: 'image/png' })
        }
      })
    }

    await navigate(page, 'Test runs', viewport.mobile)
    await page.getByRole('main').getByRole('link', { name: 'Run ' + run.slice(0, 8), exact: true }).click()
    await expect(heading(page, 'Endpoint results')).toBeVisible()
    await expect(page.getByText('2 failed', { exact: true })).toBeVisible()
    await expectFitsViewport(page, 'Run detail')

    if (!viewport.mobile) {
      await navigate(page, 'Playground', false)
      const divider = page.getByRole('separator', { name: 'Resize request and response panels' })
      const before = Number(await divider.getAttribute('aria-valuenow'))
      await divider.focus()
      await divider.press('ArrowRight')
      await expect(divider).toHaveAttribute('aria-valuenow', String(before + 3))
      await page.getByRole('button', { name: 'Collapse sidebar' }).click()
      await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
    }
    await page.getByRole('button', { name: 'Toggle theme' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', viewport.mobile ? 'dark' : 'light')
    await expectFitsViewport(page, 'Alternate theme')
    expect(pageErrors).toEqual([])
  })
}
