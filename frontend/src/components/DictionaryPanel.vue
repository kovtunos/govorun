<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { displayStress, errorMessage, request } from '../api'
import type { DictionaryEntry } from '../types'
import ModalShell from './ModalShell.vue'
import AppIcon from './AppIcon.vue'
import StressPicker from './StressPicker.vue'
import ReplacementPanel from './ReplacementPanel.vue'
import DictionaryTransfer from './DictionaryTransfer.vue'

defineProps<{ previewing: boolean; audioError: string }>()
const emit = defineEmits<{ close: []; changed: []; preview: [text: string]; stopPreview: [] }>()
const query = ref('')
const entries = ref<DictionaryEntry[]>([])
const loading = ref(true)
const busy = ref(false)
const replacementBusy = ref(false)
const transferBusy = ref(false)
const refreshingAfterImport = ref(false)
const replacementRevision = ref(0)
const locked = computed(() => busy.value || replacementBusy.value || transferBusy.value || refreshingAfterImport.value)
const tab = ref<'stress' | 'replacements'>('stress')

function selectTab(next: 'stress' | 'replacements') {
  if (locked.value) return
  emit('stopPreview')
  tab.value = next
}
const error = ref('')
const notice = ref('')
const editing = ref(false)
const existingWord = ref<string | null>(null)
const word = ref('')
const stressed = ref('')
let controller: AbortController | null = null
let searchTimer: ReturnType<typeof setTimeout> | undefined
let searchGeneration = 0

async function search() {
  const generation = ++searchGeneration
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  try {
    const result = await request<DictionaryEntry[]>(`/dictionary?q=${encodeURIComponent(query.value)}`, { signal: controller.signal })
    if (generation === searchGeneration) entries.value = result
  } catch (cause) {
    if (generation === searchGeneration && !(cause instanceof DOMException && cause.name === 'AbortError')) error.value = errorMessage(cause)
  } finally {
    if (generation === searchGeneration) loading.value = false
  }
}

watch(query, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => void search(), 200)
})

function setTransferBusy(value: boolean) {
  transferBusy.value = value
  if (value) {
    notice.value = ''
    emit('stopPreview')
  }
}

async function imported() {
  refreshingAfterImport.value = true
  error.value = ''
  notice.value = ''
  clearTimeout(searchTimer)
  replacementRevision.value++
  emit('stopPreview')
  emit('changed')
  try {
    await search()
  } finally {
    refreshingAfterImport.value = false
  }
}

function edit(entry?: DictionaryEntry) {
  if (locked.value) return
  emit('stopPreview')
  error.value = ''
  notice.value = ''
  existingWord.value = entry?.word || null
  word.value = entry?.word || ''
  stressed.value = entry?.stressed || ''
  editing.value = true
}

function updateWord(event: Event) {
  word.value = (event.target as HTMLInputElement).value
  stressed.value = ''
  emit('stopPreview')
}

async function save() {
  if (!word.value.trim() || !stressed.value || locked.value) return
  busy.value = true
  error.value = ''
  emit('stopPreview')
  try {
    await request<DictionaryEntry>('/dictionary', { method: 'PUT', body: JSON.stringify({ word: word.value.trim(), stressed: stressed.value }) })
    editing.value = false
    notice.value = 'Произношение сохранено в общем словаре.'
    emit('changed')
    await search()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function remove(entry: DictionaryEntry) {
  if (locked.value) return
  if (!window.confirm(`Удалить «${entry.word}» из общего словаря? Исправления отдельных вхождений останутся.`)) return
  busy.value = true
  error.value = ''
  emit('stopPreview')
  try {
    await request<void>(`/dictionary/${encodeURIComponent(entry.word)}`, { method: 'DELETE' })
    if (existingWord.value === entry.word) editing.value = false
    notice.value = 'Запись удалена. Исправления отдельных вхождений сохранены.'
    emit('changed')
    await search()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

onMounted(() => void search())
onBeforeUnmount(() => {
  ++searchGeneration
  controller?.abort()
  clearTimeout(searchTimer)
  emit('stopPreview')
})
</script>

<template>
  <ModalShell title="Словари произношения" wide :busy="locked" @close="!locked && emit('close')">
    <div class="modal-body dictionary-body">
      <DictionaryTransfer :disabled="busy || replacementBusy || refreshingAfterImport" @busy="setTransferBusy" @imported="imported" />
      <div class="mode-tabs dictionary-tabs" role="group" aria-label="Словари произношения">
        <button :class="{ active: tab === 'stress' }" :aria-pressed="tab === 'stress'" :disabled="locked" @click="selectTab('stress')">Ударения</button>
        <button :class="{ active: tab === 'replacements' }" :aria-pressed="tab === 'replacements'" :disabled="locked" @click="selectTab('replacements')">Замены</button>
      </div>
      <fieldset v-if="tab === 'replacements'" class="dictionary-body dictionary-replacement-fields" :disabled="transferBusy || refreshingAfterImport" :inert="transferBusy || refreshingAfterImport">
        <ReplacementPanel :key="replacementRevision" @busy="replacementBusy = $event" @changed="emit('stopPreview'); emit('changed')" />
      </fieldset>
      <section v-show="tab === 'stress'" aria-label="Ударения">
      <p class="muted">Ваши ударения для точной формы слова. Общий словарь работает во всей библиотеке; исправления отдельных вхождений имеют приоритет.</p>
      <div class="dictionary-toolbar">
        <label class="search-field"><AppIcon name="search" /><input v-model="query" type="search" :disabled="locked" placeholder="Найти слово" aria-label="Поиск в словаре" /></label>
        <button class="button" :disabled="locked" @click="edit()"><AppIcon name="plus" />Добавить</button>
      </div>
      <p v-if="error || audioError" class="inline-error" role="alert">{{ error || audioError }}</p>
      <p v-if="notice" class="success-note" role="status">{{ notice }}</p>
      <form v-if="editing" class="dictionary-editor" @submit.prevent="save">
        <div class="dictionary-editor-heading"><h3>{{ existingWord ? 'Изменить ударение' : 'Новое слово' }}</h3><button type="button" class="icon-button" :disabled="locked" aria-label="Отменить изменение записи" @click="editing = false; emit('stopPreview')"><AppIcon name="close" :size="18" /></button></div>
        <label class="field-label" for="dictionary-word">Слово без знака ударения</label>
        <input id="dictionary-word" class="text-input" :value="word" :readonly="!!existingWord" :disabled="locked" autocomplete="off" placeholder="Например, замок" @input="updateWord" />
        <template v-if="word.trim()">
          <p class="small muted">Выберите ударную гласную.</p>
          <StressPicker v-model="stressed" :word="word.trim()" :disabled="locked" @update:model-value="emit('stopPreview')" />
        </template>
        <div class="button-row">
          <button type="submit" class="button primary" :disabled="!stressed || !word.trim() || locked">{{ busy ? 'Сохраняем…' : 'Сохранить в словарь' }}</button>
          <button type="button" class="button" :disabled="!stressed || locked || previewing" @click="emit('preview', stressed)"><AppIcon name="sound" />{{ previewing ? 'Подготовка…' : 'Послушать' }}</button>
        </div>
      </form>
      <p v-if="loading" class="empty-note" role="status">Ищем слова…</p>
      <template v-else>
        <div class="list-caption"><span>{{ entries.length }} записей</span><span>Ударение</span></div>
        <ul v-if="entries.length" class="dictionary-list">
          <li v-for="entry in entries" :key="entry.word">
            <button class="dictionary-word" :disabled="locked" :aria-label="`Изменить ударение: ${entry.word}`" @click="edit(entry)"><span>{{ entry.word }}</span><strong>{{ displayStress(entry.stressed) }}</strong></button>
            <button class="icon-button" :disabled="locked" :aria-label="`Удалить ${entry.word} из словаря`" @click="remove(entry)"><AppIcon name="trash" :size="18" /></button>
          </li>
        </ul>
        <div v-else class="dictionary-empty"><AppIcon name="book" :size="32" /><h3>{{ query ? 'Слово не найдено' : 'Словарь ещё не заполнен' }}</h3><p class="muted small">{{ query ? 'Измените запрос или добавьте новую запись.' : 'Выберите гласную в слове и сохраните ударение здесь — или прямо во время чтения.' }}</p></div>
      </template>
      </section>
    </div>
  </ModalShell>
</template>

<style scoped>
.dictionary-replacement-fields {
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}
</style>
