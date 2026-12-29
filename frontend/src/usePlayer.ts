import { onBeforeUnmount, ref } from 'vue'
import { audioRequest, errorMessage } from './api'
import type { Article } from './types'

type PlayerState = 'idle' | 'loading' | 'playing' | 'paused'
type SourceKind = 'reading' | 'preview' | null

export function usePlayer(onSentenceEnd: (articleId: number, index: number) => void, onError: (message: string) => void) {
  const audio = new Audio()
  audio.preload = 'auto'
  const state = ref<PlayerState>('idle')
  const kind = ref<SourceKind>(null)
  const elapsed = ref(0)
  const duration = ref(0)
  let generation = 0
  let controller: AbortController | null = null
  let objectUrl: string | null = null
  let sourceKey = ''
  let wantsPlayback = false
  let removeSourceListeners: (() => void) | null = null
  let speed = 1

  function applyRate() {
    audio.playbackRate = speed
    audio.preservesPitch = true
  }

  function invalidate() {
    generation += 1
    wantsPlayback = false
    controller?.abort()
    controller = null
    removeSourceListeners?.()
    removeSourceListeners = null
    audio.pause()
    audio.removeAttribute('src')
    audio.load()
    if (objectUrl) URL.revokeObjectURL(objectUrl)
    objectUrl = null
    sourceKey = ''
    elapsed.value = 0
    duration.value = 0
  }

  function stop() {
    invalidate()
    state.value = 'idle'
    kind.value = null
  }

  function pause() {
    if (state.value === 'loading') {
      invalidate()
      kind.value = 'reading'
    } else {
      wantsPlayback = false
      audio.pause()
    }
    state.value = 'paused'
  }

  function setSpeed(value: number) {
    speed = value
    applyRate()
  }

  async function beginPlayback(token: number): Promise<boolean> {
    wantsPlayback = true
    try {
      applyRate()
      await audio.play()
      if (token !== generation) return false
      if (!wantsPlayback) {
        audio.pause()
        return false
      }
      state.value = 'playing'
      return true
    } catch (error) {
      if (token !== generation || !wantsPlayback) return false
      wantsPlayback = false
      state.value = 'paused'
      if (error instanceof DOMException && error.name === 'NotAllowedError') {
        onError('Браузер не разрешил воспроизведение. Нажмите «Продолжить», чтобы включить звук.')
      } else {
        onError('Браузер не смог воспроизвести звук. Нажмите «Продолжить», чтобы попробовать снова.')
      }
      return false
    }
  }

  async function load(path: string, options: RequestInit, key: string, sourceKind: Exclude<SourceKind, null>, ended?: () => void) {
    stop()
    const token = generation
    controller = new AbortController()
    kind.value = sourceKind
    sourceKey = key
    state.value = 'loading'
    wantsPlayback = true
    try {
      const blob = await audioRequest(path, { ...options, signal: controller.signal })
      if (token !== generation) return
      controller = null
      if (blob === null) {
        wantsPlayback = false
        state.value = 'idle'
        if (sourceKind === 'reading') ended?.()
        else kind.value = null
        return
      }
      objectUrl = URL.createObjectURL(blob)
      audio.src = objectUrl
      const onEnded = () => {
        if (token !== generation || !wantsPlayback) return
        wantsPlayback = false
        state.value = 'idle'
        if (sourceKind === 'reading') ended?.()
        else kind.value = null
      }
      const onTime = () => {
        if (token !== generation) return
        elapsed.value = Number.isFinite(audio.currentTime) ? audio.currentTime : 0
        duration.value = Number.isFinite(audio.duration) ? audio.duration : 0
      }
      const onAudioError = () => {
        if (token !== generation || !audio.error) return
        stop()
        onError('Не удалось прочитать полученный аудиофайл. Попробуйте запустить предложение ещё раз.')
      }
      audio.addEventListener('ended', onEnded)
      audio.addEventListener('timeupdate', onTime)
      audio.addEventListener('loadedmetadata', onTime)
      audio.addEventListener('error', onAudioError)
      removeSourceListeners = () => {
        audio.removeEventListener('ended', onEnded)
        audio.removeEventListener('timeupdate', onTime)
        audio.removeEventListener('loadedmetadata', onTime)
        audio.removeEventListener('error', onAudioError)
      }
      await beginPlayback(token)
    } catch (error) {
      if (token !== generation) return
      stop()
      if (!(error instanceof DOMException && error.name === 'AbortError')) onError(errorMessage(error))
    }
  }

  async function read(article: Article, index: number, voice: string) {
    const key = `${article.id}:${article.revision}:${index}:${voice}`
    if (kind.value === 'reading' && state.value === 'paused' && sourceKey === key && objectUrl) {
      await beginPlayback(generation)
      return
    }
    await load(`/articles/${article.id}/audio/${index}?voice=${encodeURIComponent(voice)}&revision=${article.revision}`, {}, key, 'reading', () => onSentenceEnd(article.id, index))
  }

  async function preview(text: string, voice: string) {
    await load('/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, voice }),
    }, '', 'preview')
  }

  onBeforeUnmount(stop)
  return { state, kind, elapsed, duration, stop, pause, setSpeed, read, preview }
}
