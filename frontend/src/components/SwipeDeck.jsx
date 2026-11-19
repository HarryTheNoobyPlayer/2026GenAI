import { useState, useRef, useCallback } from 'react'
import { recordSwipe } from '../api/client'

const NOVELTY_BADGE = { low: '🟢 Familiar', medium: '🟡 Interesting', high: '🔴 Adventurous' }
const SWIPE_THRESHOLD = 80

export default function SwipeDeck({ sessionId, cards, onDone }) {
  const [index, setIndex] = useState(0)
  const [lastSwipe, setLastSwipe] = useState(null)
  const [drag, setDrag] = useState({ x: 0, active: false })
  const keptCards = useRef([])
  const startX = useRef(0)
  const cardRef = useRef(null)

  const current = cards[index]

  const commitSwipe = useCallback(async (direction) => {
    if (!current) return
    setDrag({ x: 0, active: false })
    setLastSwipe({ name: current.name, direction })
    if (direction === 'right') keptCards.current.push(current)
    await recordSwipe(sessionId, current.id, direction, current.novelty_level)
    const next = index + 1
    setIndex(next)
    if (next >= cards.length) setTimeout(() => onDone(keptCards.current), 300)
  }, [current, index, sessionId, cards.length, onDone])

  function onPointerDown(e) {
    startX.current = e.clientX
    setDrag({ x: 0, active: true })
    cardRef.current?.setPointerCapture(e.pointerId)
  }

  function onPointerMove(e) {
    if (!drag.active) return
    setDrag({ x: e.clientX - startX.current, active: true })
  }

  function onPointerUp() {
    if (!drag.active) return
    if (drag.x > SWIPE_THRESHOLD) commitSwipe('right')
    else if (drag.x < -SWIPE_THRESHOLD) commitSwipe('left')
    else setDrag({ x: 0, active: false })
  }

  if (!current) {
    return (
      <div className="page center">
        <h2>That's all for now!</h2>
        <p>Your swipes have been recorded. Thank you.</p>
      </div>
    )
  }

  const rotate = drag.x * 0.08
  const opacity = Math.max(0.6, 1 - Math.abs(drag.x) / 400)
  const swipeDir = drag.x > SWIPE_THRESHOLD ? 'right' : drag.x < -SWIPE_THRESHOLD ? 'left' : null

  return (
    <div className="page">
      <div className="deck-header">
        <span className="remaining">{cards.length - index} left</span>
      </div>

      <div className="card-stack">
        {/* Background card hint */}
        {cards[index + 1] && (
          <div className="place-card back-card" />
        )}

        <div
          ref={cardRef}
          className="place-card top"
          style={{
            transform: `translateX(${drag.x}px) rotate(${rotate}deg)`,
            transition: drag.active ? 'none' : 'transform 0.3s ease',
            cursor: drag.active ? 'grabbing' : 'grab',
          }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        >
          {swipeDir && (
            <div className={`swipe-overlay ${swipeDir}`}>
              {swipeDir === 'right' ? 'KEEP' : 'SKIP'}
            </div>
          )}
          <div className="card-top-badges">
            <span className="novelty-badge">{NOVELTY_BADGE[current.novelty_level]}</span>
          </div>
          <h2 className="card-name">{current.name}</h2>
          <p className="card-category">{current.category}</p>
          <p className="card-description">{current.description}</p>
          <p className="card-address">{current.address}</p>
          <div className="card-tags">
            {current.tags.map((t) => (
              <span key={t} className="tag">{t}</span>
            ))}
          </div>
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
