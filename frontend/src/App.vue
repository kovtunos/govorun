<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ApiError, errorMessage, request } from './api'
import type { Article, ArticleSummary, Sentence, Settings, Token, Voice } from './types'
import { usePlayer } from './usePlayer'
import AppIcon from './components/AppIcon.vue'
import ThemePicker from './components/ThemePicker.vue'
import CleanupHistory from './components/CleanupHistory.vue'
import ModalShell from './components/ModalShell.vue'
import DictionaryPanel from './components/DictionaryPanel.vue'
import PronunciationDialog from './components/PronunciationDialog.vue'
import ScrollPosition from './components/ScrollPosition.vue'

const articles = ref<ArticleSummary[]>([])
const article = ref<Article | null>(null)
const voices = ref<Voice[]>([])
const voice = ref('xenia')
const speed = ref(1)
const query = ref('')
const loading = ref(true)
const libraryLoading = ref(false)
const busy = ref(false)
const error = ref('')
const mode = ref<'read' | 'edit'>('read')
const draftText = ref('')
const draftTitle = ref('')
const saving = ref(false)
const saveFailed = ref(false)
const titleTouched = ref(false)
const currentIndex = ref(0)
const following = ref(true)
const sidebarOpen = ref(false)
const dictionaryOpen = ref(false)
const deleting = ref(false)
type UndoPrompt = { id: number; revision: number; snapshot: string }
const undoPrompt = ref<UndoPrompt | null>(null)
type CleanupChange = { before: string; removed: string; after: string }
const cleanupChanges = ref<CleanupChange[] | null>(null)
const correction = ref<{ token: Token; articleId: number } | null>(null)
const correctionBusy = ref(false)
const reader = ref<HTMLElement>()
const articleContent = ref<HTMLElement>()
const textEditor = ref<HTMLTextAreaElement>()
const mobileMenu = ref<HTMLButtonElement>()
const sidebarClose = ref<HTMLButtonElement>()
const titleEditor = ref<HTMLInputElement>()
const sentenceElements = new Map<number, HTMLElement>()
let textVersion = 0
let titleVersion = 0
let saveTimer: ReturnType<typeof setTimeout> | undefined
let searchTimer: ReturnType<typeof setTimeout> | undefined
let refreshTimer: ReturnType<typeof setTimeout> | undefined
let libraryController: AbortController | null = null
let libraryGeneration = 0
let navigationGeneration = 0
let articleRefreshGeneration = 0
let playbackIntent = 0
let writeTail: Promise<void> = Promise.resolve()
let settingsTail: Promise<void> = Promise.resolve()
let flushPromise: Promise<void> | null = null
let positionFailed = false
let disposed = false
let pendingPositionWrites = 0

const dirty = computed(() => !!article.value && (draftText.value !== article.value.text || (titleTouched.value && draftTitle.value !== article.value.title)))
const sentenceCount = computed(() => article.value?.sentences.length || 0)
const finished = computed(() => sentenceCount.value > 0 && currentIndex.value >= sentenceCount.value)
const player = usePlayer(sentenceEnded, message => { error.value = message })
const { state: playbackState, kind: playbackKind } = player
const previewing = computed(() => playbackKind.value === 'preview' && playbackState.value === 'loading')
const readingActive = computed(() => playbackKind.value === 'reading' && (playbackState.value === 'playing' || playbackState.value === 'loading'))
const progress = computed(() => {
  if (!sentenceCount.value) return 0
  const fraction = playbackKind.value === 'reading' && player.duration.value > 0 ? player.elapsed.value / player.duration.value : 0
  return Math.min(100, (currentIndex.value + fraction) / sentenceCount.value * 100)
})
const playLabel = computed(() => {
  if (readingActive.value) return playbackState.value === 'loading' ? 'Отменить подготовку' : 'Пауза'
  if (finished.value) return 'Сначала'
  return currentIndex.value > 0 || playbackState.value === 'paused' ? 'Продолжить' : 'Слушать'
})
const statusLabel = computed(() => {
  if (playbackKind.value === 'preview' && playbackState.value !== 'idle') return 'Прослушивание слова'
  if (playbackState.value === 'loading') return 'Готовим голос…'
  if (playbackState.value === 'playing') return 'Читаем вслух'
  if (playbackState.value === 'paused') return 'На паузе'
  if (finished.value) return 'Текст прочитан'
  return 'Готов к чтению'
})
const paragraphs = computed(() => {
  if (!article.value) return []
  // Offsets are Unicode codepoints. Only token.text is rendered; newline counts
  // preserve paragraph boundaries without slicing a UTF-16 string by API offsets.
  const newlineCounts = [0]
  for (const point of article.value.text) newlineCounts.push(newlineCounts[newlineCounts.length - 1] + (point === '\n' ? 1 : 0))
  const result: Sentence[][] = []
  let previous: Sentence | undefined
  for (const sentence of article.value.sentences) {
    const startsParagraph = !previous || (newlineCounts[sentence.start] || 0) > (newlineCounts[previous.end] || 0)
    if (startsParagraph) result.push([])
    result[result.length - 1].push(sentence)
    previous = sentence
  }
  return result
})

function serialize<T>(work: () => Promise<T>): Promise<T> {
  const operation = writeTail.then(work)
  writeTail = operation.then(() => undefined, () => undefined)
  return operation
}

function stopReading() {
  playbackIntent += 1
  player.stop()
}

function queueSettings(patch: Partial<Settings>) {
  const operation = settingsTail.then(() => request<Settings>('/settings', { method: 'PATCH', body: JSON.stringify(patch) }))
  settingsTail = operation.then(() => undefined, cause => { error.value = `Не удалось сохранить настройки. ${errorMessage(cause)}` })
}

async function refreshLibrary() {
  const generation = ++libraryGeneration
  libraryController?.abort()
  libraryController = new AbortController()
  libraryLoading.value = true
  try {
    const result = await request<ArticleSummary[]>(`/articles?q=${encodeURIComponent(query.value)}`, { signal: libraryController.signal })
    if (generation === libraryGeneration && !disposed) articles.value = result
  } catch (cause) {
    if (generation === libraryGeneration && !(cause instanceof DOMException && cause.name === 'AbortError')) error.value = errorMessage(cause)
  } finally {
    if (generation === libraryGeneration) libraryLoading.value = false
  }
}

function scheduleLibraryRefresh() {
  clearTimeout(refreshTimer)
  refreshTimer = setTimeout(() => void refreshLibrary(), 200)
}

watch(query, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => void refreshLibrary(), 180)
})

function setArticle(value: Article | null) {
  articleRefreshGeneration += 1
  undoPrompt.value = null
  cleanupChanges.value = null
  article.value = value
  draftText.value = value?.text || ''
  draftTitle.value = value?.title || ''
  titleTouched.value = false
  textVersion += 1
  titleVersion += 1
  currentIndex.value = value?.position || 0
  positionFailed = false
  saveFailed.value = false
  following.value = true
  correction.value = null
  sentenceElements.clear()
}

async function recoverRevision(id: number) {
  const textWasDirty = draftText.value !== article.value?.text
  const titleWasDirty = titleTouched.value
  const previousTextVersion = textVersion
  const previousTitleVersion = titleVersion
  const latest = await request<Article>(`/articles/${id}`)
  if (disposed || article.value?.id !== id) return
  article.value = latest
  if (!textWasDirty && textVersion === previousTextVersion) draftText.value = latest.text
  if (!titleWasDirty && titleVersion === previousTitleVersion) draftTitle.value = latest.title
  currentIndex.value = latest.position
}

function flushEdits(): Promise<void> {
  clearTimeout(saveTimer)
  if (flushPromise) return flushPromise
  if (!dirty.value) return Promise.resolve()
  saving.value = true
  saveFailed.value = false
  const id = article.value!.id
  const operation = serialize(async () => {
    while (article.value?.id === id && dirty.value) {
      const baseline = article.value
      const snapshotText = draftText.value
      const snapshotTitle = draftTitle.value
      const snapshotTextVersion = textVersion
      const snapshotTitleVersion = titleVersion
      const textChanged = snapshotText !== baseline.text
      const payload: { revision: number; text?: string; title?: string } = { revision: baseline.revision }
      if (textChanged) payload.text = snapshotText
      if (titleTouched.value && snapshotTitle !== baseline.title) payload.title = snapshotTitle
      let result: Article
      try {
        result = await request<Article>(`/articles/${id}`, { method: 'PATCH', body: JSON.stringify(payload) })
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 409) {
          await recoverRevision(id)
          throw new Error('Статья была изменена в другом окне. Ваши правки остались в редакторе. Повторите сохранение, чтобы применить их.')
        }
        throw cause
      }
      if (article.value?.id !== id || disposed) return
      article.value = result
      // A completed request must never replace text typed after its snapshot.
      if (textVersion === snapshotTextVersion) draftText.value = result.text
      if (titleVersion === snapshotTitleVersion) {
        draftTitle.value = result.title
        titleTouched.value = false
      }
      if (textChanged) currentIndex.value = result.position
      scheduleLibraryRefresh()
    }
  })
  flushPromise = operation.then(() => {
    saving.value = false
    flushPromise = null
  }, cause => {
    saving.value = false
    saveFailed.value = true
    flushPromise = null
    error.value = errorMessage(cause)
    throw cause
  })
  return flushPromise
}

function retrySave() {
  void flushEdits().catch(() => undefined)
}

function edited(field: 'text' | 'title', event: Event) {
  stopReading()
  if (field === 'text') {
    draftText.value = (event.target as HTMLTextAreaElement).value
    textVersion += 1
  } else {
    draftTitle.value = (event.target as HTMLInputElement).value
    titleTouched.value = true
    titleVersion += 1
  }
  saveFailed.value = false
  clearTimeout(saveTimer)
  saveTimer = setTimeout(retrySave, 650)
}

function persistPosition(index: number): Promise<void> {
  const id = article.value?.id
  if (id === undefined) return Promise.resolve()
  currentIndex.value = index
  article.value!.position = index
  const summary = articles.value.find(item => item.id === id)
  if (summary) summary.position = index
  pendingPositionWrites += 1
  return serialize(async () => {
    if (article.value?.id !== id) return
    try {
      await request<{ position: number }>(`/articles/${id}/position`, {
        method: 'PUT', body: JSON.stringify({ position: index, revision: article.value.revision }),
      })
      positionFailed = false
    } catch (cause) {
      positionFailed = true
      error.value = `Не удалось сохранить место чтения. ${errorMessage(cause)}`
      throw cause
    }
  }).finally(() => { pendingPositionWrites -= 1 })
}

async function flushCurrent() {
  await flushEdits()
  await writeTail
  if (positionFailed && article.value) await persistPosition(currentIndex.value)
}

async function cleanupAction(action: 'clean' | 'undo' | 'changes', confirmation?: UndoPrompt) {
  const id = article.value?.id
  if (id === undefined || busy.value || saveFailed.value || (confirmation && confirmation.id !== id)) return
  const snapshot = confirmation?.snapshot ?? article.value?.cleanup_revision
  if (action === 'undo' && !snapshot) return
  const isCurrent = () => !disposed && article.value?.id === id
  busy.value = true
  stopReading()
  error.value = ''
  try {
    await flushCurrent()
    if (!isCurrent()) return
    const path = `/articles/${id}/cleanup`
    if (action === 'changes') {
      const result = await request<{ changes: CleanupChange[] }>(`${path}/changes`)
      if (isCurrent()) cleanupChanges.value = result.changes
      return
    }
    const revision = confirmation?.revision ?? article.value!.revision
    const undo = action === 'undo'
    try {
      const result = await serialize(() => request<Article>(undo ? `${path}/undo` : path, {
        method: 'POST', body: JSON.stringify(undo ? { revision, snapshot, confirm: !!confirmation } : { revision }),
      }))
      if (!isCurrent()) return
      setArticle(result)
      scheduleLibraryRefresh()
    } catch (cause) {
      if (isCurrent() && undo && snapshot && !confirmation && cause instanceof ApiError && cause.status === 412) {
        undoPrompt.value = { id, revision, snapshot }
        return
      }
      throw cause
    }
  } catch (cause) {
    if (!isCurrent()) return
    error.value = errorMessage(cause)
    if (cause instanceof ApiError && ((action !== 'changes' && cause.status === 409) || cause.status === 404)) {
      undoPrompt.value = null
      if (cause.status === 409) error.value = 'Статья изменилась в другом окне. Проверьте текст перед повторной попыткой.'
      try {
        await recoverRevision(id)
        scheduleLibraryRefresh()
      } catch (refreshError) {
        if (isCurrent()) error.value = errorMessage(refreshError)
      }
    }
  } finally {
    busy.value = false
  }
}

async function openArticle(id: number) {
  if (busy.value || (article.value?.id === id && !loading.value)) {
    sidebarOpen.value = false
    return
  }
  const generation = ++navigationGeneration
  stopReading()
  busy.value = true
  try {
    await flushCurrent()
    const result = await request<Article>(`/articles/${id}`)
    if (generation !== navigationGeneration || disposed) return
    setArticle(result)
    mode.value = result.text.trim() ? 'read' : 'edit'
    sidebarOpen.value = false
    queueSettings({ last_article_id: id })
    await nextTick()
    if (mode.value === 'edit') textEditor.value?.focus()
    else scrollToCurrent(false)
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    if (generation === navigationGeneration) busy.value = false
  }
}

async function createArticle() {
  if (busy.value) return
  stopReading()
  busy.value = true
  try {
    await flushCurrent()
    const result = await serialize(() => request<Article>('/articles', { method: 'POST', body: JSON.stringify({ text: '' }) }))
    setArticle(result)
    mode.value = 'edit'
    sidebarOpen.value = false
    queueSettings({ last_article_id: result.id })
    await refreshLibrary()
    await nextTick()
    textEditor.value?.focus()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function changeMode(next: 'read' | 'edit', focusTitle = false) {
  if (!article.value || busy.value) return
  const enteringEditor = next === 'edit' && mode.value !== 'edit'
  stopReading()
  if (next === 'read') {
    busy.value = true
    try {
      await flushCurrent()
      mode.value = 'read'
    } catch {
      return
    } finally {
      busy.value = false
    }
  } else mode.value = 'edit'
  await nextTick()
  if (next === 'edit') {
    if (focusTitle) titleEditor.value?.focus()
    else if (textEditor.value) {
      const editor = textEditor.value
      if (enteringEditor) editor.setSelectionRange(0, 0)
      editor.focus({ preventScroll: true })
      if (enteringEditor) {
        editor.scrollTop = 0
        if (reader.value) reader.value.scrollTop = 0
      }
    }
  } else if (following.value) scrollToCurrent(false)
}

async function startAt(index: number) {
  if (!article.value || busy.value) return
  const intent = ++playbackIntent
  player.stop()
  try {
    await flushCurrent()
    if (intent !== playbackIntent || !article.value || disposed) return
    if (!article.value.sentences.length) {
      error.value = 'Добавьте текст, чтобы начать чтение.'
      return
    }
    const next = Math.max(0, Math.min(index, article.value.sentences.length - 1))
    if (next !== currentIndex.value || finished.value) await persistPosition(next)
    if (intent !== playbackIntent || !article.value) return
    mode.value = 'read'
    await nextTick()
    if (intent !== playbackIntent || !article.value) return
    if (following.value) scrollToCurrent()
    await player.read(article.value, next, voice.value)
  } catch (cause) {
    if (intent === playbackIntent) error.value = errorMessage(cause)
  }
}

async function togglePlayback() {
  if (readingActive.value) {
    playbackIntent += 1
    player.pause()
    return
  }
  // Keep a paused source intact: read() resumes its exact currentTime.
  const intent = ++playbackIntent
  try {
    await flushCurrent()
    if (intent !== playbackIntent || !article.value || !article.value.sentences.length) return
    if (finished.value) {
      player.stop()
      await persistPosition(0)
    }
    if (intent !== playbackIntent || !article.value) return
    mode.value = 'read'
    await nextTick()
    if (intent !== playbackIntent || !article.value) return
    if (following.value) scrollToCurrent()
    await player.read(article.value, currentIndex.value, voice.value)
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

function sentenceEnded(id: number, index: number) {
  if (article.value?.id !== id || mode.value !== 'read' || currentIndex.value !== index) return
  const next = index + 1
  const intent = playbackIntent
  void persistPosition(next).then(async () => {
    if (intent !== playbackIntent || article.value?.id !== id || next >= article.value.sentences.length) return
    await player.read(article.value, next, voice.value)
  }).catch(() => {
    player.stop()
  })
}

function changeVoice(event: Event) {
  stopReading()
  voice.value = (event.target as HTMLSelectElement).value
  queueSettings({ voice: voice.value })
}

function changeSpeed(event: Event) {
  speed.value = Number((event.target as HTMLSelectElement).value)
  player.setSpeed(speed.value)
  queueSettings({ speed: speed.value })
}

function scrollToCurrent(smooth = true) {
  const index = Math.min(currentIndex.value, Math.max(0, sentenceCount.value - 1))
  sentenceElements.get(index)?.scrollIntoView({ behavior: smooth && !window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'smooth' : 'auto', block: 'center' })
}

function restoreFollowing() {
  following.value = true
  scrollToCurrent()
}

function manualScroll() {
  if (mode.value === 'read') following.value = false
}

function readerPointer(event: PointerEvent) {
  const element = reader.value
  if (element && event.clientX >= element.getBoundingClientRect().right - 18) manualScroll()
}

function readerKey(event: KeyboardEvent) {
  if (['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown'].includes(event.key) && mode.value === 'read') manualScroll()
}

watch(currentIndex, async () => {
  if (following.value && mode.value === 'read') {
    await nextTick()
    scrollToCurrent()
  }
})

watch(sidebarOpen, async open => {
  await nextTick()
  if (open) sidebarClose.value?.focus()
  else if (window.matchMedia('(max-width: 720px)').matches) mobileMenu.value?.focus()
})
function globalKey(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  stopReading()
  if (sidebarOpen.value) sidebarOpen.value = false
}
function viewportChanged() {
  if (window.innerWidth > 720) sidebarOpen.value = false
  if (following.value && mode.value === 'read') requestAnimationFrame(() => scrollToCurrent(false))
}

const pronunciationMode = ref(false)
function chooseWord(token: Token, sentenceIndex: number) {
  if (pronunciationMode.value) openCorrection(token)
  else void startAt(sentenceIndex)
}
function openCorrection(token: Token) {
  if (!article.value || busy.value || !token.word) return
  stopReading()
  error.value = ''
  correction.value = { token, articleId: article.value.id }
}
function closeCorrection() {
  stopReading()
  correction.value = null
}
async function previewWord(text: string) {
  error.value = ''
  stopReading()
  await player.preview(text, voice.value)
}
async function saveCorrection(stressed: string, scope: 'local' | 'global') {
  const selected = correction.value
  if (!selected || correctionBusy.value) return
  correctionBusy.value = true
  stopReading()
  try {
    await flushCurrent()
    const result = await serialize(() => request<Article>(`/articles/${selected.articleId}/corrections`, {
      method: 'PUT', body: JSON.stringify({ start: selected.token.start, end: selected.token.end, stressed, scope, revision: article.value!.revision }),
    }))
    if (article.value?.id === selected.articleId) {
      article.value = result
      currentIndex.value = result.position
    }
    correction.value = null
    scheduleLibraryRefresh()
  } catch (cause) {
    error.value = errorMessage(cause)
    if (cause instanceof ApiError && cause.status === 409) {
      correction.value = null
      await refreshCurrentArticle()
    }
  } finally {
    correctionBusy.value = false
  }
}
async function clearCorrection() {
  const selected = correction.value
  if (!selected || correctionBusy.value) return
  correctionBusy.value = true
  stopReading()
  try {
    await flushCurrent()
    const result = await serialize(() => request<Article>(`/articles/${selected.articleId}/corrections/${selected.token.start}?revision=${article.value!.revision}`, { method: 'DELETE' }))
    if (article.value?.id === selected.articleId) article.value = result
    correction.value = null
    scheduleLibraryRefresh()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    correctionBusy.value = false
  }
}

async function refreshCurrentArticle() {
  stopReading()
  const generation = ++articleRefreshGeneration
  const id = article.value?.id
  if (id === undefined) return
  try {
    await flushCurrent()
    const result = await request<Article>(`/articles/${id}`)
    if (generation === articleRefreshGeneration && article.value?.id === id && result.revision >= article.value.revision && !dirty.value) {
      article.value = result
      draftText.value = result.text
      draftTitle.value = result.title
      currentIndex.value = result.position
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}
async function openDictionary() {
  if (busy.value) return
  stopReading()
  error.value = ''
  busy.value = true
  try {
    await flushCurrent()
    dictionaryOpen.value = true
    sidebarOpen.value = false
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}
function closeDictionary() {
  stopReading()
  dictionaryOpen.value = false
}

async function removeArticle() {
  const id = article.value?.id
  if (id === undefined || busy.value) return
  stopReading()
  clearTimeout(saveTimer)
  busy.value = true
  try {
    await serialize(() => request<void>(`/articles/${id}`, { method: 'DELETE' }))
    setArticle(null)
    deleting.value = false
    mode.value = 'read'
    await refreshLibrary()
    const next = articles.value[0]
    if (next) {
      const result = await request<Article>(`/articles/${next.id}`)
      setArticle(result)
      queueSettings({ last_article_id: next.id })
      mode.value = result.text.trim() ? 'read' : 'edit'
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

function positionText(item: ArticleSummary) {
  if (!item.sentence_count) return 'Черновик'
  if (item.position >= item.sentence_count) return 'Прочитано'
  return item.position ? `${Math.round(item.position / item.sentence_count * 100)}% прочитано` : `${item.sentence_count} предл.`
}
function dateText(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('ru', { day: 'numeric', month: 'short' }).format(date)
}
function setSentenceElement(index: number, element: unknown) {
  if (element instanceof HTMLElement) sentenceElements.set(index, element)
  else sentenceElements.delete(index)
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || saving.value || positionFailed || pendingPositionWrites > 0) {
    event.preventDefault()
    event.returnValue = ''
  }
}

async function initialize() {
  loading.value = true
  error.value = ''
  try {
    const bootstrap = await request<{ settings: Settings; voices: Voice[] }>('/bootstrap')
    voices.value = bootstrap.voices
    voice.value = bootstrap.settings.voice
    speed.value = bootstrap.settings.speed
    player.setSpeed(speed.value)
    await refreshLibrary()
    const lastId = bootstrap.settings.last_article_id
    const id = articles.value.some(item => item.id === lastId) ? lastId : articles.value[0]?.id
    if (id !== undefined && id !== null) {
      const result = await request<Article>(`/articles/${id}`)
      setArticle(result)
      mode.value = result.text.trim() ? 'read' : 'edit'
      if (id !== lastId) queueSettings({ last_article_id: id })
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
    await nextTick()
    if (following.value && mode.value === 'read') scrollToCurrent(false)
  }
}

onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  window.addEventListener('keydown', globalKey)
  window.addEventListener('resize', viewportChanged)
  void initialize()
})
onBeforeUnmount(() => {
  disposed = true
  navigationGeneration += 1
  libraryGeneration += 1
  clearTimeout(saveTimer)
  clearTimeout(searchTimer)
  clearTimeout(refreshTimer)
  libraryController?.abort()
  window.removeEventListener('beforeunload', beforeUnload)
  window.removeEventListener('keydown', globalKey)
  window.removeEventListener('resize', viewportChanged)
})
</script>

<template>
  <div class="workspace">
    <button v-if="sidebarOpen" class="sidebar-scrim" aria-label="Закрыть библиотеку" @click="sidebarOpen = false"></button>
    <aside class="sidebar" :class="{ 'is-open': sidebarOpen }" aria-label="Библиотека текстов">
      <div class="brand"><img class="brand-mark" src="/favicon.svg" width="43" height="56" alt="" aria-hidden="true" /><div><span class="brand-name">Говорун</span><span class="brand-subtitle">Читать. Слушать. Слышать.</span></div><button ref="sidebarClose" class="icon-button mobile-only sidebar-close" aria-label="Закрыть библиотеку" @click="sidebarOpen = false"><AppIcon name="close" /></button></div>
      <button class="button primary new-article" :disabled="busy || loading" @click="createArticle"><AppIcon name="plus" />Новый текст<span class="new-shortcut" aria-hidden="true">+</span></button>
      <label class="search-field library-search"><AppIcon name="search" :size="18" /><input v-model="query" type="search" placeholder="Поиск по библиотеке" aria-label="Поиск по названиям и содержимому" /></label>
      <div class="library-heading"><h2>Библиотека</h2><span>{{ libraryLoading ? '…' : articles.length }}</span></div>
      <nav class="library-list" aria-label="Сохранённые статьи" :aria-busy="libraryLoading">
        <button v-for="item in articles" :key="item.id" class="library-item" :class="{ selected: article?.id === item.id }" :aria-current="article?.id === item.id ? 'page' : undefined" :disabled="busy || loading" @click="openArticle(item.id)">
          <span class="library-item-title">{{ item.title }}</span>
          <span class="library-item-preview">{{ item.preview || 'Добавьте первые строки…' }}</span>
          <span class="library-item-meta"><span>{{ positionText(item) }}</span><time :datetime="item.updated_at">{{ dateText(item.updated_at) }}</time></span>
          <span v-if="item.sentence_count && item.position" class="library-progress" :style="{ width: `${Math.min(100, item.position / item.sentence_count * 100)}%` }"></span>
        </button>
        <p v-if="!libraryLoading && !articles.length" class="library-empty">{{ query ? 'По этому запросу ничего нет. Попробуйте другое слово.' : 'Здесь будут ваши статьи и черновики.' }}</p>
      </nav>
      <div class="sidebar-bottom">
        <button class="dictionary-link" :disabled="busy || loading" @click="openDictionary"><AppIcon name="book" :size="19" /><span>Словари произношения</span><AppIcon name="arrow" :size="16" /></button>
        <ThemePicker />
      </div>
    </aside>

    <div class="main-workspace" :inert="sidebarOpen">
      <header class="workspace-header">
        <div class="header-leading"><button ref="mobileMenu" class="icon-button mobile-only" aria-label="Открыть библиотеку" :aria-expanded="sidebarOpen" @click="sidebarOpen = !sidebarOpen"><AppIcon name="menu" /></button><span class="workspace-breadcrumb">Личная библиотека<span>/</span><strong>{{ mode === 'edit' && article ? 'Редактор' : 'Читальный зал' }}</strong></span></div>
        <div v-if="article" class="header-actions"><span class="save-status" :class="{ 'save-error': saveFailed }" role="status">{{ saveFailed ? 'Не сохранено' : saving ? 'Сохраняем…' : dirty ? 'Есть изменения' : 'Сохранено' }}<AppIcon v-if="!dirty && !saving && !saveFailed" name="check" :size="14" /></span><button class="icon-button delete-article" :disabled="busy" aria-label="Удалить статью" @click="stopReading(); error = ''; deleting = true"><AppIcon name="trash" :size="18" /></button></div>
      </header>
      <div v-if="error" class="error-banner" role="alert"><span>{{ error }}</span><button v-if="saveFailed" class="text-button" :disabled="saving" @click="retrySave">Повторить сохранение</button><button v-else-if="!article" class="text-button" :disabled="loading" @click="initialize">Повторить подключение</button><button class="icon-button" aria-label="Скрыть сообщение об ошибке" @click="error = ''"><AppIcon name="close" :size="17" /></button></div>
      <div class="reader-layout" :class="{ 'with-scroll-position': article && !loading }">
      <main id="article-reader" ref="reader" class="reader-pane" :aria-busy="loading || busy" @wheel.passive="manualScroll" @touchmove.passive="manualScroll" @pointerdown="readerPointer" @keydown="readerKey">
        <div v-if="loading" class="empty-workspace"><div class="loading-rule"></div><p class="eyebrow">Открываем библиотеку</p><h1>Слова обретают голос.</h1></div>
        <article v-else-if="article" ref="articleContent" class="article-sheet" :class="{ 'is-editing': mode === 'edit' }">
          <div class="article-kicker"><span class="eyebrow">{{ mode === 'edit' ? 'Мастерская текста' : 'Время для вдумчивого чтения' }}</span><span class="article-number">№ {{ String(article.id).padStart(2, '0') }}</span></div>
          <template v-if="mode === 'edit'">
            <label class="sr-only" for="article-title">Название статьи</label><input id="article-title" ref="titleEditor" class="title-input" :value="draftTitle" maxlength="100" placeholder="Название текста" :disabled="busy" @input="edited('title', $event)" />
            <div class="article-meta"><span>Название берётся из первой строки, пока вы не переименуете текст.</span></div>
          </template>
          <template v-else><h1 class="article-title">{{ article.title }}</h1><div class="article-meta"><span>{{ sentenceCount }} предложений</span><span class="meta-separator">/</span><span>Ваш текст. Ваш темп.</span></div></template>
          <div class="article-toolbar">
            <div class="toolbar-tools">
              <div class="mode-tabs" aria-label="Режим статьи"><button :class="{ active: mode === 'read' }" :aria-pressed="mode === 'read'" :disabled="busy" @click="changeMode('read')"><AppIcon name="book" :size="16" />Читать</button><button :class="{ active: mode === 'edit' }" :aria-pressed="mode === 'edit'" :disabled="busy" @click="changeMode('edit')"><AppIcon name="edit" :size="16" />Править</button></div>
              <div v-if="mode === 'edit'" class="cleanup-tool">
                <button class="cleanup-command" :disabled="busy || saveFailed || !draftText" @click="cleanupAction('clean')"><AppIcon name="broom" :size="16" />Очистить текст</button>
                <CleanupHistory v-if="article.cleanup_revision" :key="article.cleanup_revision" :date="article.cleanup_at" :disabled="busy || saveFailed" @changes="cleanupAction('changes')" @undo="cleanupAction('undo')" />
              </div>
            </div>
            <button v-if="mode === 'read'" class="text-button pronunciation-toggle" :class="{ 'is-active': pronunciationMode }" :aria-pressed="pronunciationMode" :disabled="busy" @click="pronunciationMode = !pronunciationMode"><span class="accent-letter" aria-hidden="true">а́</span>{{ pronunciationMode ? 'Выберите слово' : 'Произношение' }}</button>
            <span v-else class="edit-hint">Сохраняется автоматически</span>
          </div>
          <template v-if="mode === 'edit'"><label class="sr-only" for="article-text">Текст статьи</label><textarea id="article-text" ref="textEditor" class="article-editor" :value="draftText" :disabled="busy" :placeholder="'Вставьте сюда статью, заметку или черновик.\n\nВсё остальное Говорун прочитает вслух.'" spellcheck="true" lang="ru" @input="edited('text', $event)"></textarea><p class="editor-footnote">Правки останавливают чтение. Продолжим с начала первого изменённого предложения.</p></template>
          <template v-else-if="sentenceCount">
            <p v-if="pronunciationMode" class="pronunciation-hint">Выберите слово, затем нажмите на ударную гласную. Также можно вызвать исправление правой кнопкой мыши.</p>
            <div class="reading-text" :class="{ 'choosing-word': pronunciationMode }" aria-label="Текст статьи">
              <p v-for="(paragraph, paragraphIndex) in paragraphs" :key="paragraphIndex"><template v-for="sentence in paragraph" :key="sentence.index"><span :ref="element => setSentenceElement(sentence.index, element)" class="sentence" :class="{ current: currentIndex === sentence.index, sounding: currentIndex === sentence.index && readingActive }" :role="pronunciationMode ? 'group' : 'button'" :tabindex="pronunciationMode ? undefined : 0" :aria-label="pronunciationMode ? undefined : `Читать предложение ${sentence.index + 1}: ${sentence.text}`" :aria-current="currentIndex === sentence.index ? 'location' : undefined" @click="!pronunciationMode && startAt(sentence.index)" @keydown.enter.self.prevent="!pronunciationMode && startAt(sentence.index)" @keydown.space.self.prevent="!pronunciationMode && startAt(sentence.index)"><template v-for="token in sentence.tokens" :key="token.start"><span v-if="token.word" class="word" :class="{ corrected: token.scope, 'local-correction': token.scope === 'local' }" :role="pronunciationMode ? 'button' : undefined" :tabindex="pronunciationMode ? 0 : undefined" :title="token.scope === 'local' ? 'Исправлено это вхождение. Правая кнопка — произношение' : token.scope === 'global' ? 'Произношение из общего словаря. Правая кнопка — исправить' : 'Правая кнопка — исправить произношение'" @click.stop="chooseWord(token, sentence.index)" @contextmenu.prevent.stop="openCorrection(token)" @keydown.enter.stop.prevent="openCorrection(token)" @keydown.space.stop.prevent="openCorrection(token)">{{ token.text }}</span><template v-else>{{ token.text }}</template></template></span>{{ ' ' }}</template></p>
            </div>
            <div class="article-end"><span></span><span>Конец текста</span><span></span></div>
          </template>
          <div v-else class="blank-article"><h2>Начните с нескольких строк.</h2><p class="muted">Вставьте текст — и выберите, каким голосом он прозвучит.</p><button class="button" @click="changeMode('edit')"><AppIcon name="edit" :size="17" />Добавить текст</button></div>
        </article>
        <div v-else class="empty-workspace welcome"><p class="welcome-copy">Сохраните статью или черновик.<br />Говорун прочитает его вслух — спокойно,<br />в вашем темпе, без облака.</p><button class="button primary" :disabled="busy || !voices.length" @click="createArticle"><AppIcon name="plus" />Добавить первый текст</button><span class="welcome-footnote">Только текст, голос и ваше внимание.</span></div>
      </main>
        <ScrollPosition v-if="article && !loading" :target="reader" :content="articleContent" @navigate="manualScroll" />
      </div>
      <div v-if="article && mode === 'read' && !following && sentenceCount" class="follow-control"><button class="button" @click="restoreFollowing"><AppIcon name="target" :size="17" />К месту чтения</button></div>
      <footer class="player-bar" aria-label="Управление чтением">
        <div class="player-progress" role="progressbar" :aria-valuenow="Math.round(progress)" aria-valuemin="0" aria-valuemax="100" aria-label="Прочитано текста"><span :style="{ width: `${progress}%` }"></span></div>
        <div class="player-track"><span class="track-indicator" :class="{ 'is-playing': readingActive, 'is-loading': playbackState === 'loading' }" aria-hidden="true"><i></i><i></i><i></i><i></i></span><div><span class="track-title">{{ article?.title || 'Пока тишина' }}</span><span class="track-status" role="status">{{ article ? statusLabel : 'Добавьте текст в библиотеку' }}<span v-if="article && sentenceCount"> · {{ Math.min(currentIndex + 1, sentenceCount) }} / {{ sentenceCount }}</span></span></div></div>
        <div class="transport-controls"><button class="icon-button restart-button" :disabled="!sentenceCount || busy || loading" aria-label="Читать сначала" @click="startAt(0)"><AppIcon name="restart" :size="19" /></button><button class="icon-button" :disabled="!sentenceCount || currentIndex <= 0 || busy || loading" aria-label="Предыдущее предложение" @click="startAt(currentIndex - 1)"><AppIcon name="previous" :size="19" /></button><button class="play-button" :class="{ preparing: playbackState === 'loading' }" :disabled="!article || (!sentenceCount && !dirty) || busy || loading" :aria-label="playLabel" @click="togglePlayback"><AppIcon :name="readingActive ? 'pause' : 'play'" :size="23" /><span>{{ readingActive && playbackState !== 'loading' ? 'Пауза' : playbackState === 'loading' && readingActive ? 'Готовим…' : playLabel }}</span></button><button class="icon-button" :disabled="!sentenceCount || currentIndex >= sentenceCount - 1 || busy || loading" aria-label="Следующее предложение" @click="startAt(currentIndex + 1)"><AppIcon name="next" :size="19" /></button></div>
        <div class="player-settings"><label class="voice-setting"><span>Голос</span><select :value="voice" :disabled="loading || !voices.length" aria-label="Голос чтения" @change="changeVoice"><option v-for="item in voices" :key="item.id" :value="item.id">{{ item.name }}</option></select></label><label class="speed-setting"><span>Темп</span><select :value="speed" :disabled="loading || !voices.length" aria-label="Скорость чтения" @change="changeSpeed"><option v-for="rate in [0.75, 1, 1.25, 1.5, 1.75, 2]" :key="rate" :value="rate">{{ String(rate).replace('.', ',') }}×</option></select></label></div>
      </footer>
    </div>
    <PronunciationDialog v-if="correction" :key="`${correction.articleId}:${correction.token.start}`" :token="correction.token" :busy="correctionBusy" :previewing="previewing" :error="error" @close="closeCorrection" @save="saveCorrection" @clear="clearCorrection" @preview="previewWord" @stop-preview="stopReading" />
    <DictionaryPanel v-if="dictionaryOpen" :previewing="previewing" :audio-error="error" @close="closeDictionary" @changed="refreshCurrentArticle" @preview="previewWord" @stop-preview="stopReading" />
    <ModalShell v-if="cleanupChanges" title="Изменения при очистке" wide @close="cleanupChanges = null">
      <div class="modal-body">
        <ol class="cleanup-list">
          <li v-for="(change, i) in cleanupChanges" :key="i">
            <template v-if="change.removed.length <= 160">{{ change.before }}<del>{{ change.removed }}</del>{{ change.after }}</template>
            <details v-else><summary>{{ change.before }}<del>{{ change.removed.slice(0, 100) }}…</del>{{ change.after }}</summary><del>{{ change.removed }}</del></details>
          </li>
        </ol>
      </div>
    </ModalShell>
    <ModalShell v-if="undoPrompt" title="Вернуть текст до очистки?" :busy="busy" @close="undoPrompt = null">
      <div class="modal-body">
        <p>После очистки текст менялся. Если вернуть прежний текст, последующие правки будут потеряны.</p>
        <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
        <div class="button-row delete-actions">
          <button class="button" autofocus :disabled="busy" @click="undoPrompt = null">Оставить как есть</button>
          <button class="button destructive" :disabled="busy" @click="cleanupAction('undo', undoPrompt)">Вернуть текст до очистки</button>
        </div>
      </div>
    </ModalShell>
    <ModalShell v-if="deleting" title="Удалить текст?" :busy="busy" @close="deleting = false">
      <div class="modal-body">
        <p class="delete-title">{{ article?.title }}</p>
        <p class="muted">Текст и место чтения будут удалены окончательно. Записи общего словаря останутся.</p>
        <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
        <div class="button-row delete-actions">
          <button class="button" :disabled="busy" @click="deleting = false">Оставить текст</button>
          <button class="button destructive" :disabled="busy" @click="removeArticle">{{ busy ? 'Удаляем…' : 'Удалить навсегда' }}</button>
        </div>
      </div>
    </ModalShell>
  </div>
</template>
