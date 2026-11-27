import { useEffect, useRef, useState } from 'react'

const STEPS = ['landing', 'input', 'confirm', 'swipe', 'rate', 'itinerary']

export default function PageTransition({ step, children }) {
  const [snapshot, setSnapshot] = useState({ step, children })
  const [phase, setPhase] = useState('idle')
  const [direction, setDirection] = useState('forward')
  const nextRef = useRef(null)
  const timerRef = useRef(null)

  useEffect(() => {
    if (step === snapshot.step) return

    const fromIdx = STEPS.indexOf(snapshot.step)
    const toIdx = STEPS.indexOf(step)
    nextRef.current = { step, children }

    setDirection(toIdx >= fromIdx ? 'forward' : 'back')
    setPhase('exit')

    // After exit (280ms), swap content and start enter
    timerRef.current = setTimeout(() => {
      setSnapshot(nextRef.current)
      setPhase('enter-start') // invisible, no transition

      // One rAF to let browser paint the hidden state, then animate in
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          setPhase('enter')
        })
      })
    }, 280)

    return () => clearTimeout(timerRef.current)
  }, [step])

  return (
    <div className={`page-transition pt-${phase} pt-${direction}`}>
      {/* Live children while the step is unchanged, so prop updates (loading, errors) reach the page;
          the snapshot only during the exit animation. */}
      {step === snapshot.step ? children : snapshot.children}
    </div>
  )
}
