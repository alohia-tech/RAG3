import { useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

export default function ChatInput({ disabled, onSend }: { disabled: boolean; onSend: (text: string) => void }) {
  const [text, setText] = useState('')
  function submit(e: FormEvent) {
    e.preventDefault()
    const t = text.trim()
    if (!t || disabled) return
    onSend(t)
    setText('')
  }
  return (
    <form onSubmit={submit} className="mx-auto flex w-full max-w-3xl gap-2 p-4">
      <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Send a message…" disabled={disabled} />
      <Button type="submit" disabled={disabled || !text.trim()}>Send</Button>
    </form>
  )
}
