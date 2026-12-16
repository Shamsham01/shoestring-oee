import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')

function readCss(relativePath) {
  return readFileSync(join(root, relativePath), 'utf8')
}

// The operator cockpit fits one screen from 560px of viewport height, so a laptop
// at 100% zoom keeps the side-by-side layout. Full pages of cards (dashboard, home)
// still need 700px before they stop growing and scrolling.
const OPERATOR_FIT = '@media (min-width: 1100px) and (min-height: 560px)'
const PAGE_FIT = '@media (min-width: 1100px) and (min-height: 700px)'
const OPERATOR_SCROLL = '@media (max-width: 1099px), (max-height: 559px)'
const PAGE_SCROLL = '@media (max-width: 1099px), (max-height: 699px)'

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

  it('locks single-screen overflow only on wide desktop viewports', () => {
    const workstationFit = mediaBlocks(workstationCss, OPERATOR_FIT).join('\n')
    expect(workstationFit).toMatch(/body:has\(\.operator\.operator-anchored\)[\s\S]*overflow:\s*hidden/)
    expect(workstationFit).not.toMatch(/@media \(min-width:\s*1024px\)/)

    const shellFit = mediaBlocks(shellCss, OPERATOR_FIT).join('\n')
    expect(shellFit).toMatch(/\.ss-main:has\(> \.operator\.operator-anchored\)[\s\S]*overflow:\s*hidden/)

    const shellPageFit = mediaBlocks(shellCss, PAGE_FIT).join('\n')
    expect(shellPageFit).toMatch(/screen-fit:not\(\.ov-page\):not\(\.home-shell\)/)
    expect(shellPageFit).not.toMatch(/\.ss-main:has\(> \.screen-fit\) \{[\s\S]*overflow:\s*hidden/)
  })

  it('sizes the slide viewport to the stage so the cockpit shrinks instead of overflowing', () => {
    const workstationFit = mediaBlocks(workstationCss, OPERATOR_FIT).join('\n')
    // A definite row on the stage is what bounds the viewport; without it the
    // track and panel grow to content height and the footer falls below the fold.
    expect(workstationFit).toMatch(/\.op-ws-stage\s*\{[^}]*grid-template-rows:\s*minmax\(0,\s*1fr\)/)
    expect(workstationFit).toMatch(
      /\.op-ws-stage \.slide-viewport,[\s\S]*?\.op-ws-stage \.op-slide-fill\s*\{[^}]*height:\s*100%[^}]*min-height:\s*0/,
    )

    const cockpitFit = mediaBlocks(cockpitCss, OPERATOR_FIT).join('\n')
    expect(cockpitFit).toMatch(/\.op-cockpit-body\s*\{[^}]*grid-template-rows:\s*minmax\(0,\s*1fr\)/)
    expect(cockpitFit).toMatch(/\.op-cockpit-body\s*\{[^}]*overflow:\s*hidden/)
  })

  it('lets dashboard and home overview grow vertically so ss-main can scroll', () => {
    const workstationFit = mediaBlocks(workstationCss, PAGE_FIT).join('\n')
    expect(workstationFit).toMatch(/\.ov-page\.screen-fit[\s\S]*flex:\s*none/)
    expect(workstationFit).toMatch(/\.ov-page\.screen-fit \.ov-fit-body[\s\S]*flex:\s*none/)
    expect(workstationFit).toMatch(/\.ov-fit-body[\s\S]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
    expect(workstationFit).not.toMatch(/1\.15fr/)
    expect(workstationFit).toMatch(/\.home-shell\.screen-fit[\s\S]*flex:\s*none/)
  })

  it('keeps the taller dashboard and home breakpoint at 700px', () => {
    expect(mediaBlocks(readCss('dashboard/overview.css'), PAGE_SCROLL).length).toBeGreaterThan(0)
    expect(mediaBlocks(readCss('dashboard/overview.css'), '@media (max-width: 1099px), (max-height: 559px)')).toHaveLength(0)
  })

  it('allows vertical page scroll on tablet, mobile, and short desktop windows', () => {
    const workstationScroll = mediaBlocks(workstationCss, OPERATOR_SCROLL).join('\n')
    expect(workstationScroll).toMatch(/html:has\(\.operator\.operator-anchored\)[\s\S]*overflow-y:\s*auto/)
    expect(workstationScroll).toMatch(/overflow-y:\s*visible/)
    expect(workstationScroll).toMatch(/-webkit-overflow-scrolling:\s*touch/)

    const shellScroll = mediaBlocks(shellCss, OPERATOR_SCROLL).join('\n')
    expect(shellScroll).toMatch(/\.ss-main:has\(> \.operator\.operator-anchored\)[\s\S]*overflow-y:\s*visible/)

    const slideScroll = mediaBlocks(slideCss, OPERATOR_SCROLL).join('\n')
    expect(slideScroll).toMatch(/\.slide-viewport[\s\S]*overflow:\s*visible/)
    expect(slideScroll).toMatch(/\.slide-panel[\s\S]*overflow:\s*visible/)
    expect(slideScroll).not.toMatch(/height:\s*70vh/)

    const cockpitScroll = mediaBlocks(cockpitCss, OPERATOR_SCROLL).join('\n')
    expect(cockpitScroll).toMatch(/\.op-cockpit[\s\S]*overflow:\s*visible/)
    expect(cockpitScroll).toMatch(/min-block-size:\s*44px/)
  })

  it('keeps phones and portrait tablets stacked', () => {
    // Stacking is decided by width, so a narrow-but-tall portrait tablet stays
    // stacked even though it clears the new 560px height threshold.
    const fitQueries = [...cockpitCss.matchAll(/@media \(min-width: 1100px\) and \(min-height: (\d+)px\)/g)]
    expect(fitQueries.every((match) => Number(match[1]) >= 560)).toBe(true)
    const stacked = mediaBlocks(workstationCss, OPERATOR_SCROLL).join('\n')
    expect(stacked).toMatch(/\.op-ws-stage\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
    expect(stacked).toMatch(/\.op-ws-stage\s*\{[^}]*flex-direction:\s*column/)
  })

  it('compacts the side-by-side cockpit rather than stacking it on short screens', () => {
    const shortDesktop = mediaBlocks(
      cockpitCss,
      '@media (min-width: 1100px) and (min-height: 560px) and (max-height: 699px)',
    ).join('\n')
    expect(shortDesktop).toMatch(/\.op-cockpit-actions[\s\S]*gap:\s*4px/)
    expect(shortDesktop).toMatch(/\.op-cockpit-eta-track[\s\S]*height:\s*30px/)
    // Compacting must not collapse the two columns back into one.
    expect(shortDesktop).not.toMatch(/\.op-cockpit-body[\s\S]*grid-template-columns:\s*1fr/)

    // The shortest band tightens gaps only; the action buttons keep their 44px
    // touch size from the block above (only the small footer buttons shrink).
    const shortest = mediaBlocks(
      cockpitCss,
      '@media (min-width: 1100px) and (min-height: 560px) and (max-height: 639px)',
    ).join('\n')
    expect(shortest).toMatch(/\.op-cockpit-actions[\s\S]*gap:\s*3px/)
    expect(shortest).not.toMatch(/\.op-cockpit-btn-[a-z-]+[^{]*\{[^}]*min-block-size/)
  })

  it('keeps the four workstation KPI cards in a row down to 900px', () => {
    expect(workstationCss).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/)
    const shortOrNarrow = mediaBlocks(workstationCss, OPERATOR_SCROLL).join('\n')
    expect(shortOrNarrow).not.toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*1fr/)
    const twoUp = mediaBlocks(workstationCss, '@media (max-width: 899px)').join('\n')
    expect(twoUp).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/)
    const stacked = mediaBlocks(workstationCss, '@media (max-width: 559px)').join('\n')
    expect(stacked).toMatch(/\.ws-kpi\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
    expect(workstationCss).not.toMatch(/@media \(max-width:\s*719px\)/)
  })
})
