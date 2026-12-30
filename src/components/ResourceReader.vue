<script setup>
import AppIcon from './AppIcon.vue'
import { useResourceReaderViewModel } from '../viewmodels/components/ResourceReaderViewModel.js'

const props = defineProps({ id: { type: String, required: true } })
const emit = defineEmits(['title'])

const { busy, ready, savedError, refresh, toggle, card, paragraphs, failure, unavailable, saved, sourceUrl, fields, load, closeModal, authStore, usageLicenseMeta } = useResourceReaderViewModel(props, emit)
</script>

<template>
  <div class="modal-body reading-body" tabindex="0" role="region" aria-label="资料正文">
    <p v-if="failure" role="alert">{{ failure }}</p>
    <p v-else-if="!card" role="status">正在读取，请稍候…</p>
    <template v-else>
      <h3 v-if="card.title.length > 50" class="reading-title">{{ card.title }}</h3>
      <p v-for="(paragraph, index) in paragraphs" :key="index" class="reading-text">{{ paragraph }}</p>
      <a v-if="sourceUrl" class="text-link" :href="sourceUrl" target="_blank" rel="noopener noreferrer">
        打开原始资源（站外） <AppIcon name="i-external" />
      </a>
      <div class="modal-info">
        <div v-for="[label, value] in fields" :key="label" class="info-cell">
          <span>{{ label }}</span><strong>{{ value }}</strong>
        </div>
      </div>
      <div class="form-help">{{ usageLicenseMeta(card.license_code).desc }}</div>
    </template>
  </div>
  <div class="reader-footer">
    <p v-if="card && savedError" role="alert">{{ savedError }}</p>
    <div class="page-actions">
      <button class="outline-btn" @click="closeModal">关闭详情</button>
      <button v-if="failure && !unavailable" class="solid-btn" @click="load">重新读取</button>
      <template v-if="card && authStore.loggedIn && card.status === 'published'">
        <button v-if="savedError" class="solid-btn" @click="refresh">刷新收藏</button>
        <button v-else class="solid-btn" :disabled="busy || !ready" :aria-pressed="saved" @click="toggle(id)">
          <AppIcon :name="saved ? 'i-check' : 'i-bookmark'" />{{ busy ? '同步中…' : saved ? '取消收藏' : '收藏' }}
        </button>
      </template>
    </div>
  </div>
</template>
