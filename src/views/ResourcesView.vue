<script setup>
import { onMounted, ref, computed } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { resourceFilters, resources } from '../data/pages.js'
import { demoStore } from '../stores/demo.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { showToast } from '../composables/useToast.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard, mergeByTitle } from '../services/resourceCard.js'

const category = ref('all')
const query = ref('')

const categoryLabels = {
  programming: '编程基础',
  ai: '人工智能',
  hardware: '嵌入式与硬件',
  math: '数学基础',
  competition: '竞赛资源',
  other: '其他',
}

/**
 * 从后端读列表。
 *
 * 后端不可达（静态站点访问不到本机 8000 端口）时退回前端自带的静态数据，
 * 并在界面上说明「当前展示的是内置示例内容」——
 * 不能让用户以为看到的是真实数据。
 */
const {
  items: backendItems,
  error: listError,
  loading: listLoading,
  load: loadList,
} = useApiList('/api/resources?resource_type=external_resource&scope=published', { fallback: resources })

onMounted(loadList)

const allResources = computed(() => {
  const local = [
    ...demoStore.resources.map((r) => ({
      id: `local-${r.title}`,
      category: r.category || 'other',
      badges: [[null, categoryLabels[r.category] || '其他'], ['green', '外部资源入口']],
      demoLabel: '本地新建',
      title: r.title,
      desc: r.description || '尚未填写简介。',
      metas: [`来源：${r.source || '待补充'}`, '最近核实：待核实'],
      footBadge: ['amber', '用户提交 · 待核实'],
      detailItem: null,
      keywords: `${r.title} ${r.description || ''} ${r.source || ''} ${r.url || ''}`,
      isLocal: true,
    })),
  ]
  /**
   * 后端优先。
   *
   * - 后端可达 → 显示后端内容 + 本地新建（按标题去重）
   * - 后端不可达 → 退回静态示例数据，并在界面上标注
   *
   * 静态数据本身已经由种子导入数据库，所以后端可达时**不能再拼一遍** ——
   * 那会让同一条内容出现两次。
   */
  if (listError.value) return [...local, ...resources]
  return mergeByTitle(
    backendItems.value.map((card) => mapResourceCard(card, 'resource')),
    local,
  )
})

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

    <!-- 后端不可达时退回静态示例数据 —— 必须说清楚，否则用户以为看到的是真实数据 -->
    <div v-if="listError" class="page-callout">
      <AppIcon name="i-info" />
      <div>
        当前展示的是<strong>内置示例内容</strong> —— 后端未连接，读取失败：{{ listError }}。
        启动本机后端后，本页会自动改为显示数据库中的真实内容。
      </div>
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
          <button v-if="r.detailItem" class="open-card" :data-item="r.detailItem">查看条目</button>
          <button v-else class="mini-btn" :data-page-item="r.title">查看条目</button>
        </div>
      </article>

      <EmptyState
        v-if="!visible.length"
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

