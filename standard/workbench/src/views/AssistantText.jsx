import { Children, memo } from 'react'
import { compiler } from 'markdown-to-jsx'

// Model output must never load resources or navigate the app. The desktop
// shell blocks new windows, so keep web addresses selectable for copying.
function Address({ children, href }) {
  if (!/^https?:\/\//i.test(href || '')) return children
  return (
    <span className="chat-address">
      {children}
      {Children.toArray(children).join('') !== href && <span> ({href})</span>}
    </span>
  )
}
const options = {
  forceBlock: true,
  disableAutoLink: true,
  disableParsingRawHTML: true,
  overrides: {
    img: ({ alt }) => alt || null,
    a: Address,
    table: ({ children }) => (
      <div className="chat-table scroll">
        <table>{children}</table>
      </div>
    )
  }
}

export const AssistantText = memo(function AssistantText({ text }) {
  if (!text) return null
  let content
  try {
    content = compiler(text, options)
  } catch {
    content = <p>{text}</p>
  }
  return <div className="assistant-text">{content}</div>
})
