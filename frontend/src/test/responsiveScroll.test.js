import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')

function readCss(relativePath) {
  return readFileSync(join(root, relativePath), 'utf8')
}

const DESKTOP_FIT = '@media (min-width: 1100px) and (min-height: 700px)'
const SCROLLABLE = '@media (max-width: 1099px), (max-height: 699px)'

function mediaBlocks(css, mediaQuery) {
  const blocks = []
  let index = 0
  while (index < css.length) {
    const start = css.indexOf(mediaQuery, index)
    if (start < 0) break
    const brace = css.indexOf('{', start)
    if (brace < 0) break
    let depth = 1
    let pos = brace + 1
    while (pos < css.length && depth > 0) {
      if (css[pos] === '{') depth += 1
      if (css[pos] === '}') depth -= 1
      pos += 1
    }
    blocks.push(css.slice(start, pos))
    index = pos
  }
  return blocks
}

describe('operator responsive scroll CSS', () => {
  const shellCss = readCss('styles/shell.css')
  const workstationCss = readCss('components/operator/workstation-shell.css')
  const slideCss = readCss('components/operator/slide-viewport.css')
  const cockpitCss = readCss('operator/operator-cockpit.css')

  it('locks single-screen overflow only on wide, tall desktop viewports', () => {
    const workstationFit = mediaBlocks(workstationCss, DESKTOP_FIT).join('\n')
    expect(workstationFit).toMatch(/body:has\(\.operator\.operator-anchored\)[\s\S]*overflow:\s*hidden/)
    expect(workstationFit).not.toMatch(/@media \(min-width:\s*1024px\)/)

    const shellFit = mediaBlocks(shellCss, DESKTOP_FIT).join('\n')
    expect(shellFit).toMatch(/\.ss-main:has\(> \.operator\.operator-anchored\)[\s\S]*overflow:\s*hidden/)
    expect(shellFit).toMatch(/screen-fit:not\(\.ov-page\):not\(\.home-shell\)/)
    expect(shellFit).not.toMatch(/\.ss-main:has\(> \.screen-fit\) \{[\s\S]*overflow:\s*hidden/)
  })

  it('lets dashboard and home overview grow vertically so ss-main can scroll', () => {
    const workstationFit = mediaBlocks(workstationCss, DESKTOP_FIT).join('\n')
    expect(workstationFit).toMatch(/\.ov-page\.screen-fit[\s\S]*flex:\s*none/)
    expect(workstationFit).toMatch(/\.ov-page\.screen-fit \.ov-fit-body[\s\S]*flex:\s*none/)
    expect(workstationFit).toMatch(/\.ov-fit-body[\s\S]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
    expect(workstationFit).not.toMatch(/1\.15fr/)
    expect(workstationFit).toMatch(/\.home-shell\.screen-fit[\s\S]*flex:\s*none/)
  })

  it('allows vertical page scroll on tablet, mobile, and short desktop windows', () => {
    const workstationScroll = mediaBlocks(workstationCss, SCROLLABLE).join('\n')
    expect(workstationScroll).toMatch(/html:has\(\.operator\.operator-anchored\)[\s\S]*overflow-y:\s*auto/)
    expect(workstationScroll).toMatch(/overflow-y:\s*visible/)
    expect(workstationScroll).toMatch(/-webkit-overflow-scrolling:\s*touch/)

    const shellScroll = mediaBlocks(shellCss, SCROLLABLE).join('\n')
    expect(shellScroll).toMatch(/\.ss-main:has\(> \.operator\.operator-anchored\)[\s\S]*overflow-y:\s*visible/)

    const slideScroll = mediaBlocks(slideCss, SCROLLABLE).join('\n')
    expect(slideScroll).toMatch(/\.slide-viewport[\s\S]*overflow:\s*visible/)
    expect(slideScroll).toMatch(/\.slide-panel[\s\S]*overflow:\s*visible/)
    expect(slideScroll).not.toMatch(/height:\s*70vh/)

    const cockpitScroll = mediaBlocks(cockpitCss, SCROLLABLE).join('\n')
    expect(cockpitScroll).toMatch(/\.op-cockpit[\s\S]*overflow:\s*visible/)
    expect(cockpitScroll).toMatch(/min-block-size:\s*44px/)
  })

  it('keeps the four workstation KPI cards in a row down to 900px', () => {
    expect(workstationCss).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/)
    const shortOrNarrow = mediaBlocks(workstationCss, SCROLLABLE).join('\n')
    expect(shortOrNarrow).not.toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*1fr/)
    const twoUp = mediaBlocks(workstationCss, '@media (max-width: 899px)').join('\n')
    expect(twoUp).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/)
    const stacked = mediaBlocks(workstationCss, '@media (max-width: 559px)').join('\n')
    expect(stacked).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
    expect(workstationCss).not.toMatch(/@media \(max-width:\s*719px\)/)
  })
})