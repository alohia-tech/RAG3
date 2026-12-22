/**
 * Collapsible "Steps" panel: each tool step with its reason, and the document sub-agent's steps
 * nested under its analyze_document step. Open while `streaming`, collapsed afterwards.
 * React + Tailwind classes (swap the classNames if you don't use Tailwind).
 */
import { useEffect, useState } from 'react'
import { stepLabel, subStepLabel, type Step } from './steps'

function Spin({ done }: { done: boolean }) {
  return done
    ? <span aria-label="done" className="text-green-600">✓</span>
    : <span aria-label="running" className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-neutral-300 border-t-neutral-600" />
}

export default function StepsPanel({ steps, streaming }: { steps: Step[]; streaming: boolean }) {
  const [open, setOpen] = useState(streaming)
  useEffect(() => { setOpen(streaming) }, [streaming])
  if (!steps.length) return null
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}
             className="mb-2 rounded border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs text-neutral-700">
      <summary className="cursor-pointer select-none font-medium">Steps ({steps.length})</summary>
      <ol className="mt-2 flex flex-col gap-2">
        {steps.map((s) => (
          <li key={s.id}>
            <div className="flex items-start gap-2">
              <Spin done={s.status === 'done'} />
              <div className="min-w-0">
                <span>{stepLabel(s)}</span>
                {s.reason && <span className="text-neutral-500"> — {s.reason}</span>}
                {s.subQueries.length > 1 && (
                  <div className="text-neutral-500">{s.subQueries.length} parallel searches: {s.subQueries.map((q) => `“${q}”`).join(', ')}</div>
                )}
                {s.name === 'analyze_document' && s.task && <div className="text-neutral-500">Task: {s.task}</div>}
              </div>
            </div>
            {s.name === 'analyze_document' && (s.mode || s.children.length > 0) && (
              <div className="ml-5 mt-1 flex flex-col gap-1 border-l-2 border-neutral-200 pl-3">
                {s.mode === 'inline' && <div className="text-neutral-500">Short document: read whole in one pass{s.chars ? ` (${s.chars.toLocaleString()} chars)` : ''}</div>}
                {s.mode === 'parts' && <div className="text-neutral-500">Long document: {s.parts} parts{s.chars ? `, ${s.chars.toLocaleString()} chars` : ''}; the sub-agent picks what to read</div>}
                {s.children.map((c) => (
                  <div key={c.id} className="flex items-start gap-2">
                    <Spin done={c.status === 'done'} />
                    <div className="min-w-0">
                      <span>{subStepLabel(c)}</span>
                      {c.reason && <span className="text-neutral-500"> — {c.reason}</span>}
                      {c.summary && <span className="text-neutral-400"> · {c.summary}</span>}
                    </div>
                  </div>
                ))}
                {s.thinking.length > 0 && (
                  <details>
                    <summary className="cursor-pointer text-neutral-500">Sub-agent notes</summary>
                    <div className="mt-1 whitespace-pre-wrap text-neutral-600">{s.thinking.join('\n\n')}</div>
                  </details>
                )}
                {s.report !== undefined && (
                  <div className="text-neutral-500">
                    Report ready{s.partsRead && s.partsRead.length ? ` · ${s.partsRead.length} part${s.partsRead.length === 1 ? '' : 's'} read` : ''}{s.rounds ? ` · ${s.rounds} round${s.rounds === 1 ? '' : 's'}` : ''}
                  </div>
                )}
              </div>
            )}
          </li>
        ))}
      </ol>
    </details>
  )
}
