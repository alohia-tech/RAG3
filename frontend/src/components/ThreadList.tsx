import { Button } from '@/components/ui/button'
import type { Thread } from '@/lib/api'

type Props = {
  threads: Thread[]
  activeId: string | null
  onSelect: (id: string) => void
  onNew: () => void
  onRename: (id: string, title: string) => void
  onDelete: (id: string) => void
  onLogout: () => void
}

export default function ThreadList({ threads, activeId, onSelect, onNew, onRename, onDelete, onLogout }: Props) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r bg-neutral-50">
      <div className="p-3">
        <Button className="w-full" onClick={onNew}>New chat</Button>
      </div>
      <nav className="flex-1 overflow-y-auto px-2" aria-label="Threads">
        {threads.map((t) => (
          <div
            key={t.id}
            className={`group flex items-center gap-1 rounded px-2 py-1.5 text-sm ${t.id === activeId ? 'bg-neutral-200' : 'hover:bg-neutral-100'}`}
          >
            <button className="flex-1 truncate text-left" onClick={() => onSelect(t.id)}>{t.title}</button>
            <button
              aria-label="Rename thread"
              className="hidden text-xs text-neutral-500 group-hover:block"
              onClick={() => {
                const title = window.prompt('Rename thread', t.title)
                if (title?.trim()) onRename(t.id, title.trim())
              }}
            >✎</button>
            <button
              aria-label="Delete thread"
              className="hidden text-xs text-neutral-500 group-hover:block"
              onClick={() => window.confirm('Delete this thread?') && onDelete(t.id)}
            >🗑</button>
          </div>
        ))}
      </nav>
      <div className="border-t p-3">
        <Button variant="outline" className="w-full" onClick={onLogout}>Log out</Button>
      </div>
    </aside>
  )
}
