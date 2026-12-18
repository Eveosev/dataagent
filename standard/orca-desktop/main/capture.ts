type Request = {
  isMainFrame: boolean
  mediaTypes?: readonly string[]
  requestingUrl: string
  securityOrigin?: string
}

/** This clears the shell's first gate only. No stream is returned without a fresh window choice. */
export function canPickWindow(
  sender: number,
  request: Request,
  panel: { id: number; visible: boolean; origin: string }
): boolean {
  return (
    sender === panel.id &&
    panel.visible &&
    !request.isMainFrame &&
    request.mediaTypes?.length === 1 &&
    request.mediaTypes[0] === 'video' &&
    request.requestingUrl === `${panel.origin}/` &&
    request.securityOrigin?.replace(/\/$/, '') === panel.origin
  )
}
