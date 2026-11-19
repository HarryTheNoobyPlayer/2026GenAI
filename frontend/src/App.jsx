import { useState } from 'react'
import Navbar, { StepDots } from './components/Navbar'
import Landing from './components/Landing'
import TripInput from './components/TripInput'
import ProfileConfirm from './components/ProfileConfirm'
import SwipeDeck from './components/SwipeDeck'
import Itinerary from './components/Itinerary'
import PageTransition from './components/PageTransition'
import { interpretRequest, fetchCards, buildItinerary } from './api/client'

const STEPS = ['landing', 'input', 'confirm', 'swipe', 'itinerary']

export default function App() {
  const [step, setStep] = useState('landing')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [profile, setProfile] = useState(null)
  const [session, setSession] = useState(null)
  const [cards, setCards] = useState([])
  const [noveltyLevel, setNoveltyLevel] = useState('medium')
  const [itinerary, setItinerary] = useState(null)

  async function handleInterpret(text) {
    setLoading(true)
    setError(null)
    try {
      const result = await interpretRequest(text)
      setProfile(result.profile)
      setStep('confirm')
    } catch (e) {
      setError('Could not interpret your request. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  async function handleConfirm(editedProfile, selectedNovelty) {
    setLoading(true)
    setError(null)
    try {
      const result = await fetchCards(editedProfile, selectedNovelty, 10)
      setSession(result.session_id)
      setCards(result.cards)
      setNoveltyLevel(selectedNovelty)
      setStep('swipe')
    } catch (e) {
      setError('Could not load places. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  async function handleSwipeDone(keptCards) {
    setLoading(true)
    setError(null)
    try {
      const result = await buildItinerary(profile, keptCards)
      setItinerary(result)
      setStep('itinerary')
    } catch (e) {
      setError('Could not build itinerary. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  function handleRestart() {
    setProfile(null)
    setSession(null)
    setCards([])
    setItinerary(null)
    setStep('landing')
  }

  return (
    <>
      <Navbar step={step} steps={STEPS} />
      <div className="app">
        {error && (
          <div className="error-banner">
            {error}
            <button onClick={() => setError(null)}>✕</button>
          </div>
        )}

        <PageTransition step={step}>
        {step === 'landing' && (
          <Landing onStart={() => setStep('input')} />
        )}

        {step === 'input' && (
          <TripInput onSubmit={handleInterpret} onBack={() => setStep('landing')} loading={loading} />
        )}

        {step === 'confirm' && profile && (
          <ProfileConfirm
            profile={profile}
            onConfirm={handleConfirm}
            onBack={() => setStep('input')}
            loading={loading}
          />
        )}

        {step === 'swipe' && (
          <SwipeDeck
            sessionId={session}
            cards={cards}
            noveltyLevel={noveltyLevel}
            onDone={handleSwipeDone}
          />
        )}

        {step === 'itinerary' && (
          loading
            ? <div className="page center"><p className="muted">Building your itinerary…</p></div>
            : <Itinerary itinerary={itinerary} onRestart={handleRestart} />
        )}
      </PageTransition>
      <StepDots step={step} steps={STEPS} />
    </div>
    </>
  )
}
