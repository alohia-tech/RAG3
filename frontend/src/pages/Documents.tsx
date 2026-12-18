import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import { api, uploadDocument, type Doc } from '@/lib/api'
import { supabase } from '@/lib/supabase'
import TopNav from '@/components/TopNav'

const STATUS_BADGE: Record<Doc['status'], string> = {
  pending:    'bg-neutral-200 text-neutral-700',
  processing: 'bg-amber-100 text-amber-800',
  completed:  'bg-green-100 text-green-800',
  failed:     'bg-red-100 text-red-800',
}

const META_BADGE: Record<Doc['metadata_status'], string> = {
  pending:   'bg-neutral-100 text-neutral-500',
  extracted: 'bg-indigo-50 text-indigo-700',
  failed:    'bg-red-50 text-red-600',
  skipped:   'bg-neutral-100 text-neutral-400',
}

const TYPE_COLOURS: Record<string, string> = {
  resume:   'bg-blue-100 text-blue-800',
  policy:   'bg-purple-100 text-purple-800',
  report:   'bg-orange-100 text-orange-800',
  contract: 'bg-yellow-100 text-yellow-800',
  article:  'bg-teal-100 text-teal-800',
  manual:   'bg-cyan-100 text-cyan-800',
  notes:    'bg-lime-100 text-lime-800',
  other:    'bg-neutral-100 text-neutral-700',
}

const toDoc = (r: Record<string, unknown>): Doc => ({
  id:              r.id as string,
  filename:        r.filename as string,
  status:          r.status as Doc['status'],
  error:           (r.error as string | null) ?? null,
  chunk_count:     (r.chunk_count as number) ?? 0,
  size_bytes:      (r.size_bytes as number | null) ?? null,
  created_at:      r.created_at as string,
  document_type:   (r.document_type as string | null) ?? null,
  topics:          (r.topics as string[]) ?? [],
  doc_date:        (r.doc_date as string | null) ?? null,
  language:        (r.language as string | null) ?? null,
  metadata:        (r.metadata as Doc['metadata']) ?? {},
  metadata_status: (r.metadata_status as Doc['metadata_status']) ?? 'pending',
})

export default function Documents() {
  const [docs, setDocs]           = useState<Doc[]>([])
  const [error, setError]         = useState<string | null>(null)
  const [notices, setNotices]     = useState<string[]>([])
  const [dragging, setDragging]   = useState(false)
  const [uploading, setUploading] = useState(false)
  const [confirmId, setConfirmId] = useState<string | null>(null)
  const [filterType, setFilterType] = useState('')
  const [reextractingId, setReextractingId] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => setDocs(await api<Doc[]>('/api/documents')), [])

  useEffect(() => {
    load().catch((e) => setError(String(e)))
    const channel = supabase
      .channel('documents-status')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'documents' }, (p) => {
        if (p.eventType === 'DELETE') {
          const id = (p.old as { id?: string }).id
          if (id) setDocs((d) => d.filter((x) => x.id !== id))
        } else {
          const doc = toDoc(p.new)
          setDocs((d) => (d.some((x) => x.id === doc.id) ? d.map((x) => (x.id === doc.id ? doc : x)) : [doc, ...d]))
        }
      })
      .subscribe()
    return () => { supabase.removeChannel(channel) }
  }, [load])

  const inProgress = docs.some((d) => d.status === 'pending' || d.status === 'processing')
  useEffect(() => {
    if (!inProgress) return
    const t = setInterval(() => load().catch(() => {}), 4000)
    return () => clearInterval(t)
  }, [inProgress, load])

  async function upload(files: FileList | File[]) {
    setError(null); setNotices([]); setUploading(true)
    for (const file of Array.from(files)) {
      try {
        const { document: doc, message } = await uploadDocument(file)
        setDocs((d) => (d.some((x) => x.id === doc.id) ? d.map((x) => (x.id === doc.id ? doc : x)) : [doc, ...d]))
        setNotices((n) => [...n, `${file.name}: ${message}`])
      } catch (e) {
        setError(`${file.name}: ${e instanceof Error ? e.message : String(e)}`)
      }
    }
    setUploading(false)
  }

  function onDrop(e: DragEvent) {
    e.preventDefault(); setDragging(false)
    if (e.dataTransfer.files.length) upload(e.dataTransfer.files)
  }

  async function remove(id: string) {
    setConfirmId(null)
    try {
      await api(`/api/documents/${id}`, { method: 'DELETE' })
      setDocs((d) => d.filter((x) => x.id !== id))
    } catch (e) { setError(String(e)) }
  }

  async function reextract(id: string) {
    setReextractingId(id)
    try {
      const doc = await api<Doc>(`/api/documents/${id}/metadata`, { method: 'POST' })
      setDocs((d) => d.map((x) => (x.id === doc.id ? doc : x)))
      setNotices((n) => [...n, `Re-extracted metadata for ${doc.filename}`])
    } catch (e) { setError(String(e)) }
    setReextractingId(null)
  }

  const allTypes = Array.from(new Set(docs.map((d) => d.document_type).filter(Boolean) as string[])).sort()
  const visible = filterType ? docs.filter((d) => d.document_type === filterType) : docs

  return (
    <div className="flex h-screen flex-col">
      <TopNav />
      <main className="mx-auto w-full max-w-3xl flex-1 overflow-y-auto p-6">
        {/* Upload zone */}
        <div
          data-testid="dropzone"
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          onClick={() => input.current?.click()}
          className={`cursor-pointer rounded-lg border-2 border-dashed p-10 text-center text-sm ${dragging ? 'border-blue-500 bg-blue-50' : 'border-neutral-300'}`}
        >
          {uploading ? 'Uploading…' : 'Drag and drop .pdf, .docx, .html, .md or .txt files here, or click to choose'}
          <input ref={input} type="file" accept=".md,.txt,.pdf,.docx,.html,.htm" multiple hidden
            onChange={(e) => e.target.files && upload(e.target.files)} />
        </div>

        {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
        {notices.map((n) => (
          <p key={n} data-testid="upload-notice" className="mt-3 rounded bg-blue-50 px-3 py-2 text-sm text-blue-800">{n}</p>
        ))}

        {/* Filter bar */}
        {allTypes.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-2 text-xs">
            <button
              onClick={() => setFilterType('')}
              className={`rounded-full px-3 py-1 ${!filterType ? 'bg-neutral-800 text-white' : 'bg-neutral-100 text-neutral-700'}`}
            >All</button>
            {allTypes.map((t) => (
              <button
                key={t}
                onClick={() => setFilterType(t === filterType ? '' : t)}
                className={`rounded-full px-3 py-1 ${filterType === t ? 'bg-neutral-800 text-white' : (TYPE_COLOURS[t] ?? 'bg-neutral-100 text-neutral-700')}`}
              >{t}</button>
            ))}
          </div>
        )}

        {/* Document list */}
        <ul className="mt-4 divide-y rounded-lg border" aria-label="Documents">
          {visible.length === 0 && <li className="p-4 text-sm text-neutral-500">No documents.</li>}
          {visible.map((d) => (
            <li key={d.id} className="p-3 text-sm">
              <div className="flex items-start gap-2">
                {/* Type badge */}
                {d.document_type && (
                  <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-xs font-medium ${TYPE_COLOURS[d.document_type] ?? 'bg-neutral-100 text-neutral-600'}`}>
                    {d.document_type}
                  </span>
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 truncate">
                    <span className="truncate font-medium">{d.filename}</span>
                    {d.doc_date && <span className="shrink-0 text-xs text-neutral-400">{d.doc_date}</span>}
                    {d.language && <span className="shrink-0 text-xs text-neutral-400 uppercase">{d.language}</span>}
                  </div>
                  {/* Summary */}
                  {d.metadata?.summary && (
                    <p className="mt-0.5 text-xs text-neutral-500 line-clamp-2">{d.metadata.summary}</p>
                  )}
                  {/* Topic chips */}
                  {d.topics.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {d.topics.map((t) => (
                        <span key={t} className="rounded bg-neutral-100 px-1.5 py-0.5 text-xs text-neutral-600">{t}</span>
                      ))}
                    </div>
                  )}
                  {/* Status line */}
                  <div className="mt-1 flex items-center gap-2 text-xs text-neutral-400">
                    <span className={`rounded px-1.5 py-0.5 ${STATUS_BADGE[d.status]}`}>{d.status}</span>
                    {d.status === 'completed' && <span>{d.chunk_count} chunks</span>}
                    <span className={`rounded px-1.5 py-0.5 ${META_BADGE[d.metadata_status]}`}>
                      meta: {d.metadata_status}
                    </span>
                    {d.status === 'failed' && d.error && <span className="text-red-500 truncate">{d.error}</span>}
                  </div>
                </div>
                {/* Actions */}
                <div className="flex shrink-0 flex-col gap-1">
                  {d.status === 'completed' && (
                    <button
                      className="rounded border px-2 py-0.5 text-xs hover:bg-neutral-50"
                      disabled={reextractingId === d.id}
                      onClick={() => reextract(d.id)}
                    >{reextractingId === d.id ? '…' : 'Re-extract'}</button>
                  )}
                  {confirmId === d.id ? (
                    <span className="flex gap-1">
                      <button className="rounded bg-red-600 px-2 py-0.5 text-xs text-white" onClick={() => remove(d.id)}>Confirm</button>
                      <button className="rounded border px-2 py-0.5 text-xs" onClick={() => setConfirmId(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button className="rounded border px-2 py-0.5 text-xs" onClick={() => setConfirmId(d.id)}>Delete</button>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      </main>
    </div>
  )
}
