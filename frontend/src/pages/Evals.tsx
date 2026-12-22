import { useEffect, useRef, useState } from 'react'
import TopNav from '@/components/TopNav'
import { Button } from '@/components/ui/button'
import {
  evalsApi, listDocuments,
  type EvalCase, type EvalCategory, type EvalResultRow, type EvalRun, type EvalRunListItem,
  type EvalSet, type EvalSummary,
} from '@/lib/api'

// One editable row. Keywords stay as text while typing ("60 days|sixty days; notice").
type Row = {
  key: number
  id: string
  question: string
  reference: string
  keywords: string
  notInDocs: boolean
  source: string
  category: EvalCategory
  mustNot: string[]
}

const PACE_MS = 3000 // pause between questions (free-tier rate limits)
let rowKey = 0

const keywordsToText = (groups: string[][]) => groups.map(g => g.join(' | ')).join('; ')
const textToKeywords = (text: string) =>
  text.split(';').map(g => g.split('|').map(s => s.trim()).filter(Boolean)).filter(g => g.length)

function caseToRow(c: EvalCase): Row {
  return {
    key: ++rowKey, id: c.id, question: c.question, reference: c.expect.reference,
    keywords: keywordsToText(c.expect.must_contain), notInDocs: c.expect.should_abstain,
    source: c.expect.source ?? '', category: c.category, mustNot: c.expect.must_not_contain ?? [],
  }
}

function rowToCase(r: Row, i: number): EvalCase {
  let category = r.category
  if (category === 'answerable' && r.notInDocs) category = 'not_in_docs'
  if (category === 'not_in_docs' && !r.notInDocs) category = 'answerable'
  return {
    id: r.id || `q${i + 1}`, category, question: r.question.trim(),
    expect: {
      must_contain: r.notInDocs ? [] : textToKeywords(r.keywords), must_not_contain: r.mustNot,
      should_abstain: r.notInDocs, source: r.source || null, reference: r.reference.trim(),
    },
  }
}

const emptyRow = (): Row => ({
  key: ++rowKey, id: '', question: '', reference: '', keywords: '', notInDocs: false, source: '',
  category: 'answerable', mustNot: [],
})

const pct = (x: number | null | undefined) => (x == null ? '–' : `${Math.round(x * 100)}%`)
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms))

function rowNotes(r: EvalResultRow['result']): string[] {
  const notes = [...(r.rules?.notes ?? [])]
  if (r.routed_to_sql_shortcut) notes.push('routed to SQL shortcut')
  if (r.judge_error) notes.push('judge error')
  if (r.error) notes.push(`error: ${r.error}`)
  return notes
}

export default function EvalsPage() {
  const [rows, setRows] = useState<Row[]>([emptyRow()])
  const [setName, setSetName] = useState('My questions')
  const [setId, setSetId] = useState<string | null>(null)
  const [sets, setSets] = useState<EvalSet[]>([])
  const [filenames, setFilenames] = useState<string[]>([])
  const [judge, setJudge] = useState(true)
  const [web, setWeb] = useState(false) // Module 7: off, so "not in docs" questions test the not-found step
  const [runs, setRuns] = useState<EvalRunListItem[]>([])
  const [run, setRun] = useState<EvalRun | null>(null)
  const [results, setResults] = useState<Record<number, EvalResultRow>>({})
  const [summary, setSummary] = useState<EvalSummary | null>(null)
  const [activeIndex, setActiveIndex] = useState<number | null>(null)
  const [driving, setDriving] = useState(false)
  const [expanded, setExpanded] = useState<number | null>(null)
  const [message, setMessage] = useState<{ kind: 'error' | 'info'; text: string } | null>(null)
  const stopRef = useRef(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const info = (text: string) => setMessage({ kind: 'info', text })
  const fail = (e: unknown) => setMessage({ kind: 'error', text: e instanceof Error ? e.message : String(e) })

  async function refreshLists() {
    try {
      const [s, r] = await Promise.all([evalsApi.listSets(), evalsApi.listRuns()])
      setSets(s)
      setRuns(r)
    } catch (e) { fail(e) }
  }

  useEffect(() => {
    refreshLists()
    listDocuments()
      .then(docs => setFilenames(docs.filter(d => d.status === 'completed').map(d => d.filename).sort()))
      .catch(() => setFilenames([]))
    return () => { stopRef.current = true } // leaving the page pauses a running eval
  }, [])

  // ---------- question editing ----------
  const update = (key: number, patch: Partial<Row>) =>
    setRows(rs => rs.map(r => (r.key === key ? { ...r, ...patch } : r)))
  const removeRow = (key: number) => setRows(rs => (rs.length > 1 ? rs.filter(r => r.key !== key) : [emptyRow()]))
  const filledRows = rows.filter(r => r.question.trim() || r.reference.trim())
  const loadCases = (cases: EvalCase[], name?: string, id: string | null = null) => {
    setRows(cases.length ? cases.map(caseToRow) : [emptyRow()])
    if (name) setSetName(name)
    setSetId(id)
  }

  function validRowsOrError(): EvalCase[] | null {
    if (!filledRows.length) { fail('Add at least one question'); return null }
    const bad = filledRows.findIndex(r => !r.question.trim() || !r.reference.trim())
    if (bad >= 0) { fail(`Question ${bad + 1}: question and expected answer are both required`); return null }
    return filledRows.map(rowToCase)
  }

  async function onUpload(file: File) {
    try {
      const cases = await evalsApi.importCsv(file)
      const keep = filledRows
      setRows([...keep, ...cases.map(caseToRow)])
      info(`Added ${cases.length} question${cases.length === 1 ? '' : 's'} from ${file.name}`)
    } catch (e) { fail(e) } finally { if (fileRef.current) fileRef.current.value = '' }
  }

  async function onSample() {
    try {
      loadCases((await evalsApi.sample()).cases, 'Sample questions')
      info('Loaded the 26 built-in sample questions (fictional handbook + Alice)')
    } catch (e) { fail(e) }
  }

  async function onSaveSet() {
    const cases = validRowsOrError()
    if (!cases) return
    try {
      const saved = setId ? await evalsApi.updateSet(setId, setName, cases) : await evalsApi.createSet(setName, cases)
      setSetId(saved.id)
      setSetName(saved.name)
      info(`Saved "${saved.name}" (${cases.length} questions)`)
      refreshLists()
    } catch (e) { fail(e) }
  }

  async function onDeleteSet() {
    if (!setId || !confirm(`Delete the saved question set "${setName}"? Runs already made from it are kept.`)) return
    try {
      await evalsApi.deleteSet(setId)
      setSetId(null)
      info('Question set deleted')
      refreshLists()
    } catch (e) { fail(e) }
  }

  // ---------- running ----------
  function showRun(r: EvalRun) {
    setRun(r)
    setResults(Object.fromEntries(r.results.map(x => [x.case_index, x])))
    setSummary(r.summary)
    setExpanded(null)
  }

  async function drive(runId: string, start: number | null) {
    stopRef.current = false
    setDriving(true)
    setMessage(null)
    let index = start
    try {
      while (index !== null && !stopRef.current) {
        setActiveIndex(index)
        try {
          const step = await evalsApi.runCase(runId, index)
          setResults(prev => ({ ...prev, [step.index]: { case_index: step.index, passed: step.passed, result: step.result } }))
          if (step.done) {
            setSummary(step.summary)
            setRun(prev => (prev ? { ...prev, status: 'completed' } : prev))
            info('Eval finished')
            break
          }
          index = step.next_index
        } catch (e) {
          if ((e as { status?: number }).status === 409) { // already answered or not running: re-sync
            const fresh = await evalsApi.getRun(runId)
            showRun(fresh)
            if (fresh.status !== 'running') break
            index = fresh.next_index
            continue
          }
          throw e
        }
        if (index !== null && !stopRef.current) await sleep(PACE_MS)
      }
    } catch (e) {
      fail(e)
      setMessage({ kind: 'error', text: `${e instanceof Error ? e.message : e}. The run is paused; click Resume to continue.` })
    } finally {
      setActiveIndex(null)
      setDriving(false)
      refreshLists()
    }
  }

  async function onRun() {
    const cases = validRowsOrError()
    if (!cases) return
    try {
      const name = `${setName || 'Eval'} · ${new Date().toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}`
      const created = await evalsApi.createRun({ name, set_id: setId, cases, judge, web })
      showRun({ ...created, results: [], next_index: 0, done: 0 })
      drive(created.id, 0)
    } catch (e) { fail(e) }
  }

  async function onStop() {
    stopRef.current = true
    if (!run) return
    try {
      const stopped = await evalsApi.stopRun(run.id)
      setRun(prev => (prev ? { ...prev, status: 'stopped' } : prev))
      if (stopped.summary) setSummary(stopped.summary)
      info('Stopped. Resume continues from the next unanswered question.')
    } catch (e) { fail(e) }
  }

  async function onResume() {
    if (!run) return
    try {
      const r = await evalsApi.resumeRun(run.id)
      setRun(prev => (prev ? { ...prev, status: 'running' } : prev))
      drive(run.id, r.next_index)
    } catch (e) { fail(e) }
  }

  async function openRun(id: string) {
    if (driving) return
    try { showRun(await evalsApi.getRun(id)) } catch (e) { fail(e) }
  }

  async function onDeleteRun(id: string) {
    if (!confirm('Delete this run and its results?')) return
    try {
      await evalsApi.deleteRun(id)
      if (run?.id === id) { setRun(null); setResults({}); setSummary(null) }
      refreshLists()
    } catch (e) { fail(e) }
  }

  const doneCount = Object.keys(results).length

  return (
    <div className="flex min-h-screen flex-col">
      <TopNav />
      <main className="mx-auto w-full max-w-6xl space-y-6 p-4">
        <div>
          <h1 className="text-2xl font-bold">Evals</h1>
          <p className="text-sm text-neutral-600">
            Ask the chat a list of questions with known answers and see how often it is right, and whether it
            invents anything. Each question runs through the same pipeline as Chat.
          </p>
        </div>

        {message && (
          <div className={`rounded border px-3 py-2 text-sm ${message.kind === 'error' ? 'border-red-300 bg-red-50 text-red-800' : 'border-blue-200 bg-blue-50 text-blue-900'}`}>
            {message.text}
            <button className="float-right text-xs opacity-60 hover:opacity-100" onClick={() => setMessage(null)}>dismiss</button>
          </div>
        )}

        {/* ---------- questions ---------- */}
        <section className="rounded-lg border p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h2 className="mr-2 text-lg font-semibold">Questions</h2>
            <input aria-label="Question set name" className="rounded border px-2 py-1 text-sm" value={setName}
                   onChange={e => setSetName(e.target.value)} maxLength={100} />
            <Button size="sm" onClick={onSaveSet} disabled={driving}>{setId ? 'Save changes' : 'Save set'}</Button>
            {setId && <Button size="sm" variant="destructive" onClick={onDeleteSet} disabled={driving}>Delete set</Button>}
            <select aria-label="Open a saved question set" className="rounded border px-2 py-1 text-sm" value=""
                    onChange={e => { const s = sets.find(x => x.id === e.target.value); if (s) loadCases(s.cases, s.name, s.id) }}>
              <option value="">Open saved set… ({sets.length})</option>
              {sets.map(s => <option key={s.id} value={s.id}>{s.name} ({s.cases.length})</option>)}
            </select>
            <span className="flex-1" />
            <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" aria-label="Upload questions CSV"
                   onChange={e => e.target.files?.[0] && onUpload(e.target.files[0])} />
            <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()} disabled={driving}>Upload CSV</Button>
            <Button size="sm" variant="outline" onClick={() => evalsApi.download('/api/evals/template.csv', 'eval_questions_template.csv').catch(fail)}>
              Download template
            </Button>
            <Button size="sm" variant="outline" onClick={onSample} disabled={driving}>Load sample questions</Button>
          </div>
          <p className="mb-3 text-xs text-neutral-500">
            Expected answer: the correct answer in your words (the AI judge compares against it). Keywords (optional):
            exact facts that must appear, <code>;</code> between required facts and <code>|</code> between accepted
            alternatives, e.g. <code>60 days | sixty days; notice</code>. Tick "Not in docs" when the right answer is
            "this isn't in my documents". Source (optional): the file the answer must cite.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-neutral-500">
                <tr>
                  <th className="w-8 p-1">#</th><th className="p-1">Question</th><th className="p-1">Expected answer</th>
                  <th className="p-1">Keywords</th><th className="p-1 text-center">Not in docs</th>
                  <th className="p-1">Source</th><th className="w-8 p-1" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.key} className="border-t align-top">
                    <td className="p-1 pt-2 text-neutral-500">{i + 1}</td>
                    <td className="p-1">
                      <textarea aria-label={`Question ${i + 1}`} rows={2} maxLength={1000} className="w-full rounded border px-2 py-1"
                                value={r.question} onChange={e => update(r.key, { question: e.target.value })} disabled={driving} />
                    </td>
                    <td className="p-1">
                      <textarea aria-label={`Expected answer ${i + 1}`} rows={2} maxLength={2000} className="w-full rounded border px-2 py-1"
                                value={r.reference} onChange={e => update(r.key, { reference: e.target.value })} disabled={driving} />
                    </td>
                    <td className="p-1">
                      <input aria-label={`Keywords ${i + 1}`} className="w-full rounded border px-2 py-1 disabled:bg-neutral-100"
                             value={r.keywords} onChange={e => update(r.key, { keywords: e.target.value })}
                             disabled={driving || r.notInDocs} placeholder={r.notInDocs ? '—' : 'optional'} />
                    </td>
                    <td className="p-1 pt-2 text-center">
                      <input type="checkbox" aria-label={`Not in documents ${i + 1}`} checked={r.notInDocs}
                             onChange={e => update(r.key, { notInDocs: e.target.checked })} disabled={driving} />
                    </td>
                    <td className="p-1">
                      <select aria-label={`Source ${i + 1}`} className="w-44 rounded border px-1 py-1" value={r.source}
                              onChange={e => update(r.key, { source: e.target.value })} disabled={driving}>
                        <option value="">(any)</option>
                        {r.source && !filenames.includes(r.source) && <option value={r.source}>{r.source}</option>}
                        {filenames.map(f => <option key={f} value={f}>{f}</option>)}
                      </select>
                    </td>
                    <td className="p-1 pt-2">
                      <button aria-label={`Remove question ${i + 1}`} className="text-neutral-400 hover:text-red-600"
                              onClick={() => removeRow(r.key)} disabled={driving}>✕</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-2 flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={() => setRows(rs => [...rs, emptyRow()])} disabled={driving}>+ Add question</Button>
            <span className="text-xs text-neutral-500">{filledRows.length} question{filledRows.length === 1 ? '' : 's'} (max 100)</span>
          </div>
        </section>

        {/* ---------- run ---------- */}
        <section className="rounded-lg border p-4">
          <div className="flex flex-wrap items-center gap-4">
            <h2 className="text-lg font-semibold">Run</h2>
            <label className="flex items-center gap-1 text-sm">
              <input type="checkbox" checked={judge} onChange={e => setJudge(e.target.checked)} disabled={driving} />
              AI judge <span className="text-xs text-neutral-500">(checks the answer is backed by the documents)</span>
            </label>
            <label className="flex items-center gap-1 text-sm">
              <input type="checkbox" checked={web} onChange={e => setWeb(e.target.checked)} disabled={driving} />
              Allow web search
            </label>
            <span className="flex-1" />
            {!driving && <Button onClick={onRun}>Run {filledRows.length} question{filledRows.length === 1 ? '' : 's'}</Button>}
            {driving && <Button variant="destructive" onClick={onStop}>Stop</Button>}
            {!driving && run && run.status !== 'completed' && <Button variant="outline" onClick={onResume}>Resume</Button>}
          </div>
          <p className="mt-1 text-xs text-neutral-500">
            Questions run one at a time with a short pause (about 10–30 s each on the free Gemini tier). Leaving this
            page pauses the run; open it from Past runs and click Resume.
          </p>
        </section>

        {run && (
          <section className="rounded-lg border p-4">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold">{run.name}</h2>
              <span className="rounded bg-neutral-100 px-2 py-0.5 text-xs">{driving ? 'running' : run.status}</span>
              <span className="text-sm text-neutral-600">{doneCount} / {run.total}</span>
              <span className="flex-1" />
              <Button size="sm" variant="outline" onClick={() => evalsApi.download(`/api/evals/runs/${run.id}/export.csv`, `${run.name}.csv`).catch(fail)}>
                Export CSV
              </Button>
            </div>
            <div className="mb-4 h-2 w-full overflow-hidden rounded bg-neutral-100">
              <div className="h-2 bg-neutral-800 transition-all" style={{ width: `${(doneCount / run.total) * 100}%` }} />
            </div>

            {summary && <SummaryCards summary={summary} />}

            <table className="mt-4 w-full text-sm">
              <thead className="text-left text-xs uppercase text-neutral-500">
                <tr><th className="w-8 p-1">#</th><th className="w-10 p-1" /><th className="p-1">Question</th><th className="p-1">Notes</th><th className="w-16 p-1 text-right">Time</th></tr>
              </thead>
              <tbody>
                {run.cases.map((c, i) => {
                  const res = results[i]
                  const status = activeIndex === i ? '🔄' : !res ? '⏳' : res.result.error ? '⚠️' : res.passed ? '✅' : '❌'
                  const notes = res ? rowNotes(res.result) : []
                  const claims = res?.result.judge?.unsupported_claims ?? []
                  return (
                    <FragmentRow key={i}>
                      <tr className={`cursor-pointer border-t hover:bg-neutral-50 ${expanded === i ? 'bg-neutral-50' : ''}`}
                          onClick={() => res && setExpanded(expanded === i ? null : i)}>
                        <td className="p-1 text-neutral-500">{i + 1}</td>
                        <td className="p-1" aria-label={`Result ${i + 1}`}>{status}</td>
                        <td className="p-1">{c.question}</td>
                        <td className="p-1 text-xs text-neutral-600">
                          {notes.join(', ')}
                          {claims.length > 0 && <span className="text-red-600">{notes.length ? ' · ' : ''}invented: {claims.length}</span>}
                        </td>
                        <td className="p-1 text-right text-xs text-neutral-500">{res ? `${res.result.latency_s}s` : ''}</td>
                      </tr>
                      {expanded === i && res && <ResultDetail c={c} r={res.result} />}
                    </FragmentRow>
                  )
                })}
              </tbody>
            </table>
          </section>
        )}

        {/* ---------- history ---------- */}
        <section className="rounded-lg border p-4">
          <h2 className="mb-2 text-lg font-semibold">Past runs</h2>
          {runs.length === 0 && <p className="text-sm text-neutral-500">No runs yet.</p>}
          <ul className="divide-y text-sm">
            {runs.map(r => (
              <li key={r.id} className="flex items-center gap-3 py-2">
                <button className="flex-1 text-left hover:underline" onClick={() => openRun(r.id)} disabled={driving}>
                  {r.name}
                </button>
                <span className="text-xs text-neutral-500">{r.done}/{r.total}</span>
                <span className="w-24 text-xs">{r.summary ? `accuracy ${pct(r.summary.accuracy)}` : ''}</span>
                <span className="w-20 rounded bg-neutral-100 px-2 py-0.5 text-center text-xs">{r.status}</span>
                <button className="text-xs text-neutral-400 hover:text-red-600" onClick={() => onDeleteRun(r.id)}
                        disabled={driving} aria-label={`Delete run ${r.name}`}>delete</button>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  )
}

function FragmentRow({ children }: { children: React.ReactNode }) {
  return <>{children}</>
}

function SummaryCards({ summary }: { summary: EvalSummary }) {
  const cards: [string, string, string][] = [
    ['Accuracy', pct(summary.accuracy), 'fact questions answered correctly'],
    ['Invented answers', pct(summary.hallucination_rate), summary.judged ? 'claims not backed by the documents' : 'judge off: refusals missing only'],
    ['Says "not found"', pct(summary.abstention_recall), 'when the answer is not in the documents'],
    ['False refusals', String(summary.false_refusals), 'said "not found" but the answer exists'],
    ['Citation', pct(summary.citation_rate), 'cited the expected file'],
    ['Median time', summary.median_latency_s == null ? '–' : `${summary.median_latency_s}s`, 'per question'],
  ]
  const cats = Object.entries(summary.by_category)
  return (
    <div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-6">
        {cards.map(([label, value, hint]) => (
          <div key={label} className="rounded border p-2">
            <div className="text-xs text-neutral-500">{label}</div>
            <div className="text-xl font-semibold">{value}</div>
            <div className="text-[11px] leading-tight text-neutral-500">{hint}</div>
          </div>
        ))}
      </div>
      {cats.length > 1 && (
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {cats.map(([cat, s]) => (
            <span key={cat} className="rounded bg-neutral-100 px-2 py-0.5">{cat.replace(/_/g, ' ')}: {s.correct}/{s.total}</span>
          ))}
        </div>
      )}
      {summary.errors > 0 && <p className="mt-1 text-xs text-amber-700">{summary.errors} question(s) errored and are excluded from the scores.</p>}
    </div>
  )
}

function ResultDetail({ c, r }: { c: EvalCase; r: EvalResultRow['result'] }) {
  return (
    <tr className="bg-neutral-50">
      <td />
      <td colSpan={4} className="space-y-2 p-2 pb-4 text-sm">
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <div className="text-xs font-semibold uppercase text-neutral-500">Answer</div>
            <div className="whitespace-pre-wrap rounded border bg-white p-2">{r.answer || <em className="text-neutral-400">(empty answer)</em>}</div>
          </div>
          <div>
            <div className="text-xs font-semibold uppercase text-neutral-500">Expected</div>
            <div className="whitespace-pre-wrap rounded border bg-white p-2">
              {c.expect.should_abstain ? <em>Should say it is not in the documents. </em> : null}{c.expect.reference}
            </div>
          </div>
        </div>
        {r.judge && (
          <div>
            <span className="text-xs font-semibold uppercase text-neutral-500">Judge: </span>
            {r.judge.correct ? 'correct' : 'not correct'} · {r.judge.faithful ? 'backed by the documents' : 'contains unsupported claims'}
            <div className="text-neutral-700">{r.judge.reason}</div>
            {r.judge.unsupported_claims.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-red-700">
                {r.judge.unsupported_claims.map((cl, k) => <li key={k}>{cl}</li>)}
              </ul>
            )}
          </div>
        )}
        {r.judge_error && <div className="text-amber-700">Judge error: {r.judge_error}</div>}
        {r.error && <div className="text-red-700">Error: {r.error}</div>}
        <div className="text-xs text-neutral-600">
          Tools: {r.tools_used.join(', ') || 'none'} · Sources: {r.sources.join(', ') || 'none'}
          {r.rules?.notes.length ? ` · Checks: ${r.rules.notes.join(', ')}` : ''}
        </div>
      </td>
    </tr>
  )
}
