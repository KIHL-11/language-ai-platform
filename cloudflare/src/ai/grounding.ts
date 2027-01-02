/** Port of `_ground_phrase` and `normalize_phrase` from backend/services/ai_chunks. */
import { casefold, isWordCharacter } from '../python-text'

const KEPT = (character: string) => isWordCharacter(character) || character === "'" || character === '’'

/** Folded characters and, for each, the code point offset it came from. */
function normalizedWithOffsets(source: string): { characters: string[]; offsets: number[] } {
  const characters: string[] = []
  const offsets: number[] = []
  let index = 0
  for (const original of source) {
    for (const folded of casefold(original.normalize('NFKC'))) {
      const character = KEPT(folded) ? folded : ' '
      if (character === ' ' && (characters.length === 0 || characters.at(-1) === ' ')) continue
      characters.push(character)
      offsets.push(index)
    }
    index += 1
  }
  if (characters.at(-1) === ' ') {
    characters.pop()
    offsets.pop()
  }
  return { characters, offsets }
}

/**
 * Finds `phrase` in `source` on word boundaries. Offsets are Python string
 * offsets (code points), half-open. Returns null when it is not grounded.
 */
export function groundPhrase(source: string, phrase: string): [number, number] | null {
  const wanted = [...casefold(phrase.normalize('NFKC')).replace(/[^\p{L}\p{N}_'’]+/gu, ' ').trim()]
  if (wanted.length === 0) return null
  const { characters, offsets } = normalizedWithOffsets(source)
  const isWord = (index: number) => characters[index] !== undefined && isWordCharacter(characters[index])
  for (let start = 0; start + wanted.length <= characters.length; start += 1) {
    if (wanted.every((character, index) => characters[start + index] === character) &&
        !isWord(start - 1) && !isWord(start + wanted.length)) {
      return [offsets[start]!, offsets[start + wanted.length - 1]! + 1]
    }
  }
  return null
}
