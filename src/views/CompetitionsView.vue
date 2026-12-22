<script setup>
const localMode = import.meta.env.DEV
import { readResource, resourceRevision } from '../services/resourceActions.js'
import { onMounted, ref, computed, watch } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import {
  competitionFilters,
  competitionStatusOptions,
  competitionChecklist,
} from '../data/pages.js'
import { showToast } from '../composables/useToast.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard } from '../services/resourceCard.js'

const category = ref('all')
const status = ref('all')
const query = ref('')

const {
  items: backendItems,
  error: listError,
  loading: listLoading,
  load: loadList,
} = useApiList('/api/resources?resource_type=competition&scope=published')

onMounted(loadList)

watch(resourceRevision, loadList)
const allItems = computed(() => backendItems.value.map(card => mapResourceCard(card, 'competition')))

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allItems.value.filter((c) => {
    const matchCat = category.value === 'all' || c.category === category.value
    const matchStatus = status.value === 'all' || c.status === status.value
    const matchQuery = !q || `${c.title} ${c.desc} ${c.keywords}`.toLowerCase().includes(q)
    return matchCat && matchStatus && matchQuery
  })
})

/** 空状态操作：清掉全部筛选条件 */
function resetFilter() {
  category.value = 'all'
  status.value = 'all'
  query.value = ''
  showToast('已清除筛选条件，显示全部竞赛线索。')
}

/** 空状态操作：直接打开提交竞赛线索表单 */
function openCreateCompetition(event) {
  openCreateForm('competition', createSchemas, event)
}

</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">COMPETITION TIMELINE</div>
        <h1>竞赛资源</h1>
        <p>
          从竞赛线索了解不同竞赛方向，继续查看参赛条件、所需能力、备赛资源和官方入口。未经官方确认的时间不得展示为确定安排。
        </p>
      </div>
      <div class="page-heading-actions">
        <button v-if="localMode" class="outline-btn" data-create="competition">提交竞赛线索</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>未经核实的竞赛仅供参考，请通过主办方确认日期及报名资格。</div>
    </div>

    <p v-if="listLoading" role="status">正在读取内容…</p>
    <div v-else-if="listError" class="page-callout" role="alert">
      读取失败：{{ listError }} <button class="mini-btn" @click="loadList">重试</button>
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
      </div>
    </div>

    <div class="page-section-head">
      <div>
        <h2>竞赛线索</h2>
        <p>浏览竞赛机会；实际日期以主办方公开信息为准。</p>
      </div>
      <span class="page-badge amber">具体安排以官网为准</span>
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
              <span class="comp-fact">{{ c.meta }}</span>
            </div>
          </div>
          <div class="comp-row-side">
            <span class="page-badge" :class="c.statusClass">{{ c.statusLabel }}</span>
            <button class="open-card" @click="readResource(c.resourceId, $event)">查看详情</button>
          </div>
        </div>
        <EmptyState
          v-if="!listError && !listLoading && !visible.length"
          icon="i-trophy"
          message="没有找到匹配的竞赛线索"
          hint="可尝试切换状态或分类。"
          action-text="清除筛选条件"
          @action="resetFilter"
        >
          <button v-if="localMode" class="mini-btn" @click="openCreateCompetition">提交竞赛线索</button>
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

