<script setup>
import AppIcon from './AppIcon.vue'
import { useAdminShellViewModel } from '../viewmodels/components/AdminShellViewModel.js'

const props = defineProps({
  /** 路由 name，与 adminNav 的 key 对应 */
  module: { type: String, required: true },
  /** 页面主标题 */
  title: { type: String, required: true },
  /** 页面说明 */
  desc: { type: String, default: '' },
  /** 标题上方的小标 */
  kicker: { type: String, default: 'PLATFORM OPERATIONS' },
  /** 右上角自定义内容 */
  hasActions: { type: Boolean, default: false },
})

const { go, adminNav } = useAdminShellViewModel(props)
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">{{ kicker }}</div>
        <h1>{{ title }}</h1>
        <p>{{ desc }}</p>
      </div>
      <div v-if="$slots.actions" class="page-heading-actions">
        <slot name="actions" />
      </div>
    </div>

    <label class="admin-module-picker">切换模块
      <select class="page-select" :value="module" @change="go($event.target.value)">
        <option v-for="m in adminNav" :key="m.key" :value="m.key">{{ m.title }}</option>
      </select>
    </label>
    <nav class="admin-modules" aria-label="管理模块">
      <button
        v-for="m in adminNav"
        :key="m.key"
        class="admin-module-btn"
        :class="{ active: m.key === module }"
        type="button"
        :aria-current="m.key === module ? 'page' : undefined"
        @click="go(m.key)"
      >
        <AppIcon :name="m.icon" />
        <span>{{ m.title }}</span>
      </button>
    </nav>

    <div class="page-panel mt-18">
      <slot />
    </div>
  </section>
</template>
