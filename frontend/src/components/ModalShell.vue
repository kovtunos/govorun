<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from './AppIcon.vue'

defineProps<{ title: string; wide?: boolean; busy?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
let previousFocus: HTMLElement | null = null

onMounted(() => {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.showModal()
})
onBeforeUnmount(() => {
  dialog.value?.close()
  previousFocus?.focus({ preventScroll: true })
})
</script>

<template>
  <dialog ref="dialog" class="modal" :class="{ 'modal-wide': wide }" aria-labelledby="modal-title" @cancel.prevent="!busy && emit('close')" @click="event => event.target === dialog && !busy && emit('close')">
    <header class="modal-header">
      <h2 id="modal-title">{{ title }}</h2>
      <button class="icon-button" aria-label="Закрыть окно" :disabled="busy" @click="emit('close')"><AppIcon name="close" /></button>
    </header>
    <slot />
  </dialog>
</template>
