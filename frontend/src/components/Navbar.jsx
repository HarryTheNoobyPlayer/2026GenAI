export default function Navbar({ step, steps }) {
  return (
    <header className="navbar">
      <span className="navbar-logo">Swipe to Discover</span>
    </header>
  )
}

export function StepDots({ step, steps }) {
  const idx = steps.indexOf(step)
  if (idx <= 0) return null

  return (
    <div className="step-dots">
      {steps.slice(1).map((s, i) => (
        <div
          key={s}
          className={`progress-dot ${i < idx - 1 ? 'done' : i === idx - 1 ? 'active' : ''}`}
        />
      ))}
    </div>
  )
}
