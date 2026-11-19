import { useState, useEffect, useRef } from 'react'

const CARDS = [
  { tag: '🟡 Interesting', name: 'Gardens by the Bay', cat: 'Outdoor',    dir: 'right' },
  { tag: '🔴 Adventurous', name: 'Haji Lane',          cat: 'Street art', dir: 'left'  },
  { tag: '🟢 Familiar',    name: 'Marina Bay Sands',   cat: 'Attraction', dir: 'right' },
  { tag: '🔴 Adventurous', name: 'Labrador Park',      cat: 'Outdoor',    dir: 'left'  },
]

export default function Landing({ onStart }) {
  const [idx, setIdx] = useState(0)
  const [phase, setPhase] = useState('idle')
  const cardRef = useRef(null)

  // Restart CSS animation by removing and re-adding the class
  function applyAnimation(cls) {
    const el = cardRef.current
    if (!el) return
    el.classList.remove('demo-swipe-right', 'demo-swipe-left', 'demo-fadein')
    void el.offsetWidth // force reflow
    el.classList.add(cls)
  }

  useEffect(() => {
    const pause = setTimeout(() => {
      setPhase('swipe')
      applyAnimation(`demo-swipe-${CARDS[idx].dir}`)
    }, 2200)
    return () => clearTimeout(pause)
  }, [idx])

  function onAnimationEnd() {
    if (phase === 'swipe') {
      const next = (idx + 1) % CARDS.length
      setIdx(next)
      setPhase('fadein')
      requestAnimationFrame(() => applyAnimation('demo-fadein'))
    } else if (phase === 'fadein') {
      setPhase('idle')
      if (cardRef.current) {
        cardRef.current.classList.remove('demo-fadein')
      }
    }
  }

  const card = CARDS[idx]

  return (
    <div className="landing">
      <div className="landing-hero">
        <h1 className="landing-title">
          Beyond the<br />
          <em>obvious.</em>
        </h1>
        <p className="landing-body">
          Discover the hidden gems and local secrets that most travellers walk right past. Tell us where you're headed and we'll handle the rest.
        </p>
        <button className="landing-cta" onClick={onStart}>
          Plan my trip
        </button>
      </div>

      <div className="landing-cards" aria-hidden="true">
        <div
          ref={cardRef}
          className="demo-card demo-card-front"
          onAnimationEnd={onAnimationEnd}
        >
          <span className="demo-tag">{card.tag}</span>
          <p className="demo-name">{card.name}</p>
          <p className="demo-cat">{card.cat}</p>
          <div className="demo-actions">
            <span className="demo-skip">✕</span>
            <span className="demo-keep">✓</span>
          </div>
        </div>
      </div>

      <div className="landing-features">
        <div className="feature">
          <span className="feature-num">1</span>
          <span className="feature-text">Describe your trip in plain language</span>
        </div>
        <div className="feature">
          <span className="feature-num">2</span>
          <span className="feature-text">Swipe through curated places</span>
        </div>
        <div className="feature">
          <span className="feature-num">3</span>
          <span className="feature-text">Get a timed itinerary from your picks</span>
        </div>
      </div>
    </div>
  )
}
