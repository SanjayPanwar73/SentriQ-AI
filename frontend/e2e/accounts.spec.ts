import { expect, test } from '@playwright/test'

test('opens profile and session settings before creating a workspace', async ({page}) => {
  const registration = await page.request.post('/api/v1/auth/register', {
    data: { name: 'New operator', email: 'settings-' + crypto.randomUUID() + '@example.com', password: crypto.randomUUID() },
  })
  expect(registration.status()).toBe(201)

  await page.goto('/')
  await expect(page.getByRole('heading', {name:'Create your workspace'})).toBeVisible()
  await page.getByRole('link', {name:'Settings',exact:true}).click()
  await expect(page.getByRole('heading', {name:'Profile',exact:true})).toBeVisible()

  const alertEmails = page.getByRole('checkbox', {name:'Email me about failed test runs and new bug reports'})
  await expect(alertEmails).not.toBeChecked()
  await alertEmails.check()
  await page.getByLabel('Display name').fill('Updated operator')
  await page.getByRole('button', {name:'Save profile'}).click()
  await expect(page.getByText('Profile saved.')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Display name')).toHaveValue('Updated operator')
  await expect(alertEmails).toBeChecked()

  await page.getByRole('button', {name:'Security',exact:true}).click()
  await expect(page.getByRole('heading', {name:'Active sessions'})).toBeVisible()
  await expect(page.getByRole('button', {name:'Revoke session'})).toBeVisible()
  await expect(page.getByRole('heading', {name:'Workspace audit log'})).toHaveCount(0)

  await page.getByRole('button', {name:'Team',exact:true}).click()
  await expect(page.getByRole('heading', {name:'Join a workspace'})).toBeVisible()
})
