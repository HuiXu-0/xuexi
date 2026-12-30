<script setup>
import AppIcon from './AppIcon.vue'
import { useRelatedBlockViewModel } from '../viewmodels/components/RelatedBlockViewModel.js'

const props = defineProps({
  /** 当前内容的资源编号（优先：服务端按同一分类/共同标签查询） */
  resourceId: { type: String, default: '' },
  /** 兼容旧的按标题定位（无 resourceId 时使用） */
  title: { type: String, default: '' },
  /** 最多显示几条 */
  limit: { type: Number, default: 4 },
  /** 区块标题 */
  heading: { type: String, default: '相关内容' },
})

const { related, open } = useRelatedBlockViewModel(props)
</script>

<template>
  <div v-if="related.length" class="related-block">
    <div class="related-head">
      <h3>{{ heading }}</h3>
      <span class="related-note">按分类与共同标签匹配，仅提供导航并重新校验权限</span>
    </div>
    <div class="related-grid">
      <button
        v-for="r in related"
        :key="r.id"
        class="related-item"
        type="button"
        @click="open(r)"
      >
        <span class="related-type">{{ r.typeLabel }}</span>
        <strong>{{ r.title }}</strong>
        <small>{{ r.reason }}</small>
        <span class="related-tags">
          <span v-for="t in r.tags" :key="t" class="search-meta-tag">{{ t }}</span>
        </span>
      </button>
    </div>
  </div>
</template>
