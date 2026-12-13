import { randomId } from '../lib/uuid'

/** Clock and key source for commands. Tests replace these; the screen does not. */
export const clock = {
  now() {
    return new Date()
  },
  key() {
    return randomId()
  },
}
