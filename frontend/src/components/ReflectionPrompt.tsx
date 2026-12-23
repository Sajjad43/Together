type ReflectionPromptProps = { topic: string; context: string; question: string }

export function ReflectionPrompt({ topic, context, question }: ReflectionPromptProps) {
  return <section className="reflection-prompt" aria-labelledby="reflection-question"><p className="eyebrow">{topic}</p><p className="reflection-prompt__context">{context}</p><h1 id="reflection-question">{question}</h1></section>
}
