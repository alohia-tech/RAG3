import { useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

const REDACT_KEY = 'redactChat'

export default function ChatInput({ disabled, onSend }: {
  disabled: boolean
  onSend: (text: string, redact: boolean) => void
}) {
  const [text, setText] = useState('')
  const [redact, setRedact] = useState(() => localStorage.getItem(REDACT_KEY) === 'true')

  function toggleRedact(on: boolean) {
    setRedact(on)
    localStorage.setItem(REDACT_KEY, String(on))
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const t = text.trim()
    if (!t || disabled) return
    onSend(t, redact)
    setText('')
  }

  return (
    <form onSubmit={submit} className="mx-auto flex w-full max-w-3xl items-center gap-2 p-4">
      <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Send a message…" disabled={disabled} />
      <label
        className="flex shrink-0 cursor-pointer select-none items-center gap-1 text-sm text-neutral-600"
        title="Hide emails, phone numbers, card/IBAN/ID numbers, IPs and known names in the answer"
      >
        <input
          type="checkbox"
          aria-label="Redact answer"
          checked={redact}
          onChange={(e) => toggleRedact(e.target.checked)}
        />
        🔒 Redact
      </label>
      <Button type="submit" disabled={disabled || !text.trim()}>Send</Button>
    </form>
  )
}
