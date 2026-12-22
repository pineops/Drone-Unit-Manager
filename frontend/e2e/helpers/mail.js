import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

// Where start-backend.mjs's mail sink writes each message the app sends.
const MAIL_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '.e2e-data', 'mail')
// The sink's address, for the app's mail settings (global-setup).
export const SMTP_SINK = { host: '127.0.0.1', port: '2525' }

function messagesTo(address) {
  if (!existsSync(MAIL_DIR)) return []
  const wanted = address.toLowerCase()
  return readdirSync(MAIL_DIR).sort().map(name => readFileSync(path.join(MAIL_DIR, name), 'utf8'))
    .filter(text => text.split('\r\n').some(line => line.toLowerCase() === `to: ${wanted}`))
}

/** Wait for the newest message to `address` matching `pattern`, newer than
 *  `after` messages, and return the first group of the match. */
export async function waitForMail(address, pattern, { after = 0, timeout = 15_000 } = {}) {
  const until = Date.now() + timeout
  while (Date.now() < until) {
    const messages = messagesTo(address).slice(after)
    for (const text of messages.reverse()) {
      const found = text.match(pattern)
      if (found) return found[1]
    }
    await new Promise(resolve => setTimeout(resolve, 200))
  }
  throw new Error(`no mail to ${address} matching ${pattern}`)
}

/** How many messages went to `address` so far. */
export function mailCount(address) {
  return messagesTo(address).length
}

/** The newest sign-in code sent to `address` after the first `after` messages. */
export function waitForCode(address, after = 0) {
  return waitForMail(address, /sign-in code is (\d{6})/, { after })
}
