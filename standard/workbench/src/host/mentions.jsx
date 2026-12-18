import { NodeViewWrapper, Node, Extension } from '@tiptap/react'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { Table2, FileText, Database, ChartColumn } from 'lucide-react'
import { NativeChatPromptPill } from '@orca/components/native-chat/composer/editor/NativeChatPromptPill'
import { useAppStore, get, refToken } from '../store'

// Orca's atomic mention node preserves caret, clipboard and undo behavior. Its id is an asset id.
export const botMentionToken = (target) => refToken(target.id)
export const botClientMentionToken = botMentionToken
export function splitBotMentions(text) {
  const parts = []
  let at = 0
  for (const m of text.matchAll(/⟪(\w+)⟫/g)) {
    if (at < m.index) parts.push(text.slice(at, m.index))
    const a = get().data?.byId[m[1]]
    parts.push({ id: m[1], name: a?.name ?? '引用不可用' })
    at = m.index + m[0].length
  }
  if (at < text.length) parts.push(text.slice(at))
  return parts
}
export function NativeChatBotMentionPill({ node, selected }) {
  const asset = useAppStore((s) => s.data.byId[node.attrs.id])
  const icon = { doc: FileText, schema: Database, report: ChartColumn }[asset?.type] || Table2
  return (
    <NodeViewWrapper
      as="span"
      className="mention"
      data-asset={node.attrs.id}
      contentEditable={false}
    >
      <NativeChatPromptPill
        icon={icon}
        label={'@' + (asset?.name || '引用不可用')}
        selected={selected}
        muted={!asset || asset.blocked}
        title={asset ? asset.file + ' · v' + asset.version : '非当前项目资料'}
      />
    </NodeViewWrapper>
  )
}
export function NativeChatFileReferencePill({ node, selected }) {
  return (
    <NodeViewWrapper as="span" contentEditable={false}>
      <NativeChatPromptPill icon={FileText} label={node.attrs.token} selected={selected} muted />
    </NodeViewWrapper>
  )
}
export const parseAgentSessionInteractionCommand = () => null
export const NativeChatAgentReference = Node.create({
  name: 'nativeChatAgentReference',
  group: 'inline',
  inline: true,
  atom: true,
  addAttributes: () => ({
    label: { default: '' },
    address: { default: '' },
    hostKey: { default: '' }
  }),
  renderHTML: ({ node }) => ['span', { 'data-reference': node.attrs.address }, node.attrs.label]
})
export function insertAgentReferences(editor, targets) {
  editor.commands.insertContent(targets.map((x) => x.label).join(' '))
}
// Offer field-oriented inline code highlighting in place of the terminal language palette.
export const NativeChatComposerMarkdown = Extension.create({
  name: 'dataagentFieldNames',
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey('dataagentFields'),
        props: {
          decorations(state) {
            const marks = []
            state.doc.descendants((node, pos) => {
              if (node.isText)
                for (const m of node.text.matchAll(/`[^`\n]+`/g))
                  marks.push(
                    Decoration.inline(pos + m.index, pos + m.index + m[0].length, {
                      class: 'field-code'
                    })
                  )
            })
            return DecorationSet.create(state.doc, marks)
          }
        }
      })
    ]
  }
})
export const useNativeChatComposerMarkdown = () => null
