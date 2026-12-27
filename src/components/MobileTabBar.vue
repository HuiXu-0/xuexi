<script setup>
import AppIcon from './AppIcon.vue'
import { useMobileTabBarViewModel } from '../viewmodels/components/MobileTabBarViewModel.js'

const { router, isMobile, tabs, activeRoute } = useMobileTabBarViewModel()
</script>

<template>
  <nav v-if="isMobile" class="tab-bar" aria-label="底部导航">
    <button
      v-for="t in tabs"
      :key="t.route + t.label"
      class="tab-item"
      :class="{ active: activeRoute === t.route }"
      :aria-current="activeRoute === t.route ? 'page' : undefined"
      @click="router.push({ name: t.route })"
    >
      <span class="tab-icon"><AppIcon :name="t.icon" /></span>
      <span class="tab-label">{{ t.label }}</span>
    </button>
  </nav>
</template>
