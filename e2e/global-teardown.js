import { copyFileSync, mkdirSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

function walk(dir, found) {
  let entries = []
  try {
    entries = readdirSync(dir)
  } catch {
    return
  }
  for (const name of entries) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) walk(path, found)
    else if (name === 'video.webm' && path.includes('walkthrough')) found.push(path)
  }
}

export default function globalTeardown() {
  const destDir = process.env.E2E_VIDEO_DIR
  if (!destDir) return
  const found = []
  walk(join(process.cwd(), 'test-results'), found)
  if (!found.length) return
  found.sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)
  mkdirSync(destDir, { recursive: true })
  const dest = join(destDir, 'phase-3a-operator-walkthrough.webm')
  copyFileSync(found[0], dest)
  console.log(`Walkthrough video: ${dest}`)
}
