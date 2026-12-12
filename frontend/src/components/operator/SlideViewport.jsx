import { Children, useEffect, useRef, useState } from 'react'
import './slide-viewport.css'

export const WORKSTATION_VIEWS = [
  { id: 'jobs', label: 'Jobs & Schedule' },
  { id: 'cockpit', label: 'Live Cockpit' },
  { id: 'analytics', label: 'Workstation Analytics' },
]

export const WORKSTATION_LABELS = WORKSTATION_VIEWS.map((view) => view.label)

function typingTarget(target) {
  if (!target || typeof target.closest !== 'function') return false
  if (target.closest('dialog, [role="dialog"]')) return true
  const tag = target.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (target.isContentEditable) return true
  return false
}

export function useSlideKeyboard(enabled, index, count, onIndexChange) {
  useEffect(() => {
    if (!enabled) return undefined
    function onKey(event) {
      if (event.altKey === false && event.metaKey) return
      if (event.ctrlKey || event.metaKey) return
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
      if (document.querySelector('dialog[open]')) return
      const alt = event.altKey
      if (!alt && typingTarget(event.target)) return
      event.preventDefault()
      const delta = event.key === 'ArrowRight' ? 1 : -1
      const next = index + delta
      if (next < 0 || next >= count) return
      onIndexChange(next)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [enabled, index, count, onIndexChange])
}

export function SlideSwitcher({ index, count, labels, onIndexChange, idPrefix = 'ws-panel' }) {
  const previousRef = useRef(null)
  const nextRef = useRef(null)
  const tabsRef = useRef(null)
  const [overflow, setOverflow] = useState(true)

  useEffect(() => {
    const el = tabsRef.current
    if (!el) return undefined
    function measure() {
      const width = el.clientWidth
      if (width <= 0) return
      setOverflow(el.scrollWidth > width + 1)
    }
    measure()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null
    observer?.observe(el)
    window.addEventListener('resize', measure)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [count, labels])

  useEffect(() => {
    if (index <= 0 && document.activeElement === previousRef.current) {
      nextRef.current?.focus()
    }
    if (index >= count - 1 && document.activeElement === nextRef.current) {
      previousRef.current?.focus()
    }
  }, [index, count])

  return (
    <div className="slide-switcher">
      {overflow && (
      <button
        ref={previousRef}
        type="button"
        className="slide-chevron"
        aria-label="Previous section"
        disabled={index <= 0}
        onClick={() => onIndexChange(index - 1)}
      >
        ‹
      </button>
      )}
      <div ref={tabsRef} className="slide-tabs" role="tablist" aria-label="Workstation sections">
        {labels.map((name, itemIndex) => (
          <button
            key={name}
            type="button"
            role="tab"
            id={`${idPrefix}-tab-${itemIndex}`}
            aria-selected={itemIndex === index}
            aria-controls={`${idPrefix}-${itemIndex}`}
            tabIndex={itemIndex === index ? 0 : -1}
            onClick={() => onIndexChange(itemIndex)}
          >
            {name}
          </button>
        ))}
      </div>
      {overflow && (
      <button
        ref={nextRef}
        type="button"
        className="slide-chevron"
        aria-label="Next section"
        disabled={index >= count - 1}
        onClick={() => onIndexChange(index + 1)}
      >
        ›
      </button>
      )}
    </div>
  )
}

export function SlideTrack({
  index, onIndexChange, label = 'Sections', idPrefix = 'ws-panel', labels = [], children,
}) {
  const panels = Children.toArray(children)
  const viewportRef = useRef(null)
  const gesture = useRef(null)
  const suppressClick = useRef(false)
  const [announce, setAnnounce] = useState('')
  const skipAnnounce = useRef(true)
  const labelSignature = labels.join('\n')

  useEffect(() => {
    if (skipAnnounce.current) {
      skipAnnounce.current = false
      return
    }
    const name = labels[index] || `Section ${index + 1}`
    setAnnounce(`${name}, ${index + 1} of ${panels.length}`)
  }, [index, labelSignature, labels, panels.length])

  function onPointerDown(event) {
    if (event.pointerType === 'mouse' && event.button !== 0) return
    const target = event.target
    if (target && typeof target.closest === 'function'
      && target.closest('button, a, input, textarea, select, [role="tab"]')) {
      gesture.current = null
      return
    }
    gesture.current = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
    }
  }

  function finishGesture(event) {
    const start = gesture.current
    gesture.current = null
    if (!start || start.id !== event.pointerId) return
    const dx = event.clientX - start.x
    const dy = event.clientY - start.y
    if (Math.abs(dx) < 56 || Math.abs(dx) < Math.abs(dy) * 1.25) return
    const next = index + (dx < 0 ? 1 : -1)
    if (next < 0 || next >= panels.length) return
    suppressClick.current = true
    onIndexChange(next)
  }

  function onClickCapture(event) {
    if (!suppressClick.current) return
    suppressClick.current = false
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <section
      ref={viewportRef}
      className="slide-viewport"
      aria-roledescription="carousel"
      aria-label={label}
      data-testid="slide-viewport"
      onPointerDown={onPointerDown}
      onPointerUp={finishGesture}
      onPointerCancel={() => { gesture.current = null }}
      onClickCapture={onClickCapture}
    >
      <div
        className="slide-track"
        data-testid="slide-track"
        style={{ transform: `translate3d(-${index * 100}%, 0, 0)` }}
      >
        {panels.map((panel, itemIndex) => {
          const active = itemIndex === index
          return (
            <div
              key={labels[itemIndex] || itemIndex}
              id={`${idPrefix}-${itemIndex}`}
              className="slide-panel"
              role="group"
              aria-roledescription="slide"
              aria-label={`${itemIndex + 1} of ${panels.length}`}
              aria-hidden={active ? undefined : true}
              inert={active ? undefined : true}
            >
              {active ? panel : null}
            </div>
          )
        })}
      </div>
      <p className="visually-hidden" role="status" aria-live="polite">{announce}</p>
    </section>
  )
}
