<script setup>
import { onMounted, ref, computed } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import {
  competitionFilters,
  competitionStatusOptions,
  competitionYearOptions,
  competitionTimeline,
  competitionChecklist,
} from '../data/pages.js'
import { demoStore } from '../stores/demo.js'
import { showToast } from '../composables/useToast.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard, mergeByTitle } from '../services/resourceCard.js'

const category = ref('all')
const status = ref('all')
const year = ref('2026')
const query = ref('')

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
} = useApiList('/api/resources?resource_type=competition&scope=published', { fallback: competitionTimeline })

onMounted(loadList)

const allItems = computed(() => {
  const local = [
    ...demoStore.competitions.map((c) => ({
      id: `local-${c.title}`,
      icon: 'i-calendar',
      category: 'all',
      status: 'verify',
      statusLabel: '待核实',
      statusClass: 'amber',
      title: c.title,
      desc: c.description || '提交者提供的竞赛线索，等待核实。',
      meta: `来源：${c.host || '待补充'} · 官方链接：待核实 · 最后核实时间：待记录`,
      keywords: `${c.title} ${c.host || ''} ${c.description || ''}`,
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
  if (listError.value) return [...local, ...competitionTimeline]
  return mergeByTitle(
    backendItems.value.map((card) => mapResourceCard(card, 'competition')),
    local,
  )
})

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allItems.value.filter((c) => {
    const matchCat = category.value === 'all' || c.category === category.value
    const matchStatus = status.value === 'all' || c.status === status.value
    const matchYear = year.value !== '2025' || c.status === 'history'
    const matchQuery = !q || `${c.title} ${c.desc} ${c.keywords}`.toLowerCase().includes(q)
    return matchCat && matchStatus && matchYear && matchQuery
  })
})

/** 空状态操作：清掉全部筛选条件 */
function resetFilter() {
  category.value = 'all'
  status.value = 'all'
  year.value = '2026'
  query.value = ''
  showToast('已清除筛选条件，显示全部竞赛线索。')
}

/** 空状态操作：直接打开提交竞赛线索表单 */
function openCreateCompetition(event) {
  openCreateForm('competition', createSchemas, event)
}

function onYearChange() {
  showToast(
    year.value === '2025'
      ? '已切换历史年份视图；当前仅有少量往届参考演示条目。'
      : '已切换到 2026 年视图；日期仍需以官方信息核实。'
  )
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">COMPETITION TIMELINE</div>
        <h1>竞赛资源</h1>
        <p>
          从全年时间轴了解不同竞赛方向，继续查看参赛条件、所需能力、备赛资源和官方入口。未经官方确认的时间不得展示为确定安排。
        </p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-create="competition">提交竞赛线索</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>本页为产品结构演示，不包含已核实的当年赛事日程。真实竞赛条目应记录官方来源、最后核实时间，并区分正式日期、预计日期和往届参考。</div>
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
          v-for="f in competitionFilters"
          :key="f.value"
          class="page-filter-btn"
          :class="{ active: category === f.value }"
          @click="category = f.value"
        >
          {{ f.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <label class="sr-only" for="competitionStatusFilter">竞赛状态筛选</label>
        <select id="competitionStatusFilter" v-model="status" class="page-select">
          <option v-for="o in competitionStatusOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
        <select v-model="year" class="page-select" aria-label="选择年份" @change="onYearChange">
          <option v-for="o in competitionYearOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
      </div>
    </div>

    <div class="page-section-head">
      <div>
        <h2>全年时间轴</h2>
        <p>按月份浏览竞赛机会；实际日期以主办方公开信息为准。</p>
      </div>
      <span class="page-badge amber">演示日程，不是官方安排</span>
    </div>

    <div class="page-layout-two">
      <div class="page-list">
        <input
          v-model="query"
          class="page-input mb-12"
          placeholder="搜索竞赛名称或方向…"
          aria-label="搜索竞赛"
        />
        <div v-for="c in visible" :key="c.id" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="c.icon" /></span>
          <div class="page-list-content">
            <strong>{{ c.title }}</strong>
            <p>{{ c.desc }}</p>
            <!-- 设计书 §5.4.3：来源、日期、状态与最后核实时间 -->
            <div class="comp-facts">
              <span class="comp-fact"><AppIcon name="i-external" />来源：{{ c.source }}</span>
              <span class="comp-fact"><AppIcon name="i-calendar" />{{ c.dateRange }}</span>
              <span class="comp-fact"><AppIcon name="i-clock" />最后核实：{{ c.lastVerified }}</span>
              <span class="comp-fact"><AppIcon name="i-info" />{{ c.registerState }}</span>
            </div>
          </div>
          <div class="comp-row-side">
            <span class="page-badge" :class="c.statusClass">{{ c.statusLabel }}</span>
            <!-- 外部链接要明显说明将打开站外内容（设计书 §14.3） -->
            <span v-if="c.sourceUrl" class="comp-ext">
              <AppIcon name="i-external" />打开官网（站外）
            </span>
            <span v-else class="comp-ext disabled">
              <AppIcon name="i-info" />官方链接待录入
            </span>
          </div>
        </div>
        <EmptyState
          v-if="!visible.length"
          icon="i-trophy"
          message="没有找到匹配的竞赛线索"
          hint="可尝试切换状态、年份或分类，或提交一条竞赛线索供核实。"
          action-text="清除筛选条件"
          @action="resetFilter"
        >
          <button class="mini-btn" @click="openCreateCompetition">提交竞赛线索</button>
        </EmptyState>
      </div>

      <aside class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>查看竞赛前先确认</h2>
            <p>减少错过报名和误用过期信息。</p>
          </div>
        </div>
        <div v-for="item in competitionChecklist" :key="item.title" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="item.icon" /></span>
          <div class="page-list-content">
            <strong>{{ item.title }}</strong>
            <p>{{ item.desc }}</p>
          </div>
        </div>
        <button
          class="solid-btn w-full justify-center mt-12"
          data-route="resources"
        >
          查找备赛资源
        </button>
      </aside>
    </div>
  </section>
</template>

