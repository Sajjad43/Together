import { ArrowRight } from 'lucide-react'

type EndScreenProps = { onReturnHome: () => void }

export function EndScreen({ onReturnHome }: EndScreenProps) {
  return <main className="end-screen"><section className="end-screen__content" aria-labelledby="end-title"><div className="end-screen__mark" aria-hidden="true">t</div><p className="eyebrow">Together</p><h1 id="end-title">Thank you for sharing together.</h1><button className="button button--start" type="button" onClick={onReturnHome}><span>Return to Home</span><ArrowRight aria-hidden="true" size={22} strokeWidth={2.25} /></button></section></main>
}
