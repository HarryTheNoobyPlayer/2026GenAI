import { useEffect, useRef, useState } from 'react'

const ORBS = [
  { color: '#00E0BA', size: 500, speed: 2.2, hitbox: 0.35 },
  { color: '#91008D', size: 440, speed: 1.8, hitbox: 0.35 },
  { color: '#FF3483', size: 380, speed: 2.5, hitbox: 0.35 },
  { color: '#FFCF00', size: 320, speed: 2.0, hitbox: 0.35 },
]

export default function BgCanvas() {
  const [positions, setPositions] = useState(() =>
    ORBS.map((orb) => ({
      x: Math.random() * (window.innerWidth - orb.size),
      y: Math.random() * (window.innerHeight - orb.size),
    }))
  )
  const [glowing, setGlowing] = useState(() => ORBS.map(() => false))
  const stateRef = useRef(null)
  const rafRef = useRef(null)

  useEffect(() => {
    stateRef.current = ORBS.map((orb, i) => {
      const angle = Math.random() * Math.PI * 2
      return {
        x: positions[i].x,
        y: positions[i].y,
        vx: Math.cos(angle) * orb.speed,
        vy: Math.sin(angle) * orb.speed,
        r: orb.size / 2,
        hr: (orb.size / 2) * orb.hitbox, // collision radius
        glowing: false,
      }
    })

    const glowTimers = ORBS.map(() => null)

    function tick() {
      const W = window.innerWidth
      const H = window.innerHeight
      const orbs = stateRef.current
      const newGlowing = orbs.map(() => false)

      // Move
      for (let i = 0; i < orbs.length; i++) {
        const o = orbs[i]
        o.x += o.vx
        o.y += o.vy
        if (o.x <= 0)              { o.x = 0;              o.vx = Math.abs(o.vx) }
        if (o.x >= W - o.r * 2)   { o.x = W - o.r * 2;    o.vx = -Math.abs(o.vx) }
        if (o.y <= 0)              { o.y = 0;              o.vy = Math.abs(o.vy) }
        if (o.y >= H - o.r * 2)   { o.y = H - o.r * 2;    o.vy = -Math.abs(o.vy) }
      }

      // Collisions
      for (let i = 0; i < orbs.length; i++) {
        for (let j = i + 1; j < orbs.length; j++) {
          const a = orbs[i], b = orbs[j]
          const cx1 = a.x + a.r, cy1 = a.y + a.r
          const cx2 = b.x + b.r, cy2 = b.y + b.r
          const dx = cx2 - cx1, dy = cy2 - cy1
          const dist = Math.sqrt(dx * dx + dy * dy)
          const minDist = a.hr + b.hr

          if (dist < minDist && dist > 0) {
            const nx = dx / dist, ny = dy / dist
            const dot = (a.vx - b.vx) * nx + (a.vy - b.vy) * ny
            if (dot > 0) {
              a.vx -= dot * nx; a.vy -= dot * ny
              b.vx += dot * nx; b.vy += dot * ny
            }
            const overlap = (minDist - dist) / 2
            a.x -= nx * overlap; a.y -= ny * overlap
            b.x += nx * overlap; b.y += ny * overlap

            newGlowing[i] = true
            newGlowing[j] = true
          }
        }
      }

      setPositions(orbs.map(o => ({ x: o.x, y: o.y })))
      setGlowing(prev => {
        const next = [...prev]
        for (let i = 0; i < newGlowing.length; i++) {
          if (newGlowing[i] && !prev[i]) {
            next[i] = true
            clearTimeout(glowTimers[i])
            glowTimers[i] = setTimeout(() => {
              setGlowing(g => { const n = [...g]; n[i] = false; return n })
            }, 600)
          }
        }
        return next
      })

      rafRef.current = requestAnimationFrame(tick)
    }

    rafRef.current = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(rafRef.current)
      glowTimers.forEach(clearTimeout)
    }
  }, [])

  return (
    <div style={{ position: 'fixed', inset: 0, pointerEvents: 'none', zIndex: 0, overflow: 'hidden' }}>
      {ORBS.map((orb, i) => (
        <div
          key={i}
          style={{
            position: 'absolute',
            width: orb.size,
            height: orb.size,
            borderRadius: '50%',
            background: `radial-gradient(circle, ${orb.color} 0%, transparent 70%)`,
            opacity: glowing[i] ? 0.6 : 0.45,
            filter: `blur(${glowing[i] ? 70 : 80}px)`,
            transform: `translate(${positions[i].x}px, ${positions[i].y}px)`,
            transition: 'opacity 0.3s ease, filter 0.3s ease',
            willChange: 'transform',
          }}
        />
      ))}
    </div>
  )
}
