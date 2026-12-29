<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { errorMessage, request } from '../api'
import type { PronunciationEntry } from '../types'
import AppIcon from './AppIcon.vue'

const emit = defineEmits<{ busy: [value: boolean]; changed: [] }>()
const query = ref('')
const entries = ref<PronunciationEntry[]>([])
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const editing = ref(false)
const editingId = ref<number | null>(null)
const source = ref('')
const replacement = ref('')
let controller: AbortController | null = null
let searchTimer: ReturnType<typeof setTimeout> | undefined
let generation = 0

function setBusy(value: boolean) {
  busy.value = value
  emit('busy', value)
}

function cancelSearch() {
  clearTimeout(searchTimer)
  ++generation
  controller?.abort()
}

async function search() {
  cancelSearch()
  const current = generation
  controller = new AbortController()
  loading.value = true
  error.value = ''
  try {
    const result = await request<PronunciationEntry[]>(`/pronunciations?q=${encodeURIComponent(query.value)}`, { signal: controller.signal })
    if (current === generation) entries.value = result
  } catch (cause) {
    if (current === generation && !(cause instanceof DOMException && cause.name === 'AbortError')) error.value = errorMessage(cause)
  } finally {
    if (current === generation) loading.value = false
  }
}

watch(query, () => {
  cancelSearch()
  loading.value = true
  searchTimer = setTimeout(() => { if (!busy.value) void search() }, 200)
})

function edit(entry?: PronunciationEntry) {
  if (busy.value) return
  editingId.value = entry?.id ?? null
  source.value = entry?.source ?? ''
  replacement.value = entry?.replacement ?? ''
  error.value = ''
  notice.value = ''
  editing.value = true
}

async function save() {
  if (busy.value || !source.value.trim() || !replacement.value.trim()) return
  cancelSearch()
  setBusy(true)
  error.value = ''
  notice.value = ''
  try {
    await request<PronunciationEntry>(editingId.value === null ? '/pronunciations' : `/pronunciations/${editingId.value}`, {
      method: editingId.value === null ? 'POST' : 'PUT',
      body: JSON.stringify({ source: source.value.trim(), replacement: replacement.value.trim() }),
    })
    editing.value = false
    notice.value = 'Замена сохранена.'
    emit('changed')
    await search()
  } catch (cause) {
    error.value = errorMessage(cause)
    loading.value = false
  } finally {
    setBusy(false)
  }
}

async function remove(entry: PronunciationEntry) {
  if (busy.value || !window.confirm(`Удалить замену «${entry.source} → ${entry.replacement}»?`)) return
  cancelSearch()
  setBusy(true)
  error.value = ''
  notice.value = ''
  try {
    await request<void>(`/pronunciations/${entry.id}`, { method: 'DELETE' })
    if (editingId.value === entry.id) editing.value = false
    notice.value = 'Замена удалена.'
    emit('changed')
    await search()
  } catch (cause) {
    error.value = errorMessage(cause)
    loading.value = false
  } finally {
    setBusy(false)
  }
}

onMounted(() => void search())
onBeforeUnmount(cancelSearch)
</script>

<template>
  <section aria-label="Замены" :aria-busy="busy">
    <p class="muted dictionary-intro">Как читать сокращения и другие выражения: например, т.д. → так далее, СССР → эс эс эс эр.</p>
    <p class="small muted">Регистр и пробелы после внутренних точек не учитываются: т.д. = т. д. Латинские и кириллические буквы различаются. Ударение отдельного вхождения важнее замены; замена важнее общего ударения. Исходный текст не меняется.</p>
    <div class="dictionary-toolbar">
      <label class="search-field"><AppIcon name="search" /><input v-model="query" type="search" :disabled="busy" placeholder="Найти замену" aria-label="Поиск замен" /></label>
      <button class="button" :disabled="busy" @click="edit()"><AppIcon name="plus" />Добавить замену</button>
    </div>
    <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="success-note" role="status">{{ notice }}</p>
    <form v-if="editing" class="dictionary-editor" @submit.prevent="save">
      <div class="dictionary-editor-heading"><h3>{{ editingId === null ? 'Новая замена' : 'Изменить замену' }}</h3><button type="button" class="icon-button" :disabled="busy" aria-label="Отменить изменение замены" @click="editing = false"><AppIcon name="close" :size="18" /></button></div>
      <label class="field-label" for="replacement-source">Что заменить</label>
      <input id="replacement-source" v-model="source" class="text-input" :disabled="busy" required autocomplete="off" placeholder="Например, т.д." />
      <label class="field-label" for="replacement-text">Как произносить</label>
      <input id="replacement-text" v-model="replacement" class="text-input" :disabled="busy" required autocomplete="off" placeholder="Например, так далее" />
      <div class="button-row"><button type="submit" class="button primary" :disabled="busy || !source.trim() || !replacement.trim()">{{ busy ? 'Сохраняем…' : 'Сохранить замену' }}</button></div>
    </form>
    <p v-if="loading" class="empty-note" role="status">Ищем замены…</p>
    <template v-else>
      <div class="list-caption"><span>{{ entries.length }} записей</span><span>Произношение</span></div>
      <ul v-if="entries.length" class="dictionary-list replacement-list">
        <li v-for="entry in entries" :key="entry.id">
          <button class="dictionary-word" :disabled="busy" :aria-label="`Изменить замену: ${entry.source}`" @click="edit(entry)"><span>{{ entry.source }}</span><strong>{{ entry.replacement }}</strong></button>
          <button class="icon-button" :disabled="busy" :aria-label="`Удалить замену: ${entry.source}`" @click="remove(entry)"><AppIcon name="trash" :size="18" /></button>
        </li>
      </ul>
      <div v-else class="dictionary-empty"><AppIcon name="book" :size="32" /><h3>{{ error ? 'Не удалось загрузить замены' : query ? 'Замены не найдены' : 'Замен пока нет' }}</h3><p class="muted small">{{ error ? 'Попробуйте повторить загрузку.' : query ? 'Измените запрос или добавьте новую замену.' : 'Добавьте своё сокращение или выражение и укажите, как его читать.' }}</p><button v-if="error" class="button" :disabled="busy" @click="search">Повторить загрузку</button></div>
    </template>
  </section>
</template>
