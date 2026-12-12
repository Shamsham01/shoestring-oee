import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { ensureE2eShiftCalendar } from './lib/calendar.js'
import { manage } from './lib/stack.js'

const seed = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), 'seed.py'), 'utf8')

export default function globalSetup() {
  const password = process.env.E2E_PASSWORD
  if (!password) throw new Error('E2E_PASSWORD is not set')
  manage(['load_example_site'])
  const calendar = ensureE2eShiftCalendar()
  console.log('E2E_CALENDAR', calendar)
  for (const [username, role] of [
    ['e2e-sup', 'supervisor'],
    ['e2e-op', 'operator'],
    ['e2e-op2', 'operator'],
    ['e2e-admin', 'administrator'],
  ]) {
    manage(['create_user', username, '--role', role, '--password-env', 'E2E_PASSWORD'], {
      E2E_PASSWORD: password,
    })
  }
  const output = manage(['shell', '-c', seed])
  const line = output.split('\n').find((item) => item.startsWith('E2E_SEED '))
  if (!line) throw new Error(`Seed did not report:\n${output}`)
  console.log(line)
}
