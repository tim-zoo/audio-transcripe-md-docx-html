import { useEffect, useRef, useState, type FormEvent, type CSSProperties, type ComponentProps } from "react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  editSpeaker, loadSpeakers, PENDING_SPEAKER, speakerId, speakerStorageKey, storeSpeakers,
  type SpeakerState, type Recording, type Turn,
} from "./speakers"

function SpeakerButton(
  { speaker, index, children, ...props }: ComponentProps<"button"> & { speaker: string; index: number },
) {
  const hue = (220 + 137.508 * index) % 360
  return (
    <Badge variant="secondary" className="speaker-badge" data-speaker={speaker}
      style={{ "--speaker-hue": hue } as CSSProperties}
      data-pending={speaker === PENDING_SPEAKER || undefined} asChild>
      <button type="button" {...props}>
        <span className="speaker-dot" aria-hidden="true" />
        <span className="speaker-name">{children}</span>
      </button>
    </Badge>
  )
}

type EditSession = { turn: Turn; trigger: HTMLButtonElement }

function SpeakerEditor({ recording, state, session, onSave, onClose }: {
  recording: Recording
  state: SpeakerState
  session: EditSession
  onSave: (name: string, picked: string | null, single: boolean) => void
  onClose: () => void
}) {
  const { turn, trigger } = session
  const current = speakerId(turn, state)
  const [draft, setDraft] = useState(state.names[current])
  const [picked, setPicked] = useState<string | null>(current)
  const [single, setSingle] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const count = recording.turns.filter((row) => speakerId(row, state) === current).length

  function submit(event: FormEvent) {
    event.preventDefault()
    if (draft.trim()) onSave(draft, picked, single)
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto bg-card p-5 sm:max-w-md sm:p-6"
        showCloseButton={false}
        onOpenAutoFocus={(event) => { event.preventDefault(); input.current?.focus(); input.current?.select() }}
        onCloseAutoFocus={(event) => { event.preventDefault(); trigger.focus({ preventScroll: true }) }}>
        <DialogHeader>
          <DialogTitle>修改发言人</DialogTitle>
          <DialogDescription className="wrap-anywhere">{recording.title} · {turn.time}</DialogDescription>
        </DialogHeader>
        <form className="grid min-w-0 gap-5" onSubmit={submit}>
          <div className="grid min-w-0 gap-2.5">
            <Label htmlFor="speaker-name">发言人名称</Label>
            <Input id="speaker-name" ref={input} value={draft} maxLength={80} autoComplete="off" required
              onChange={(event) => { setDraft(event.target.value); setPicked(null) }} />
            <div role="group" aria-label="选择已有发言人" className="flex min-w-0 flex-wrap gap-2">
              {Object.entries(state.names).map(([id, name], index) => (
                <SpeakerButton key={id} speaker={id} index={index} aria-pressed={picked === id}
                  onClick={() => { setDraft(name); setPicked(id) }}>{name}</SpeakerButton>
              ))}
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label className="w-fit cursor-pointer gap-2.5" htmlFor="speaker-single">
              <input className="size-4 shrink-0 cursor-pointer accent-current" type="checkbox" id="speaker-single"
                checked={single} onChange={(event) => setSingle(event.target.checked)} aria-describedby="speaker-scope" />
              仅修改此处
            </Label>
            <p id="speaker-scope" className="wrap-anywhere text-sm leading-5 text-muted-foreground" aria-live="polite">
              {single ? "只更新这条转录记录。" : "更新本段录音中“" + state.names[current] + "”的 " + count + " 条记录。"}
            </p>
          </div>
          <DialogFooter className="grid grid-cols-2 gap-2 sm:flex">
            <Button type="button" variant="outline" onClick={onClose}>取消</Button>
            <Button type="submit" disabled={!draft.trim()}>保存</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function Transcript({ recording }: { recording: Recording }) {
  const [state, setState] = useState(() => loadSpeakers(recording))
  const [editing, setEditing] = useState<EditSession | null>(null)
  const [storageError, setStorageError] = useState(false)
  const speakerIndices = new Map(Object.keys(state.names).map((id, index) => [id, index]))

  useEffect(() => {
    function refresh(event: StorageEvent) {
      if (event.key === speakerStorageKey(recording)) setState(loadSpeakers(recording))
    }
    window.addEventListener("storage", refresh)
    return () => window.removeEventListener("storage", refresh)
  }, [recording])

  return (
    <>
      {recording.turns.length > 0 && (
        <ol className="turn-list">
          {recording.turns.map((turn) => {
            const id = speakerId(turn, state)
            return (
              <li key={turn.id} id={turn.id} data-turn={turn.id} className="turn-row">
                <div className="turn-meta">
                  <span className="turn-time" data-time>{turn.time}</span>
                  <SpeakerButton speaker={id} index={speakerIndices.get(id) ?? 0} aria-haspopup="dialog"
                    title="修改发言人" onClick={(event) => setEditing({ turn, trigger: event.currentTarget })}>
                    {state.names[id]}
                  </SpeakerButton>
                </div>
                <p className="turn-text" data-text>{turn.text}</p>
              </li>
            )
          })}
        </ol>
      )}
      {editing && <SpeakerEditor session={editing} recording={recording} state={state}
        onClose={() => setEditing(null)} onSave={(name, picked, single) => {
          const updated = editSpeaker(recording, state, editing.turn, name, picked, single)
          setStorageError(!storeSpeakers(recording, updated))
          setState(updated)
          setEditing(null)
        }} />}
      {storageError && <p className="storage-error" role="alert">本页已更新，浏览器未能保存修改。</p>}
    </>
  )
}
