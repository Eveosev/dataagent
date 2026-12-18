export type ProjectReference = {
  id: string
  path: string
  name: string
  version: number
  origin: string
  type: string
}

export function rankedReferences(
  query: string | null,
  assets: ProjectReference[],
  files: readonly string[]
): readonly string[] {
  if (query === null || !assets.length) {
    return files
  }
  const needle = query.trim().normalize('NFC').toLocaleLowerCase()
  const matches = assets.filter((item) => {
    const label = [item.name, item.origin === 'fde' ? 'FDE' : '', '数据', '资料'].join(' ')
    return label.normalize('NFC').toLocaleLowerCase().includes(needle)
  })
  // An empty @ should still leave native file and folder suggestions in sight.
  const refs = matches.slice(0, needle ? 14 : 4).map((item) => item.path)
  if (!refs.length) {
    return files
  }
  return Array.from(new Set([...refs, ...files]))
}

/** A content frame supplies ids, never text to paste or send to a provider. */
export function referenceDraft(picks: unknown, assets: ProjectReference[]): string | undefined {
  if (!Array.isArray(picks) || picks.length > 100) {
    throw new Error('请选择当前项目中的资料。')
  }
  if (!picks.length) {
    return undefined
  }
  return picks
    .map((pick: unknown) => {
      if (pick && typeof pick === 'object' && 'id' in pick && 'version' in pick) {
        const ref = assets.find((a) => a.id === pick.id && a.version === pick.version)
        if (ref) {
          return `@${/\s/.test(ref.path) ? JSON.stringify(ref.path) : ref.path} `
        }
      }
      throw new Error('资料版本或授权已变化，请刷新后重新选择。')
    })
    .join('')
}
