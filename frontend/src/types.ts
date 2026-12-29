export interface Settings {
  voice: string
  speed: number
  last_article_id: number | null
}

export interface Voice {
  id: string
  name: string
}

export interface Token {
  text: string
  start: number
  end: number
  word: boolean
  stressed: string | null
  scope: 'local' | 'global' | null
}

export interface Sentence {
  index: number
  text: string
  start: number
  end: number
  tokens: Token[]
}

export interface Article {
  id: number
  title: string
  text: string
  position: number
  revision: number
  cleanup_revision: string | null
  cleanup_at: string | null
  sentences: Sentence[]
}

export interface ArticleSummary {
  id: number
  title: string
  preview: string
  position: number
  sentence_count: number
  updated_at: string
}

export interface DictionaryEntry {
  word: string
  stressed: string
}

export interface PronunciationEntry {
  id: number
  source: string
  replacement: string
}
