<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'

const props = defineProps<{ date: string | null; disabled: boolean }>()
const emit = defineEmits<{ changes: []; undo: [] }>()
const root = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const dateLabel = computed(() => props.date && new Date(props.date).toLocaleString('ru-RU', {
  day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit',
}))
function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) open.value = false
}
function close() {
  open.value = false
  trigger.value?.focus()
}
function choose(action: 'changes' | 'undo') {
  close()
  if (action === 'changes') emit('changes')
  else emit('undo')
}
onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>

<template>
  <div ref="root" class="cleanup-history" @keydown.esc="open && (close(), $event.stopPropagation())" @focusout="!root?.contains($event.relatedTarget as Node | null) && (open = false)">
    <button ref="trigger" class="history-trigger" aria-label="Последняя очистка" title="Последняя очистка" :aria-expanded="open" :disabled="disabled" @click="open = !open"><svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m3 6 5 5 5-5" /></svg></button>
    <div v-if="open" class="history-panel">
      <div class="history-caption">Последняя очистка<template v-if="dateLabel"> · {{ dateLabel }}</template></div>
      <button @click="choose('changes')">Посмотреть, что удалено</button>
      <button @click="choose('undo')">Вернуть текст до очистки</button>
    </div>
  </div>
</template>
