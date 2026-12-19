import { useState, useRef, useCallback, useEffect } from 'react'
import { recordSwipe } from '../api/client'

const THRESHOLD = 90

// Name + address finds the place's own Google listing (photos, reviews);
// fall back to the coordinates when there is no address.
function mapsUrl(place) {
  const query = place.address
    ? `${place.name}, ${place.address}`
    : place.lat != null && place.lon != null
      ? `${place.lat},${place.lon}`
      : place.name
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`
}

export default function SwipeDeck({ sessionId, cards, onDone }) {
  const [index, setIndex] = useState(0)
  const [lastSwipe, setLastSwipe] = useState(null)
  const indexRef = useRef(0)
  const keptCards = useRef([])
  const cardRef = useRef(null)
  const overlayRef = useRef(null)
  const dragRef = useRef({ active: false, startX: 0, x: 0 })
  const swipingRef = useRef(false) // guard against double-fire

  useEffect(() => {
    indexRef.current = 0
    setIndex(0)
    setLastSwipe(null)
    keptCards.current = []
    swipingRef.current = false
  }, [cards])

  // Keep indexRef in sync
  useEffect(() => { indexRef.current = index }, [index])

  const resetCardStyles = useCallback(() => {
    if (cardRef.current) {
      cardRef.current.style.transition = 'none'
      cardRef.current.style.transform = ''
      cardRef.current.style.opacity = '1'
    }
    if (overlayRef.current) overlayRef.current.style.opacity = '0'
  }, [])

  const commitSwipe = useCallback(async (direction) => {
    if (swipingRef.current) return
    const idx = indexRef.current
    const current = cards[idx]
    if (!current) return

    swipingRef.current = true

    setLastSwipe({ name: current.name, direction })
    if (direction === 'right') keptCards.current.push(current)

    // Animate off screen
    const el = cardRef.current
    if (el) {
      const tx = direction === 'right' ? '130%' : '-130%'
      const rot = direction === 'right' ? '20deg' : '-20deg'
      el.style.transition = 'transform 0.32s cubic-bezier(0.4,0,1,1), opacity 0.32s ease'
      el.style.transform = `translateX(${tx}) rotate(${rot})`
      el.style.opacity = '0'
    }

    recordSwipe(sessionId, current.id, direction, current.novelty_level)

    setTimeout(() => {
      resetCardStyles()
      const next = idx + 1
      swipingRef.current = false
      setIndex(next)
      if (next >= cards.length) {
        setTimeout(() => onDone(keptCards.current), 100)
      }
    }, 320)
  }, [cards, sessionId, onDone, resetCardStyles])

  function applyDrag(x) {
    const el = cardRef.current
    const ov = overlayRef.current
    if (!el) return
    el.style.transition = 'none'
    el.style.transform = `translateX(${x}px) rotate(${x * 0.06}deg)`
    el.style.opacity = String(Math.max(0.6, 1 - Math.abs(x) / 500))
    if (ov) {
      if (x > THRESHOLD) {
        ov.textContent = 'KEEP'; ov.className = 'swipe-overlay right'; ov.style.opacity = '1'
      } else if (x < -THRESHOLD) {
        ov.textContent = 'SKIP'; ov.className = 'swipe-overlay left'; ov.style.opacity = '1'
      } else {
        ov.style.opacity = '0'
      }
    }
  }

  function onPointerDown(e) {
    if (swipingRef.current) return
    dragRef.current = { active: true, startX: e.clientX, x: 0 }
    cardRef.current?.setPointerCapture(e.pointerId)
  }

  function onPointerMove(e) {
    if (!dragRef.current.active) return
    const x = e.clientX - dragRef.current.startX
    dragRef.current.x = x
    applyDrag(x)
  }

  function onPointerUp() {
    if (!dragRef.current.active) return
    dragRef.current.active = false
    const x = dragRef.current.x
    if (x > THRESHOLD) commitSwipe('right')
    else if (x < -THRESHOLD) commitSwipe('left')
    else resetCardStyles()
  }

  if (!cards || cards.length === 0) return <div className="page center"><p className="muted">Loading places…</p></div>

  const current = cards[index]
  if (!current) return <div className="page center"><p className="muted">One moment…</p></div>

  return (
    <div className="page">
      <div className="deck-header">
        <span className="remaining">{cards.length - index} left</span>
      </div>

      <div className="card-stack">
        {cards[index + 1] && <div className="place-card back-card" />}

        <div
          ref={cardRef}
          className="place-card top"
          style={{ cursor: 'grab', touchAction: 'none' }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        >
          <div ref={overlayRef} className="swipe-overlay" style={{ opacity: 0 }} />
          <h2 className="card-name">{current.name}</h2>
          <p className="card-category">{current.category}</p>
          <p className="card-description">{current.description}</p>
          <p className="card-address">{current.address}</p>
          <a
            className="card-maps-link"
            href={mapsUrl(current)}
            target="_blank"
            rel="noopener noreferrer"
            onPointerDown={(e) => e.stopPropagation()}
          >
            View on Google Maps ↗
          </a>
          <div className="card-tags">
            {current.tags.map((t) => <span key={t} className="tag">{t}</span>)}
          </div>
          <p className="osm-attribution">
            Place data ©{' '}
            <a
              href="https://www.openstreetmap.org/copyright"
              target="_blank"
              rel="noopener noreferrer"
              onPointerDown={(e) => e.stopPropagation()}
            >
              OpenStreetMap contributors
            </a>
          </p>
        </div>
      </div>

      <div className="swipe-hint">
        {lastSwipe && (
          <span className={`swipe-feedback ${lastSwipe.direction}`}>
            {lastSwipe.direction === 'right' ? '✓ Kept' : '✗ Skipped'} {lastSwipe.name}
          </span>
        )}
        <div className="swipe-buttons">
          <button className="swipe-btn skip" onClick={() => commitSwipe('left')}>✕ Skip</button>
          <button className="swipe-btn keep" onClick={() => commitSwipe('right')}>✓ Keep</button>
        </div>
        <p className="hint">or drag the card</p>
      </div>
    </div>
  )
}
