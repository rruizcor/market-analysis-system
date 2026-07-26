/** The three ways a buyer can hand over a wishlist. */
import { useRef, useState } from 'react'

import type { ImportSource } from '../types'

const TABS: { id: ImportSource; label: string; hint: string }[] = [
  {
    id: 'manual',
    label: 'Paste',
    hint: 'One item per line. Marketplace links work too — paste a Poshmark or Depop URL and the product name is read from it.',
  },
  { id: 'csv', label: 'CSV', hint: 'Upload an export with a title column. Price and quantity are used when present.' },
  {
    id: 'amazon_public',
    label: 'Amazon wishlist',
    hint: 'Paste the share link for a wishlist you have made public. Nothing is read from your account.',
  },
]

const PLACEHOLDER = `Lululemon Align leggings, size 6, black, under $60
Dr Martens 1460 boots size 8 black
https://poshmark.com/listing/Patagonia-Better-Sweater-Medium-Grey-5f3a1b2c3d4e5f6a7b8c9d0e`

export function ImportPanel({
  onSubmit,
  busy,
}: {
  onSubmit: (input: { source: ImportSource; text?: string; url?: string }) => void
  busy: boolean
}) {
  const [source, setSource] = useState<ImportSource>('manual')
  const [text, setText] = useState('')
  const [url, setUrl] = useState('')
  const [fileName, setFileName] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  const active = TABS.find((tab) => tab.id === source) ?? TABS[0]!
  const ready = source === 'amazon_public' ? url.trim().length > 0 : text.trim().length > 0

  function handleFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    setFileName(file.name)
    // Read locally; the CSV contents are posted as text, never uploaded as a file.
    file.text().then(setText)
  }

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!ready || busy) return
    onSubmit(source === 'amazon_public' ? { source, url: url.trim() } : { source, text })
  }

  return (
    <form
      onSubmit={submit}
      className="rounded-2xl border border-black/[0.07] bg-white p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]"
    >
      <div className="mb-4 flex gap-1 rounded-lg bg-[#f4f3f0] p-1">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            data-testid={`tab-${tab.id}`}
            onClick={() => setSource(tab.id)}
            className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
              source === tab.id
                ? 'bg-white text-ink shadow-sm'
                : 'text-ink-soft hover:text-ink'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <p className="mb-3 text-xs leading-relaxed text-ink-faint">{active.hint}</p>

      {source === 'manual' && (
        <textarea
          data-testid="paste-input"
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={6}
          placeholder={PLACEHOLDER}
          className="w-full resize-y rounded-lg border border-black/10 bg-[#fdfdfc] px-3 py-2 font-mono text-xs leading-relaxed text-ink placeholder:text-ink-faint/60 focus:border-sage-500 focus:outline-none focus:ring-1 focus:ring-sage-500"
        />
      )}

      {source === 'csv' && (
        <div>
          <input
            ref={fileInput}
            type="file"
            accept=".csv,text/csv"
            data-testid="csv-input"
            onChange={handleFile}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            className="w-full rounded-lg border border-dashed border-black/15 bg-[#fdfdfc] px-3 py-6 text-xs text-ink-soft hover:border-sage-500 hover:text-ink"
          >
            {fileName ? `Selected: ${fileName}` : 'Choose a CSV file'}
          </button>
          {text && (
            <p className="mt-2 text-[11px] text-ink-faint">
              {text.split('\n').filter(Boolean).length - 1} data rows read.
            </p>
          )}
        </div>
      )}

      {source === 'amazon_public' && (
        <input
          type="url"
          data-testid="amazon-input"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="https://www.amazon.com/hz/wishlist/ls/XXXXXXXX"
          className="w-full rounded-lg border border-black/10 bg-[#fdfdfc] px-3 py-2 text-sm text-ink placeholder:text-ink-faint/60 focus:border-sage-500 focus:outline-none focus:ring-1 focus:ring-sage-500"
        />
      )}

      <button
        type="submit"
        data-testid="submit"
        disabled={!ready || busy}
        className="mt-4 w-full rounded-lg bg-ink px-4 py-2.5 text-sm font-medium text-white transition disabled:cursor-not-allowed disabled:bg-ink/25"
      >
        {busy ? 'Searching marketplaces…' : 'Find the best prices'}
      </button>
    </form>
  )
}
