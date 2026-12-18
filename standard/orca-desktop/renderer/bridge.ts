import type { ProjectReference } from './references'

export type EditorAccess = { origin: string; capability: string; pid: string }

declare global {
  // oxlint-disable-next-line typescript-eslint/consistent-type-definitions -- declaration merging requires interface
  interface Window {
    projectData?: {
      onDisconnect(cb: (client: string) => void): () => void
      create(name: string): Promise<string>
      open(worktreeId: string): Promise<string>
      references(worktreeId: string): Promise<ProjectReference[]>
      attach(worktreeId: string, file: string, client: string): Promise<EditorAccess>
      visibility(worktreeId: string, file: string, client: string, visible: boolean): Promise<void>
      detach(worktreeId: string, file: string, client: string): Promise<void>
      registry(worktreeId: string, file: string, client: string): Promise<unknown>
    }
  }
}
export function bridge() {
  if (!window.projectData) {
    throw new Error('请在 DataAgent 本机窗口中打开。')
  }
  return window.projectData
}
export function friendlyError(error: unknown): string {
  return error instanceof Error
    ? error.message.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '')
    : '无法打开项目数据，请重试。'
}
