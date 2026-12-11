import type { SourceLanguage } from '../types/lesson'
import type { DictionarySelection } from '../types/dictionary'
import { tokenizeClickableText } from '../dictionary/tokenize'

interface ClickableTextProps {
  text: string
  sentence: string
  language: SourceLanguage
  libraryItemId?: string
  sentenceId?: number
  learnerId?: string
  onLookup: (
    selection: DictionarySelection,
    anchor: HTMLButtonElement,
  ) => void
  className?: string
}

export default function ClickableText({
  text,
  sentence,
  language,
  libraryItemId,
  sentenceId,
  learnerId,
  onLookup,
  className,
}: ClickableTextProps) {
  return <span className={className ? `wrap-anywhere ${className}` : 'wrap-anywhere'}>{tokenizeClickableText(text).map((token, index) => token.lexical ? (
    <button
      key={`${index}-${token.text}`}
      type="button"
      aria-label={`Look up ${token.text}`}
      onClick={(event) => {
        event.stopPropagation()
        onLookup({
          word: token.text,
          sentence,
          language,
          ...(libraryItemId && sentenceId && learnerId
            ? { libraryItemId, sentenceId, learnerId }
            : {}),
        }, event.currentTarget)
      }}
      className="rounded-sm text-start underline decoration-[#91aaa1] decoration-dotted underline-offset-4 hover:bg-[#e2eee9] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#176b5b]"
    >{token.text}</button>
  ) : <span key={`${index}-${token.text}`}>{token.text}</span>)}</span>
}
