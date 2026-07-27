/**
 * Browser verification for the buyer flow.
 *
 * Drives a real Chromium against the running app: register, import a wishlist,
 * and confirm the results view renders landed cost, savings, seller trust, and
 * the ranking reasons. US-020 is not complete without this passing.
 *
 * Usage: node verify.mjs   (needs the API on :8000 and vite on :5173)
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE_URL ?? 'http://localhost:5173'
const SHOTS = process.env.SHOT_DIR ?? '/tmp/rewear-shots'
// This environment ships a pinned Chromium that may not match the npm
// package's expected build, so point at it explicitly rather than downloading.
const EXECUTABLE = process.env.CHROMIUM_PATH ?? '/opt/pw-browsers/chromium'
const CSV_PATH = process.env.CSV_PATH ?? new URL('./fixtures/wishlist.csv', import.meta.url).pathname

const checks = []
function check(name, passed, detail = '') {
  checks.push({ name, passed, detail })
  console.log(`${passed ? '  PASS' : '  FAIL'}  ${name}${detail ? ` — ${detail}` : ''}`)
}

// The partial-failure assertion needs a connector that is configured but
// cannot serve results. Check that up front and say so, rather than timing out
// on a banner that was never going to appear.
const health = await (await fetch(`${BASE}/health`)).json()
if (!health.active_connectors?.includes('poshmark')) {
  console.error(
    'This script asserts the partial-failure banner, which needs a connector that\n' +
      'is configured but unimplemented. Start the API with:\n\n' +
      '  ENABLED_CONNECTORS="mock,seller_offers,poshmark" \\\n' +
      '  POSHMARK_PARTNER_TOKEN="dummy" uvicorn src.main:app\n',
  )
  process.exit(1)
}

const browser = await chromium.launch({ executablePath: EXECUTABLE })
const page = await browser.newPage({ viewport: { width: 1000, height: 1100 } })

const consoleErrors = []
page.on('console', (message) => {
  if (message.type() === 'error') consoleErrors.push(message.text())
})
page.on('pageerror', (error) => consoleErrors.push(String(error)))

try {
  // --- sign up -------------------------------------------------------------
  await page.goto(BASE, { waitUntil: 'networkidle' })
  await page.screenshot({ path: `${SHOTS}/1-signup.png` })
  check('auth screen renders', await page.getByTestId('auth-submit').isVisible())

  const email = `buyer${Date.now()}@example.com`
  await page.getByTestId('email').fill(email)
  await page.getByTestId('display-name').fill('Wren')
  await page.getByTestId('password').fill('a good long password')
  await page.getByTestId('also-sell').check()
  await page.getByTestId('auth-submit').click()

  await page.getByTestId('current-user').waitFor({ timeout: 10000 })
  check('registration signs the user in', true, await page.getByTestId('current-user').innerText())

  // --- import + source -----------------------------------------------------
  await page.getByTestId('paste-input').fill(
    [
      'Lululemon Align leggings, size 6, black, under $60',
      'Dr Martens 1460 boots size 8 black',
      'https://poshmark.com/listing/Patagonia-Better-Sweater-Fleece-Medium-Grey-5f3a1b2c3d4e5f6a7b8c9d0e',
      'https://www.mercari.com/us/item/m12345678/',
    ].join('\n'),
  )
  await page.screenshot({ path: `${SHOTS}/2-import.png` })

  await page.getByTestId('submit').click()
  await page.getByTestId('item-results').first().waitFor({ timeout: 20000 })

  const itemCount = await page.getByTestId('item-results').count()
  check('every parsed item gets a results section', itemCount === 3, `${itemCount} sections`)

  const cardCount = await page.getByTestId('result-card').count()
  check('ranked results render', cardCount > 0, `${cardCount} cards`)

  // --- the details the story requires --------------------------------------
  const firstCard = page.getByTestId('result-card').first()
  const landed = await firstCard.getByTestId('landed-cost').innerText()
  check('landed cost is shown', /^\$\d/.test(landed), landed)

  const reasons = await firstCard.getByTestId('reasons').innerText()
  check('ranking explanation is visible', reasons.length > 0, reasons.replace(/\n/g, ' | '))

  const scoreLabels = await firstCard.innerText()
  check(
    'score breakdown is shown',
    ['Match', 'Price', 'Seller'].every((label) => scoreLabels.includes(label)),
  )

  const skipped = await page.getByTestId('skipped').count()
  check('title-less link is reported as skipped', skipped === 1)

  // A connector that is configured but cannot serve results must degrade the
  // result set and say so, not fail the whole search.
  const banner = page.getByTestId('connector-errors').first()
  await banner.waitFor({ timeout: 10000 })
  check(
    'partial connector failure is reported in the UI',
    (await page.getByTestId('connector-errors').count()) > 0,
    (await banner.innerText()).replace(/\n/g, ' | ').slice(0, 90),
  )
  check(
    'results still render despite the failed connector',
    (await page.getByTestId('result-card').count()) > 0,
  )

  await page.screenshot({ path: `${SHOTS}/3-results.png`, fullPage: true })

  // --- savings, which need a source price -----------------------------------
  // Pasted text has no price to beat; a CSV export does, so savings only
  // become meaningful on that path.
  await page.getByTestId('tab-csv').click()
  await page.getByTestId('csv-input').setInputFiles(CSV_PATH)
  await page.getByTestId('submit').click()
  await page.getByTestId('item-results').first().waitFor({ timeout: 20000 })

  const savingsCount = await page.getByTestId('savings').count()
  check(
    'savings against the listed price are shown',
    savingsCount > 0,
    savingsCount > 0 ? await page.getByTestId('savings').first().innerText() : 'none rendered',
  )

  const total = await page.getByTestId('total-savings').count()
  check('total savings are summarized', total === 1,
    total === 1 ? await page.getByTestId('total-savings').innerText() : '')

  await page.screenshot({ path: `${SHOTS}/4-savings.png`, fullPage: true })

  // --- session persistence -------------------------------------------------
  await page.reload({ waitUntil: 'networkidle' })
  await page.getByTestId('current-user').waitFor({ timeout: 10000 })
  check('session survives a reload', true)

  // --- sign out ------------------------------------------------------------
  await page.getByTestId('sign-out').click()
  await page.getByTestId('auth-submit').waitFor({ timeout: 10000 })
  check('sign out returns to the auth screen', true)

  check('no console errors', consoleErrors.length === 0, consoleErrors.slice(0, 2).join(' / '))
} finally {
  await browser.close()
}

const failed = checks.filter((entry) => !entry.passed)
console.log(`\n${checks.length - failed.length}/${checks.length} checks passed`)
console.log(`screenshots in ${SHOTS}`)
process.exit(failed.length === 0 ? 0 : 1)
