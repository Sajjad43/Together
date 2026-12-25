import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/global.css'
import App from './App.tsx'

const PublicAudioTesting = import.meta.env.DEV && import.meta.env.VITE_PUBLIC_AUDIO_TESTING === 'true' && import.meta.env.VITE_USE_MOCK_API === 'false' && import.meta.env.VITE_VOICE_ENROLLMENT_ENABLED === 'true'
  ? lazy(() => import('./screens/PublicAudioTesting')) : null
const usePublicAudioTesting = PublicAudioTesting && window.location.pathname === '/dev/public-audio'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {usePublicAudioTesting && PublicAudioTesting ? <Suspense fallback={<p>Preparing development tools…</p>}><PublicAudioTesting /></Suspense> : <App />}
  </StrictMode>,
)
