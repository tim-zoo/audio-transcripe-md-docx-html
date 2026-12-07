export type Turn = { id: string; time: string; speaker: string; text: string }
export type Recording = { id: string; title: string; notes: string[]; turns: Turn[] }
export type SpeakerState = { names: Record<string, string>; assignments: Record<string, string> }

export function speakerKey(label: string) {
  return "original:" + label
}

export const PENDING_SPEAKER = speakerKey("发言人待核")
export const speakerStorageKey = (recording: Recording) => "audio-transcribe:v1:speakers:" + recording.id

function originalNames(recording: Recording) {
  return Object.fromEntries(recording.turns.map((row) => [speakerKey(row.speaker), row.speaker]))
}

export function loadSpeakers(recording: Recording): SpeakerState {
  const names: SpeakerState["names"] = originalNames(recording)
  const assignments: SpeakerState["assignments"] = {}
  let entry
  try {
    entry = JSON.parse(localStorage.getItem(speakerStorageKey(recording)) ?? "null")
  } catch {
    return { names, assignments }
  }
  if (!entry || entry.version !== 1) return { names, assignments }

  for (const id of Object.keys(names)) {
    const saved = entry.names?.[id]
    if (typeof saved === "string" && saved.trim() && saved.length <= 80) names[id] = saved
  }
  for (const row of recording.turns) {
    const id = entry.assignments?.[row.id]
    if (typeof id !== "string" || id === speakerKey(row.speaker)) continue
    if (!Object.hasOwn(names, id)) {
      const custom = entry.names?.[id]
      if (!/^custom:\d+$/.test(id) || typeof custom !== "string" || !custom.trim() || custom.length > 80) continue
      names[id] = custom
    }
    assignments[row.id] = id
  }
  return { names, assignments }
}

export function storeSpeakers(recording: Recording, state: SpeakerState) {
  try {
    localStorage.setItem(speakerStorageKey(recording), JSON.stringify({ version: 1, ...state }))
    return true
  } catch {
    return false
  }
}

export function speakerId(turn: Turn, state: SpeakerState) {
  return state.assignments[turn.id] ?? speakerKey(turn.speaker)
}

export function editSpeaker(
  recording: Recording, state: SpeakerState, turn: Turn, name: string, picked: string | null, single: boolean,
): SpeakerState {
  const names = { ...state.names }
  const assignments = { ...state.assignments }
  const current = speakerId(turn, state)
  const text = name.trim()
  const matching = Object.keys(names).filter((id) => names[id] === text)
  let target = picked ?? (text === names[current] ? current : matching.length === 1 ? matching[0] : null)
  if (!target && !single) {
    names[current] = text
    return { names, assignments }
  }
  if (!target) {
    let index = 1
    while (Object.hasOwn(names, "custom:" + index)) index++
    target = "custom:" + index
    names[target] = text
  }
  if (target !== current) {
    const affected = single ? [turn] : recording.turns.filter((row) => speakerId(row, state) === current)
    for (const row of affected) {
      if (speakerKey(row.speaker) === target) delete assignments[row.id]
      else assignments[row.id] = target
    }
    if (current.startsWith("custom:") && !Object.values(assignments).includes(current)) delete names[current]
  }
  return { names, assignments }
}
