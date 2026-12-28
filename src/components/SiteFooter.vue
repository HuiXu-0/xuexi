<script setup>
import AppIcon from './AppIcon.vue'
import { useSiteFooterViewModel } from '../viewmodels/components/SiteFooterViewModel.js'

const { footerLinks } = useSiteFooterViewModel()
</script>

<template>
  <footer class="footer">
    <div class="container footer-inner">
      <div class="footer-brand">
        <span class="brand-title">校园学习平台</span>
        <span class="footer-tagline">· 学习资源、实践成果与知识协作</span>
      </div>

      <div class="footer-links">
        <button v-for="link in footerLinks" :key="link.modal" :data-modal="link.modal">
          {{ link.label }}
        </button>
      </div>

      <div>交互原型 · 演示数据</div>
    </div>
  </footer>
</template>
