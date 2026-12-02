import { useEffect, useState } from 'react'
import Navbar, { StepDots } from './components/Navbar'
import Landing from './components/Landing'
import TripInput from './components/TripInput'
import ProfileConfirm from './components/ProfileConfirm'
import SwipeDeck from './components/SwipeDeck'
import RateCards from './components/RateCards'
import SessionSurvey from './components/SessionSurvey'
import Itinerary from './components/Itinerary'
import Admin from './components/Admin'
import PageTransition from './components/PageTransition'
import { interpretRequest, fetchCards, buildItinerary } from './api/client'

const STEPS = ['landing', 'input', 'confirm', 'swipe', 'rate', 'survey', 'itinerary']

// The research panel lives at /#admin; participants never get a link to it.
export default function App() {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const onHash = () => setHash(window.location.hash)
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  if (hash === '#admin') {
    return (
      <>
        <Navbar />
        <Admin />
      </>
    )
  }
  return <Study />
}

function Study() {
  const [step, setStep] = useState('landing')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [profile, setProfile] = useState(null)
  const [session, setSession] = useState(null)
  const [cards, setCards] = useState([])
  const [kept, setKept] = useState([])
  const [itinerary, setItinerary] = useState(null)

  async function handleInterpret(text) {
    if (loading) return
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

  async function handleConfirm(editedProfile) {
    if (loading) return // one deck (= one logged session) per confirm, even on a double click
    setLoading(true)
    setError(null)
    try {
      const result = await fetchCards(editedProfile, 9)
      setProfile(editedProfile)
      setSession(result.session_id)
      setCards(result.cards)
      setStep('swipe')
    } catch (e) {
      setError(`Could not load places: ${e.message}`)
    } finally {
      setLoading(false)
    }
  }

  function handleSwipeDone(keptCards) {
    setKept(keptCards)
    setStep('rate')
  }

  async function handleRatingsDone() {
    setStep('survey')
  }

  async function handleSurveyDone() {
    setLoading(true)
    setError(null)
    try {
      const result = await buildItinerary(profile, kept)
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
    setKept([])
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
            onDone={handleSwipeDone}
          />
        )}

        {step === 'rate' && (
          <RateCards sessionId={session} cards={cards} onDone={handleRatingsDone} />
        )}

        {step === 'survey' && (
          <SessionSurvey sessionId={session} onDone={handleSurveyDone} />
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
