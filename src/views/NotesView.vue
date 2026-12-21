<script setup>
import { onMounted, ref, computed } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import RelatedBlock from '../components/RelatedBlock.vue'
import { noteFilters, notes } from '../data/pages.js'
import { demoStore } from '../stores/demo.js'
import { showToast } from '../composables/useToast.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard, mergeByTitle } from '../services/resourceCard.js'
import { apiFetch } from '../services/api.js'
import { authStore } from '../stores/auth.js'
import { AGENT_KEYS, runAgent } from '../services/agentRuntime.js'

const category = ref('all')
const query = ref('')
const savedResourceIds = ref(new Set())
const savedNotes = ref([])
const myNotes = ref([])
const myNotesError = ref('')
const editingNote = ref(null)
const savingNote = ref(false)
const noteStatuses = {
  draft: '草稿', returned: '退回修改', hidden: '已下架', published: '已发布',
  pending: '审核中', review: '审核中', removed: '已拒绝', archived: '已归档',
}

const visibilityLabels = { personal: '仅自己可见', campus: '校内可见', public: '公开可见' }
const categoryLabels = { programming: '编程基础', hardware: '硬件与嵌入式', practice: '项目复盘', ai: '人工智能', other: '其他' }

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
} = useApiList('/api/resources?resource_type=platform_note&scope=published', { fallback: notes })

async function loadSaved() {
  try {
    const result = await apiFetch('/api/resources/saved')
    savedNotes.value = result.items || []
    savedResourceIds.value = new Set(savedNotes.value.map((item) => item.resource_id))
  } catch (_) {
    // 收藏按钮按单条请求处理错误；页面不把本地 demo 收藏冒充为服务器收藏。
    savedResourceIds.value = new Set()
    savedNotes.value = []
  }
}

async function loadMine() {
  if (!authStore.loggedIn) return
  try {
    const result = await apiFetch('/api/resources?resource_type=platform_note&scope=mine')
    myNotes.value = result.items || []
    myNotesError.value = ''
  } catch (error) {
    myNotesError.value = error.message || '我的笔记读取失败'
  }
}

onMounted(() => {
  loadList()
  loadSaved()
  loadMine()
})

const allNotes = computed(() => {
  const local = [
    ...demoStore.notes.map((n) => ({
      id: `local-${n.title}`,
      category: n.category || 'other',
      badges: [['blue', '学习笔记'], [null, visibilityLabels[n.visibility] || '范围待设置']],
      demoLabel: '本地新建',
      title: n.title,
      desc: n.content,
      tags: [categoryLabels[n.category] || '其他'],
      metas: ['作者：当前演示用户', `来源：${n.source || '未填写'}`],
      detailItem: null,
      keywords: `${n.title} ${n.content} ${n.category || ''} ${n.source || ''}`,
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
  if (listError.value) return [...local, ...notes]
  return mergeByTitle(
    backendItems.value.map((card) => mapResourceCard(card, 'note')),
    local,
  )
})

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allNotes.value.filter((n) => {
    const matchCat = category.value === 'all' || n.category === category.value
    const matchQuery = !q || `${n.title} ${n.desc} ${n.tags.join(' ')} ${n.keywords}`.toLowerCase().includes(q)
    return matchCat && matchQuery
  })
})

async function onSave(note) {
  if (!note.resourceId) {
    showToast('示例笔记不能加入账号收藏，请收藏已连接数据库的内容。')
    return
  }
  const wasSaved = savedResourceIds.value.has(note.resourceId)
  try {
    await apiFetch(`/api/resources/saved/${encodeURIComponent(note.resourceId)}`, {
      method: wasSaved ? 'DELETE' : 'PUT',
    })
    const next = new Set(savedResourceIds.value)
    if (wasSaved) next.delete(note.resourceId)
    else next.add(note.resourceId)
    savedResourceIds.value = next
    savedNotes.value = wasSaved
      ? savedNotes.value.filter((item) => item.resource_id !== note.resourceId)
      : [...savedNotes.value, { resource_id: note.resourceId, title: note.title, summary: note.desc }]
    showToast(wasSaved ? '已取消收藏。' : '已收藏，可在其他设备查看。')
  } catch (error) {
    showToast(`收藏操作失败：${error.message || '请稍后重试'}`)
  }
}

function editNote(note) {
  editingNote.value = {
    resourceId: note.resource_id,
    title: note.title || '',
    summary: note.summary || '',
    body: note.body || '',
    visibility: note.visibility || 'campus',
    license_code: note.license_code || 'all_rights_reserved',
    source_note: note.source_note || '',
    tags: Array.isArray(note.tags) ? [...note.tags] : [],
  }
}

async function saveNote() {
  if (!editingNote.value || savingNote.value) return
  savingNote.value = true
  try {
    const note = editingNote.value
    const updated = await apiFetch(`/api/resources/${encodeURIComponent(note.resourceId)}/note`, {
      method: 'PATCH',
      body: {
        title: note.title.trim(),
        summary: note.summary.trim(),
        body: note.body.trim(),
        visibility: note.visibility,
        license_code: note.license_code,
        source_note: note.source_note.trim() || null,
        tags: note.tags,
      },
    })
    const result = await runAgent(AGENT_KEYS.moderation, {
      content_type: 'platform_note',
      content_id: updated.resource_id,
      content_version: updated.version,
      snapshot: {
        title: updated.title, summary: updated.summary || '',
        body: updated.body || '', source_note: updated.source_note || '',
      },
    })
    editingNote.value = null
    await Promise.all([loadMine(), loadList()])
    showToast(result?.data?.case_id
      ? `笔记已保存为新版本并重新提交审核（案件 ${result.data.case_id}）。`
      : '笔记已保存为新版本并重新提交审核。')
  } catch (error) {
    showToast(`笔记保存或送审失败：${error.message || '请稍后重试'}。内容仍为草稿，可再次编辑提交。`)
    await loadMine()
  } finally {
    savingNote.value = false
  }
}

async function withdrawNote(note) {
  try {
    await apiFetch(`/api/resources/${encodeURIComponent(note.resource_id)}/withdraw`, { method: 'POST' })
    await Promise.all([loadMine(), loadList()])
    showToast('笔记已下架。')
  } catch (error) {
    showToast(`笔记下架失败：${error.message || '请稍后重试'}`)
  }
}

/** 空状态操作：清掉筛选与关键词 */
function resetFilter() {
  category.value = 'all'
  query.value = ''
  showToast('已清除筛选条件，显示全部学习笔记。')
}

/** 空状态操作：直接打开发布笔记表单 */
function openCreateNote(event) {
  openCreateForm('note', createSchemas, event)
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">NOTES &amp; KNOWLEDGE</div>
        <h1>学习笔记</h1>
        <p>
          分享学习总结、实验记录、技术教程和复盘经验。内容可见范围与转载、修改、商业使用或用于竞赛的许可相互独立。
        </p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-route="resources">浏览外部资源</button>
        <button class="solid-btn" data-create="note">发布学习笔记</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>发布内容时请注明引用来源，并选择明确的可见范围。原型中的笔记为演示内容；正式平台应显示作者、更新时间、引用来源和内容使用许可。</div>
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
          v-for="f in noteFilters"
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
          placeholder="搜索笔记标题或标签…"
          aria-label="搜索学习笔记"
        />
      </div>
    </div>

    <div v-if="authStore.loggedIn" class="page-section">
      <div class="page-section-head">
        <div>
          <h2>我的笔记</h2>
          <p>草稿可继续编辑；修改已发布笔记会生成新版本并重新进入审核。</p>
        </div>
        <button class="mini-btn" @click="loadMine">刷新</button>
      </div>
      <p v-if="myNotesError" class="auth-case-note">{{ myNotesError }}</p>
      <div v-else-if="!myNotes.length" class="page-empty">你还没有提交笔记。</div>
      <div v-for="note in myNotes" :key="note.resource_id" class="page-list-row">
        <div class="page-list-content">
          <strong>{{ note.title }}</strong>
          <p>{{ note.summary || '尚未填写摘要。' }}</p>
          <div class="admin-item-meta">
            <span class="admin-item-chip">{{ noteStatuses[note.status] || note.status }}</span>
            <span class="admin-item-chip">版本 v{{ note.version || 1 }}</span>
          </div>
        </div>
        <div class="page-actions">
          <button class="mini-btn" @click="editNote(note)">编辑并重新审核</button>
          <button v-if="note.status === 'published'" class="mini-btn" @click="withdrawNote(note)">下架</button>
        </div>
      </div>
    </div>

    <div v-if="authStore.loggedIn" class="page-section">
      <div class="page-section-head">
        <div>
          <h2>我的收藏</h2>
          <p>收藏保存在账号中，可在其他设备登录后继续查看。</p>
        </div>
        <button class="mini-btn" @click="loadSaved">刷新</button>
      </div>
      <div v-if="!savedNotes.length" class="page-empty">还没有收藏可见的学习笔记。</div>
      <div v-for="item in savedNotes" :key="item.resource_id" class="page-list-row">
        <div class="page-list-content">
          <strong>{{ item.title }}</strong>
          <p>{{ item.summary || '尚未填写摘要。' }}</p>
        </div>
        <button class="mini-btn" @click="onSave({ resourceId: item.resource_id, title: item.title })">取消收藏</button>
      </div>
    </div>

    <div v-if="editingNote" class="page-panel mb-18">
      <div class="page-section-head">
        <div>
          <h2>编辑笔记</h2>
          <p>保存后笔记进入审核队列；审核服务不可用时会保留为草稿。</p>
        </div>
        <button class="mini-btn" @click="editingNote = null">取消</button>
      </div>
      <div class="form-row">
        <label for="editNoteTitle">标题</label>
        <input id="editNoteTitle" v-model="editingNote.title" maxlength="255" />
      </div>
      <div class="form-row">
        <label for="editNoteSummary">摘要</label>
        <textarea id="editNoteSummary" v-model="editingNote.summary" class="textarea-md" />
      </div>
      <div class="form-row">
        <label for="editNoteBody">正文</label>
        <textarea id="editNoteBody" v-model="editingNote.body" class="textarea-md" />
      </div>
      <div class="form-grid-two">
        <div class="form-row">
          <label for="editNoteVisibility">可见范围</label>
          <select id="editNoteVisibility" v-model="editingNote.visibility">
            <option value="private">仅自己可见</option>
            <option value="campus">校内可见</option>
            <option value="public">公开可见</option>
            <option value="members">成员可见</option>
          </select>
        </div>
        <div class="form-row">
          <label for="editNoteLicense">使用许可</label>
          <select id="editNoteLicense" v-model="editingNote.license_code">
            <option value="all_rights_reserved">保留所有权利</option>
            <option value="view_only">仅供查看</option>
            <option value="allow_share_with_attribution">可署名分享</option>
            <option value="allow_derivatives">允许改编</option>
            <option value="custom">自定义</option>
          </select>
        </div>
      </div>
      <div class="form-row">
        <label for="editNoteSource">引用来源</label>
        <input id="editNoteSource" v-model="editingNote.source_note" maxlength="255" />
      </div>
      <button class="solid-btn" :disabled="savingNote" @click="saveNote">
        {{ savingNote ? '保存并提交中…' : '保存并重新提交审核' }}
      </button>
    </div>

    <div class="page-card-grid">
      <article v-for="n in visible" :key="n.id" class="page-content-card">
        <div class="page-card-meta">
          <span
            v-for="(b, i) in n.badges"
            :key="i"
            class="page-badge"
            :class="b[0] || ''"
          >{{ b[1] }}</span>
          <span class="demo-label">{{ n.demoLabel }}</span>
        </div>
        <h3>{{ n.title }}</h3>
        <p>{{ n.desc }}</p>
        <div class="tag-row">
          <span v-for="t in n.tags" :key="t" class="tag">{{ t }}</span>
        </div>
        <div class="page-card-meta">
          <span v-for="m in n.metas" :key="m">{{ m }}</span>
        </div>
        <div class="page-card-footer">
          <button v-if="n.detailItem" class="open-card" :data-item="n.detailItem">阅读详情</button>
          <button v-else class="mini-btn" :data-page-item="n.title">阅读详情</button>
          <button class="mini-btn" @click="onSave(n)">
            {{ savedResourceIds.has(n.resourceId) ? '已收藏' : '收藏' }}
          </button>
        </div>

        <!-- 相关内容（设计书 §9.3）：笔记↔笔记、笔记↔案例 等关联 -->
        <RelatedBlock :title="n.title" :limit="3" heading="相关笔记与案例" />
      </article>

      <EmptyState
        v-if="!visible.length"
        icon="i-book"
        message="没有找到匹配的学习笔记"
        hint="可尝试更短的关键词、切换到「全部」分类，或发布一篇你自己的笔记。"
        action-text="清除筛选条件"
        @action="resetFilter"
      >
        <button class="mini-btn" @click="openCreateNote">发布学习笔记</button>
      </EmptyState>
    </div>
  </section>
</template>

