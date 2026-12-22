<script setup>
import { readResource, resourceRevision } from '../services/resourceActions.js'
import { onMounted, ref, computed, watch } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { resourceFilters } from '../data/pages.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { showToast } from '../composables/useToast.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard } from '../services/resourceCard.js'

const category = ref('all')
const query = ref('')

const {
  items: backendItems,
  error: listError,
  loading: listLoading,
  load: loadList,
} = useApiList('/api/resources?resource_type=external_resource&scope=published')

onMounted(loadList)

watch(resourceRevision, loadList)
const allResources = computed(() => backendItems.value.map(card => mapResourceCard(card, 'resource')))

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allResources.value.filter((r) => {
    const matchCat = category.value === 'all' || r.category === category.value
    const matchQuery = !q || `${r.title} ${r.desc} ${r.keywords}`.toLowerCase().includes(q)
    return matchCat && matchQuery
  })
})

/** 空状态操作：清掉筛选与关键词 */
function resetFilter() {
  category.value = 'all'
  query.value = ''
  showToast('已清除筛选条件，显示全部资源条目。')
}

/** 空状态操作：直接打开提交资源表单 */
function openCreateResource(event) {
  openCreateForm('resource', createSchemas, event)
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">RESOURCE DIRECTORY</div>
        <h1>学习资源导航</h1>
        <p>
          将互联网上已有的教程、文档、课程、工具和仓库整理为可检索的入口。平台保存资源元信息与原始链接，不默认复制第三方完整内容。
        </p>
      </div>
      <div class="page-heading-actions">
        <button class="solid-btn" data-create="resource">提交资源链接</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>资源条目应尽量标注原始链接、来源平台、作者或机构、适合基础和最近核实时间。用户查看资源不代表获得转载、复制或下载第三方内容的许可。</div>
    </div>

    <p v-if="listLoading" role="status">正在读取内容…</p>
    <div v-else-if="listError" class="page-callout" role="alert">
      读取失败：{{ listError }} <button class="mini-btn" @click="loadList">重试</button>
    </div>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <button
          v-for="f in resourceFilters"
          :key="f.value"
          class="page-filter-btn"
          :class="{ active: category === f.value }"
          @click="category = f.value"
        >
          {{ f.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <input
          v-model="query"
          class="page-input"
          placeholder="搜索资源名称、方向或形式…"
          aria-label="搜索资源导航"
        />
      </div>
    </div>

    <div class="page-card-grid">
      <article v-for="r in visible" :key="r.id" class="page-content-card">
        <div class="page-card-meta">
          <span
            v-for="(b, i) in r.badges"
            :key="i"
            class="page-badge"
            :class="b[0] || ''"
          >{{ b[1] }}</span>
        </div>
        <h3>{{ r.title }}</h3>
        <p>{{ r.desc }}</p>
        <div class="page-card-meta">
          <span v-for="m in r.metas" :key="m">{{ m }}</span>
        </div>
        <div class="page-card-footer">
          <span class="page-badge" :class="r.footBadge[0]">{{ r.footBadge[1] }}</span>
          <button v-if="r.resourceId" class="open-card" @click="readResource(r.resourceId, $event)">查看条目</button>
          <button v-else class="mini-btn" :data-page-item="r.title">查看条目</button>
        </div>
      </article>

      <EmptyState
        v-if="!listError && !listLoading && !visible.length"
        icon="i-external"
        message="没有找到匹配的资源条目"
        hint="可尝试更短的关键词、切换到「全部」分类，或提交一条资源链接。"
        action-text="清除筛选条件"
        @action="resetFilter"
      >
        <button class="mini-btn" @click="openCreateResource">提交资源链接</button>
      </EmptyState>
    </div>
  </section>
</template>

