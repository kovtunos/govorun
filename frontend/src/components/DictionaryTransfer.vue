<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { errorMessage, request } from '../api'
import type { DictionaryEntry } from '../types'

interface DictionaryFile {
  format: 'govorun-dictionaries'
  version: 1
  stress: DictionaryEntry[]
  replacements: { source: string; replacement: string }[]
}

interface ImportResult {
  stress: { added: number; skipped: number }
  replacements: { added: number; skipped: number }
}

const props = defineProps<{ disabled: boolean }>()
const emit = defineEmits<{ busy: [value: boolean]; imported: [] }>()
const fileInput = ref<HTMLInputElement>()
const busy = ref<'export' | 'import' | null>(null)
const error = ref('')
const result = ref<ImportResult | null>(null)
let controller: AbortController | null = null
let downloadUrl: string | null = null
let revokeTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false

function clearDownload() {
  clearTimeout(revokeTimer)
  if (downloadUrl) URL.revokeObjectURL(downloadUrl)
  downloadUrl = null
}

function begin(operation: 'export' | 'import') {
  if (props.disabled || busy.value) return false
  error.value = ''
  result.value = null
  busy.value = operation
  controller = new AbortController()
  emit('busy', true)
  return true
}

function finish() {
  controller = null
  busy.value = null
  if (!disposed) emit('busy', false)
}

async function exportFile() {
  if (!begin('export')) return
  try {
    const data = await request<DictionaryFile>('/dictionaries/export', { signal: controller!.signal })
    if (disposed) return
    clearDownload()
    downloadUrl = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + '\n'], { type: 'application/json;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = downloadUrl
    link.download = 'govorun-dictionaries.json'
    document.body.append(link)
    try {
      link.click()
    } finally {
      link.remove()
      revokeTimer = setTimeout(clearDownload, 1000)
    }
  } catch (cause) {
    if (!disposed) error.value = errorMessage(cause)
  } finally {
    finish()
  }
}

async function importFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !begin('import')) return
  try {
    const text = await file.text()
    if (disposed) return
    let data: DictionaryFile
    try {
      data = JSON.parse(text) as DictionaryFile
    } catch {
      throw new Error('Не удалось прочитать JSON. Выберите корректный файл словарей.')
    }
    const imported = await request<ImportResult>('/dictionaries/import', {
      method: 'POST',
      body: JSON.stringify(data),
      signal: controller!.signal,
    })
    if (disposed) return
    result.value = imported
    emit('imported')
  } catch (cause) {
    if (!disposed) error.value = errorMessage(cause)
  } finally {
    finish()
  }
}

onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
  clearDownload()
})
</script>

<template>
  <section aria-label="Перенос словарей" :aria-busy="!!busy">
    <p class="small muted">Один JSON-файл для общих ударений и замен. При импорте существующие записи сохраняются; исправления отдельных вхождений, тексты и настройки не переносятся.</p>
    <div class="dictionary-toolbar">
      <button type="button" class="button" data-testid="dictionary-export" :disabled="disabled || !!busy" @click="exportFile">{{ busy === 'export' ? 'Экспортируем…' : 'Экспорт JSON' }}</button>
      <button type="button" class="button" data-testid="dictionary-import" :disabled="disabled || !!busy" @click="fileInput?.click()">{{ busy === 'import' ? 'Импортируем…' : 'Импорт JSON' }}</button>
      <input id="dictionaries-import-file" ref="fileInput" type="file" accept="application/json,.json" aria-label="Файл словарей JSON" data-testid="dictionary-import-file" :disabled="disabled || !!busy" hidden @change="importFile" />
    </div>
    <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
    <p v-if="result" class="success-note" role="status">Импорт завершён. Ударения: добавлено {{ result.stress.added }}, пропущено {{ result.stress.skipped }}. Замены: добавлено {{ result.replacements.added }}, пропущено {{ result.replacements.skipped }}.</p>
  </section>
</template>
