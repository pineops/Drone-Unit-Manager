import { test, expect } from '@playwright/test'
import { mailCount, waitForCode } from './helpers/mail.js'
import { e2eEmail } from './helpers/seed.js'

// Signals that the app is authenticated and showing the dashboard: the sidebar
// Dashboard link is present and the hero greeting h2 is visible. There is no
// literal "Dashboard" heading. The greeting lives in DashboardPage, which is
// gated behind a dozen parallel data fetches, so it can take several seconds to
// paint; use a generous timeout (matching the harness elsewhere).
// Sign in through the page: the password, then the code the mail sink received.
async function signIn(page, username, password) {
  const before = mailCount(e2eEmail(username))
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign In' }).click()
  const code = page.getByLabel('Sign-in code')
  await expect(code).toBeFocused({ timeout: 15_000 })
  await code.fill(await waitForCode(e2eEmail(username), before))
  await page.getByRole('button', { name: 'Verify Code' }).click()
}

async function expectAuthenticated(page) {
  await expect(page.getByRole('link', { name: 'Dashboard', exact: true })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('heading', { name: /Good (morning|afternoon|evening),/ })).toBeVisible({ timeout: 15_000 })
}

test.describe('auth + role gating', () => {
  test.describe('anonymous', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('login as admin asks for the emailed code, then lands authenticated', async ({ page }) => {
      await signIn(page, 'e2eadmin', 'E2eAdminPass1')
      await expect(page).not.toHaveURL(/\/login/, { timeout: 15_000 })
      await expectAuthenticated(page)
    })

    test('a wrong code is refused in words and keeps the code step', async ({ page }) => {
      await page.goto('/login')
      await page.getByLabel('Username').fill('e2eadmin')
      await page.getByLabel('Password', { exact: true }).fill('E2eAdminPass1')
      await page.getByRole('button', { name: 'Sign In' }).click()
      await expect(page.getByRole('status')).toContainText('We emailed a 6-digit code', { timeout: 15_000 })
      await page.getByLabel('Sign-in code').fill('000000')
      await page.getByRole('button', { name: 'Verify Code' }).click()
      await expect(page.getByRole('alert')).toContainText(/not right|Too many/, { timeout: 15_000 })
      await expect(page.getByLabel('Sign-in code')).toBeVisible()
      const cookies = await page.context().cookies()
      expect(cookies.find(c => c.name === 'dum_session_5173')).toBeUndefined()
    })

    test('bad credentials show an inline error and stay on /login', async ({ page }) => {
      await page.goto('/login')
      await page.getByLabel('Username').fill('e2eadmin')
      await page.getByLabel('Password', { exact: true }).fill('definitely-wrong-password')
      await page.getByRole('button', { name: 'Sign In' }).click()

      // A bad login is a credentials error, not a session expiry: the client
      // exempts /auth/login from the global 401 handler, so LoginPage shows the
      // real backend detail inline instead of clearing storage and redirecting.
      await expect(page.getByText(/invalid credentials/i)).toBeVisible({ timeout: 15_000 })
      await expect(page).toHaveURL(/\/login/, { timeout: 15_000 })
      await expect(page.getByRole('button', { name: 'Sign In' })).toBeVisible()
      const cookies = await page.context().cookies()
      expect(cookies.find(c => c.name === 'dum_session_5173')).toBeUndefined()
    })
  })

  test.describe('own account', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('logout ends the session and returns to login', async ({ page }) => {
      // Its own account, so nothing here can touch the shared admin sign-in.
      await signIn(page, 'e2elogout', 'E2eLogoutPass1')
      await expectAuthenticated(page)

      // Real control: the sidebar user section has a button aria-label="Log out".
      await page.getByRole('button', { name: 'Log out' }).click()

      // Route guard redirects unauthenticated users to /login.
      await expect(page).toHaveURL(/\/login/, { timeout: 15_000 })
      await expect(page.getByRole('button', { name: 'Sign In' })).toBeVisible()

      // The session cookie is gone, the page keeps no credential, and the
      // app does not let the browser back in.
      const cookies = await page.context().cookies()
      expect(cookies.find(c => c.name === 'dum_session_5173')).toBeUndefined()
      expect(await page.evaluate(() => localStorage.getItem('token'))).toBeNull()
      await page.goto('/')
      await expect(page).toHaveURL(/\/login/, { timeout: 15_000 })
    })
  })

  test('the session is an HttpOnly cookie, not a stored token', async ({ page }) => {
    await page.goto('/')
    await expectAuthenticated(page)
    const session = (await page.context().cookies()).find(c => c.name === 'dum_session_5173')
    expect(session).toBeTruthy()
    expect(session.httpOnly).toBe(true)
    expect(session.sameSite).toBe('Lax')
    expect(await page.evaluate(() => document.cookie)).not.toContain('dum_session')
    expect(await page.evaluate(() => localStorage.getItem('token'))).toBeNull()
  })

  test('settings lists this device among the signed-in devices', async ({ page }) => {
    await page.goto('/settings')
    const card = page.locator('section', { has: page.getByRole('heading', { name: 'Signed-in Devices' }) })
    await expect(card.getByText('This device')).toBeVisible({ timeout: 15_000 })
  })

  test('admin sees the Audit Log nav item', async ({ page }) => {
    // Default admin storageState.
    await page.goto('/')
    await expectAuthenticated(page)
    await expect(page.getByRole('link', { name: 'Audit Log', exact: true })).toBeVisible()
  })

  test.describe('as pilot', () => {
    test.use({ storageState: 'e2e/.auth/pilot.json' })

    test('pilot does not see the admin-only Audit Log nav item', async ({ page }) => {
      await page.goto('/')
      // Pilot is genuinely logged in: normal nav links are visible. (Pilots has
      // no badge, unlike Flights whose accessible name becomes "Flights N" when
      // the review badge is present.)
      await expect(page.getByRole('link', { name: 'Dashboard', exact: true })).toBeVisible({ timeout: 15_000 })
      await expect(page.getByRole('link', { name: 'Pilots', exact: true })).toBeVisible()
      // Audit Log is admin-only and must be absent.
      await expect(page.getByRole('link', { name: 'Audit Log', exact: true })).toHaveCount(0)
    })
  })
})
