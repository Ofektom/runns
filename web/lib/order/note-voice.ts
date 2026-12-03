/**
 * The voice note for the agent, recorded on the items step before the order exists on the
 * server. Held in memory and uploaded on the location step, right after the order is created
 * (`draft.noteVoice` remembers there is one; after a reload the customer records it again).
 */
let pending: { audio: Blob; seconds: number } | null = null;

export function setNoteVoice(audio: Blob | null, seconds = 0): void {
  pending = audio ? { audio, seconds } : null;
}

export function noteVoice(): { audio: Blob; seconds: number } | null {
  return pending;
}
