<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ word: string; modelValue: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const letters = computed(() => Array.from(props.word))
const selected = computed(() => {
  const prefix = props.modelValue.split('+')[0]
  return props.modelValue.includes('+') ? Array.from(prefix).length : -1
})
const vowel = (letter: string) => /^[аеёиоуыэюя]$/i.test(letter)
function choose(index: number) {
  const text = [...letters.value]
  text.splice(index, 0, '+')
  emit('update:modelValue', text.join(''))
}
</script>

<template>
  <div class="stress-picker" role="group" aria-label="Выберите ударную гласную">
    <template v-for="(letter, index) in letters" :key="index">
      <button v-if="vowel(letter)" type="button" class="stress-vowel" :class="{ chosen: selected === index }" :aria-pressed="selected === index" :aria-label="`Ударение на ${letter}, буква ${index + 1}`" :disabled="disabled" @click="choose(index)">{{ letter }}<span aria-hidden="true" class="stress-mark">́</span></button>
      <span v-else class="stress-consonant">{{ letter }}</span>
    </template>
  </div>
</template>
