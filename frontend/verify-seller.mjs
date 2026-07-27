/**
 * Browser verification for the seller flow.
 *
 * Drives two accounts against the running app: a buyer posts a request, a
 * seller finds it in the feed, bids, sees the bid tracked, and the buyer's
 * ranked results pick it up. US-021's UI is not complete without this passing.
 *
 * Usage: node verify-seller.mjs   (needs the API on :8000 and vite on :5173)
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE_URL ?? 'http://localhost:5173'
const SHOTS = process.env.SHOT_DIR ?? '/tmp/rewear-shots'
const EXECUTABLE = process.env.CHROMIUM_PATH ?? '/opt/pw-browsers/chromium'

const checks = []
function check(name, passed, detail = '') {
  checks.push({ name, passed, detail })
  console.log(`${passed ? '  PASS' : '  FAIL'}  ${name}${detail ? ` — ${detail}` : ''}`)
}

const browser = await chromium.launch({ executablePath: EXECUTABLE })
const consoleErrors = []

/** A signed-in page for a fresh account. Separate contexts = separate sessions. */
async function signUp(roles, name) {
  const context = await browser.newContext({ viewport: { width: 1000, height: 1100 } })
  const page = await context.newPage()
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(`${name}: ${message.text()}`)
  })
  page.on('pageerror', (error) => consoleErrors.push(`${name}: ${error}`))

  await page.goto(BASE, { waitUntil: 'networkidle' })
  await page.getByTestId('email').fill(`${name}${Date.now()}@example.com`)
  await page.getByTestId('display-name').fill(name)
  await page.getByTestId('password').fill('a good long password')
  if (roles.includes('seller')) await page.getByTestId('also-sell').check()
  await page.getByTestId('auth-submit').click()
  await page.getByTestId('current-user').waitFor({ timeout: 10000 })
  return { context, page }
}

const QUERY = 'Lululemon Align leggings, size 6, black, under $60'

try {
  // --- a buyer posts a request --------------------------------------------
  const buyer = await signUp(['buyer'], 'Wren')
  const buyerToken = await buyer.page.evaluate(() => localStorage.getItem('rewear.token'))
  const created = await buyer.page.evaluate(
    async ([token, query]) => {
      const response = await fetch('/api/requests', {
        method: 'POST',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` },
        body: JSON.stringify({ query }),
      })
      return response.json()
    },
    [buyerToken, QUERY],
  )
  check('buyer can post a request', Boolean(created.id), created.item?.title)

  // --- a seller finds it and bids -----------------------------------------
  const seller = await signUp(['buyer', 'seller'], 'Sasha')
  await seller.page.getByTestId('mode-sell').click()
  await seller.page.getByTestId('request-card').first().waitFor({ timeout: 10000 })

  const feedCount = await seller.page.getByTestId('request-card').count()
  check('open requests appear in the seller feed', feedCount >= 1, `${feedCount} requests`)

  // Target the request this run created. The API keeps state between runs, so
  // "the first card" is not necessarily ours.
  const card = seller.page.locator(`[data-request-id="${created.id}"]`)
  await card.waitFor({ timeout: 10000 })

  const feedText = await card.innerText()
  check('the request shows what the buyer wants', feedText.includes('lululemon'), feedText.split('\n')[0])
  check('bid count is shown', (await card.getByTestId('offer-count').count()) === 1,
    await card.getByTestId('offer-count').innerText())

  await seller.page.screenshot({ path: `${SHOTS}/5-seller-feed.png`, fullPage: true })

  await card.getByTestId('open-bid').click()
  await card.getByTestId('bid-form').waitFor({ timeout: 5000 })
  await card.getByTestId('bid-price').fill('30.00')
  await card.getByTestId('bid-shipping').fill('4.00')
  await card.getByTestId('bid-condition').selectOption('excellent')
  await card.getByTestId('bid-message').fill('Worn twice, no pilling.')

  const landedText = await card.getByTestId('bid-landed').innerText()
  check('the form shows what the buyer would pay all-in', landedText.includes('$34.00'), landedText)

  await seller.page.screenshot({ path: `${SHOTS}/6-bid-form.png` })
  await card.getByTestId('bid-submit').click()
  await card.getByTestId('already-bid').waitFor({ timeout: 10000 })
  check('the feed marks the request as already bid on', true,
    (await card.getByTestId('already-bid').innerText()).replace(/\n/g, ' '))

  // --- the seller's own bid list -------------------------------------------
  await seller.page.getByTestId('tab-bids').click()
  await seller.page.getByTestId('bid-row').first().waitFor({ timeout: 10000 })
  const bidText = await seller.page.getByTestId('bid-row').first().innerText()
  // Bids are newest-first, so ours is the first row.
  check('the bid appears in "my bids"', bidText.includes('$34.00'), bidText.replace(/\n/g, ' | ').slice(0, 80))
  check('the bid shows its status', (await seller.page.getByTestId('bid-status').first().innerText()) === 'pending')
  await seller.page.screenshot({ path: `${SHOTS}/7-my-bids.png`, fullPage: true })

  // --- the bid reaches the buyer's ranked results --------------------------
  const sourced = await buyer.page.evaluate(
    async ([token, item]) => {
      const response = await fetch('/api/sourcing/search', {
        method: 'POST',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` },
        body: JSON.stringify({
          items: [item],
          connectors: ['mock', 'seller_offers'],
          limit: 5,
        }),
      })
      return response.json()
    },
    [buyerToken, created.item],
  )
  const best = sourced.items[0].results[0]
  check(
    "the seller's bid wins the buyer's ranked results",
    best.listing.connector === 'seller_offers',
    `${best.listing.connector} at $${(best.landed_cost.amount_cents / 100).toFixed(2)}`,
  )

  // --- the buyer accepts, and the seller sees it ---------------------------
  const offerId = sourced.items[0].results[0].listing.external_id
  const accepted = await buyer.page.evaluate(
    async ([token, id]) => {
      const response = await fetch(`/api/offers/${id}/accept`, {
        method: 'POST',
        headers: { authorization: `Bearer ${token}` },
      })
      return response.json()
    },
    [buyerToken, offerId],
  )
  check('the buyer can accept the bid', accepted.status === 'accepted', accepted.status)

  await seller.page.reload({ waitUntil: 'networkidle' })
  await seller.page.getByTestId('mode-sell').click()
  await seller.page.getByTestId('tab-bids').click()
  await seller.page.getByTestId('bid-row').first().waitFor({ timeout: 10000 })
  const finalStatus = await seller.page.getByTestId('bid-status').first().innerText()
  check('the seller sees the accepted outcome', finalStatus === 'accepted', finalStatus)
  await seller.page.screenshot({ path: `${SHOTS}/8-accepted.png`, fullPage: true })

  // --- a buyer-only account never sees the seller desk ---------------------
  const buyerModeToggle = await buyer.page.getByTestId('mode-sell').count()
  check('a buyer-only account has no sell mode', buyerModeToggle === 0)

  check('no console errors', consoleErrors.length === 0, consoleErrors.slice(0, 2).join(' / '))
} finally {
  await browser.close()
}

const failed = checks.filter((entry) => !entry.passed)
console.log(`\n${checks.length - failed.length}/${checks.length} checks passed`)
console.log(`screenshots in ${SHOTS}`)
process.exit(failed.length === 0 ? 0 : 1)
