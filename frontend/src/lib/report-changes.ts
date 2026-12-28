// Gains and losses in an agent's report. A report is Markdown, which has no
// colour, so the agent marks a change with ▲ or ▼ and the screen draws it as
// the market pages do. The mark is asked for, never guessed from a sign: a
// "+15%" of spending is not a gain.

interface Node {
  type: string
  value?: string
  tagName?: string
  properties?: Record<string, unknown>
  children?: Node[]
}

const SIGN = '[+\\-−]?'
const NUMBER = '\\d(?:[\\d.,]*\\d)?'
const CURRENCY = '(?:(?:[A-Z]{1,3})?[$€£¥]|[A-Z]{3})'
// "▲ +3,00%", "▼ -R$ 30,00" or "▲ +R$ 72,99 (+0,03%)".
const CHANGE = new RegExp(
  `([▲▼])\\s*(${SIGN}\\s?(?:${CURRENCY}\\s?)?${SIGN}${NUMBER}(?:\\s?%)?(?:\\s\\(${SIGN}${NUMBER}\\s?%\\))?)`,
  'g',
)

const SKIPPED = new Set(['code', 'pre', 'a'])

function split(text: string): Node[] | null {
  const parts: Node[] = []
  let last = 0
  for (const match of text.matchAll(CHANGE)) {
    const up = match[1] === '▲'
    const isZero = !/[1-9]/.test(match[2])
    // A mark that contradicts its own sign says nothing sure: left as written.
    if (isZero || (up ? /[-−]/ : /\+/).test(match[2])) continue
    parts.push(
      { type: 'text', value: text.slice(last, match.index) },
      {
        type: 'element', tagName: 'span', properties: { dataChange: up ? 'up' : 'down' },
        children: [{ type: 'text', value: match[2] }],
      },
    )
    last = match.index + match[0].length
  }
  if (parts.length === 0) return null
  return [...parts, { type: 'text', value: text.slice(last) }].filter((node) => node.value !== '')
}

function walk(node: Node): void {
  if (!node.children || SKIPPED.has(node.tagName ?? '')) return
  node.children = node.children.flatMap((child) => {
    if (child.type === 'text') return split(child.value ?? '') ?? [child]
    walk(child)
    return [child]
  })
}

/** A rehype plugin: each marked change becomes a `<span data-change>`. */
export function rehypeChanges() {
  return (tree: Node) => walk(tree)
}
