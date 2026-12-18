// Resolve only the product boundary. Relative imports inside Orca resolve to the original files.
import { resolve, basename, relative } from 'node:path'

const orca = resolve('vendor/orca')
const renderer = resolve(orca, 'src/renderer/src')
const host = {
  'i18n use-translate state-equality-core frame-drawn-desktop-created-tabs webview-drag-passthrough webview-registry browser-client-page-renderer-installation':
    'host/platform.js',
  'tab-group-layout-owner-commands tab-move-to-pane-column bot-home-tab-order web-runtime-tab-move-mirror actions':
    'host/layout.js',
  'TabGroupPanel TabLeadingIcon': 'shell/Panes.jsx',
  'BotHomeChat TeammateViewingRow': 'shell/ProjectOverlay.jsx',
  'native-chat-composer-draft-memory native-chat-draft-views native-chat-launch-draft-source native-chat-composer-draft-store native-chat-prompt-card-draft-handoff':
    'host/drafts.js',
  'bot-mention-context NativeChatBotMentionPill NativeChatFileReferencePill native-chat-agent-reference agent-session-interaction-mode native-chat-composer-markdown use-native-chat-composer-markdown':
    'host/mentions.jsx'
}
const boundaries = new Map(
  Object.entries(host).flatMap(([keys, file]) =>
    keys.split(' ').map((k) => [k, resolve('src', file)])
  )
)

export const orcaHost = {
  name: 'dataagent-orca-host',
  setup(build) {
    build.onResolve({ filter: /^(?:@\/|@orca\/|@shared\/|\.)/ }, (args) => {
      const name = args.path
      const target = name.startsWith('@/')
        ? resolve(renderer, name.slice(2))
        : name.startsWith('@orca/')
          ? resolve(renderer, name.slice(6))
          : name.startsWith('@shared/')
            ? resolve(orca, 'src/shared', name.slice(8))
            : resolve(args.resolveDir, name)
      if (!target.startsWith(orca + '/')) return
      const key = relative(renderer, target)
      if (key === 'store' || key === 'store/index') return { path: resolve('src/store.js') }
      const adapter = boundaries.get(basename(target))
      if (adapter) return { path: adapter }
      if (!name.startsWith('.'))
        return build.resolve(target, { kind: args.kind, resolveDir: args.resolveDir })
    })
  }
}
