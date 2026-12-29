<script setup lang="ts">
import { ref } from 'vue'
import type { Token } from '../types'
import ModalShell from './ModalShell.vue'
import StressPicker from './StressPicker.vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ token: Token; busy: boolean; previewing: boolean; error: string }>()
const emit = defineEmits<{
  close: []
  save: [stressed: string, scope: 'local' | 'global']
  preview: [text: string]
  clear: []
  stopPreview: []
}>()
const stressed = ref(props.token.stressed || '')
</script>

<template>
  <ModalShell title="Точное произношение" :busy="busy" @close="emit('close')">
    <div class="modal-body">
      <p class="eyebrow">Нажмите на ударную гласную</p>
      <StressPicker v-model="stressed" :word="token.text" :disabled="busy" @update:model-value="emit('stopPreview')" />
      <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
      <p class="muted small">Исходный текст не изменится. Исправление этого вхождения всегда важнее общего словаря.</p>
      <button class="button preview-button" :disabled="!stressed || busy || previewing" @click="emit('preview', stressed)"><AppIcon name="sound" />{{ previewing ? 'Подготовка звука…' : 'Послушать слово' }}</button>
      <div class="pronunciation-actions">
        <button class="button primary" :disabled="!stressed || busy" @click="emit('save', stressed, 'local')">{{ busy ? 'Сохраняем…' : 'Только это вхождение' }}</button>
        <button class="button" :disabled="!stressed || busy" @click="emit('save', stressed, 'global')">Добавить в общий словарь</button>
      </div>
      <p class="small muted">Общий словарь применяется ко всем вхождениям точной формы слова, без учёта регистра. Другие формы слова не меняются.</p>
      <button v-if="token.scope === 'local'" class="text-button danger" :disabled="busy" @click="emit('clear')">Убрать исправление этого вхождения</button>
    </div>
  </ModalShell>
</template>
