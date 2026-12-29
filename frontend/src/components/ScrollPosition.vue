<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ target?: HTMLElement; content?: HTMLElement }>()
const emit = defineEmits<{ navigate: [] }>()
const position = ref(0)
const maximum = ref(0)
const percentage = computed(() => maximum.value > 0 ? Math.round(position.value / maximum.value * 100) : 0)

watch(() => [props.target, props.content], (_, __, cleanup) => {
  const target = props.target
  if (!target) return
  const update = () => {
    maximum.value = Math.max(0, target.scrollHeight - target.clientHeight)
    position.value = Math.max(0, Math.min(maximum.value, target.scrollTop))
  }
  const observer = new ResizeObserver(update)
  observer.observe(target)
  if (props.content) observer.observe(props.content)
  target.addEventListener('scroll', update, { passive: true })
  update()
  cleanup(() => {
    observer.disconnect()
    target.removeEventListener('scroll', update)
  })
}, { immediate: true, flush: 'post' })

function navigate(top: number) {
  if (!props.target || maximum.value === 0) return
  emit('navigate')
  props.target.scrollTo({ top, behavior: 'instant' })
  position.value = Math.max(0, Math.min(maximum.value, props.target.scrollTop))
}

function move(event: Event) {
  navigate(Number((event.target as HTMLInputElement).value))
}
</script>

<template>
  <div class="scroll-position" role="group" aria-label="Навигация по тексту">
    <button class="scroll-endpoint to-start" aria-label="К началу текста" title="К началу текста" :disabled="maximum === 0 || position <= 0" @click="navigate(0)"><AppIcon name="arrow" :size="18" /></button>
    <div class="scroll-track">
      <span class="scroll-percentage" :style="{ top: `calc(18px + (100% - 36px) * ${percentage / 100})` }" aria-hidden="true">{{ percentage }}%</span>
      <input class="scroll-range" type="range" aria-label="Положение в тексте" :aria-controls="target?.id" :aria-valuetext="`${percentage}% прокрутки текста`" min="0" :max="maximum || 1" step="1" :value="position" :disabled="maximum === 0" @input="move" />
    </div>
    <button class="scroll-endpoint to-end" aria-label="К концу текста" title="К концу текста" :disabled="maximum === 0 || position >= maximum - 1" @click="navigate(maximum)"><AppIcon name="arrow" :size="18" /></button>
  </div>
</template>

<style scoped>
.scroll-position { position: absolute; inset: 12px 8px 12px auto; width: 62px; display: flex; flex-direction: column; align-items: flex-end; gap: 7px; }
.scroll-endpoint { display: grid; place-items: center; width: 30px; height: 32px; flex-shrink: 0; padding: 0; border: 1px solid var(--line); border-radius: 4px; background: var(--paper); color: var(--accent); }
.scroll-endpoint:hover:not(:disabled) { background: var(--paper-deep); border-color: var(--accent); }
.to-start svg { transform: rotate(-90deg); }
.to-end svg { transform: rotate(90deg); }
.scroll-track { position: relative; flex: 1; min-height: 36px; width: 100%; }
.scroll-percentage { position: absolute; left: 0; transform: translateY(-50%); font-size: 13px; font-variant-numeric: tabular-nums; color: var(--accent); pointer-events: none; }
.scroll-range { appearance: none; -webkit-appearance: none; position: absolute; inset: 0 0 0 auto; writing-mode: vertical-lr; direction: ltr; width: 30px; height: 100%; margin: 0; padding: 0 11px; background: transparent; cursor: pointer; }
.scroll-range::-webkit-slider-runnable-track { width: 8px; height: 100%; border-radius: 4px; background: var(--line); }
.scroll-range::-webkit-slider-thumb { appearance: none; -webkit-appearance: none; width: 8px; height: 36px; border-radius: 4px; background: var(--accent); }
.scroll-range::-moz-range-track { width: 8px; height: 100%; border-radius: 4px; background: var(--line); }
.scroll-range::-moz-range-thumb { width: 8px; height: 36px; border: 0; border-radius: 4px; background: var(--accent); }
.scroll-range:disabled { cursor: default; opacity: .4; }
@media (max-width: 720px) {
  .scroll-position { right: 3px; width: 56px; }
  .scroll-percentage { font-size: 12px; }
}
</style>
