<script setup lang="ts">
import { ref } from 'vue'
import AppIcon from './AppIcon.vue'

const options = [
  { mode: 'system', icon: 'monitor', label: 'Как в системе' },
  { mode: 'light', icon: 'sun', label: 'Светлая' },
  { mode: 'dark', icon: 'moon', label: 'Тёмная' },
] as const

type Mode = typeof options[number]['mode']
const root = document.documentElement
const selected = ref(root.dataset.theme || 'system')

function select(mode: Mode) {
  selected.value = mode
  root.dataset.theme = mode
  try {
    if (mode === 'system') localStorage.removeItem('govorun.theme')
    else localStorage.setItem('govorun.theme', mode)
  } catch { /* The selection still applies to this page when storage is disabled. */ }
}
</script>

<template>
  <div class="theme-picker" role="group" aria-label="Тема">
    <button v-for="option in options" :key="option.mode" type="button" class="icon-button"
      :title="option.label" :aria-label="option.label" :aria-pressed="selected === option.mode"
      @click="select(option.mode)"><AppIcon :name="option.icon" :size="18" /></button>
  </div>
</template>
