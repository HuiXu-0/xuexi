<script setup>
import { onMounted, ref, computed, watch } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { noteFilters } from '../data/pages.js'
import { showToast } from '../composables/useToast.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { mapResourceCard } from '../services/resourceCard.js'
import { apiFetch } from '../services/api.js'
import { authStore } from '../stores/auth.js'
import { readResource, resourceRevision, submitRevision } from '../services/resourceActions.js'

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

const savedError = ref('')
const savedBusy = ref(false)
const {
  items: backendItems,
  error: listError,
  loading: listLoading,
  load: loadList,
} = useApiList('/api/resources?resource_type=platform_note&scope=published')

async function loadSaved() {
  if (!authStore.loggedIn) return
  savedBusy.value = true
  try {
    const result = await apiFetch('/api/resources/saved')
    savedNotes.value = result.items || []
    savedResourceIds.value = new Set(savedNotes.value.map((item) => item.resource_id))
    savedError.value = ''
  } catch (error) {
    savedError.value = error.message
  } finally {
    savedBusy.value = false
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

function refreshNotes() {
  return Promise.all([loadMine(), loadList(), loadSaved()])
}
onMounted(refreshNotes)
watch(resourceRevision, refreshNotes)
const allNotes = computed(() => backendItems.value.map(card => mapResourceCard(card, 'note')))

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allNotes.value.filter((n) => {
    const matchCat = category.value === 'all' || n.category === category.value
    const matchQuery = !q || `${n.title} ${n.desc} ${n.tags.join(' ')} ${n.keywords}`.toLowerCase().includes(q)
    return matchCat && matchQuery
  })
})

async function onSave(note) {
  if (savedBusy.value || savedError.value) return
  savedBusy.value = true
  const wasSaved = savedResourceIds.value.has(note.resourceId)
  try {
    await apiFetch(`/api/resources/saved/${encodeURIComponent(note.resourceId)}`, {
      method: wasSaved ? 'DELETE' : 'PUT',
    })
    await loadSaved()
    showToast(wasSaved ? '已取消收藏。' : '已收藏，可在其他设备查看。')
  } catch (error) {
    showToast(`收藏操作失败：${error.message || '请稍后重试'}`)
  } finally {
    savedBusy.value = false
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
    version: note.version,
  }
}

async function saveNote(draftOnly = false) {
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
        base_version: note.version,
      },
    })
    const message = draftOnly ? '草稿已保存，尚未送审。' : await submitRevision(updated)
    editingNote.value = null
    await refreshNotes()
    showToast(message)
  } catch (error) {
    showToast(`保存失败：${error.message}。输入已保留。`)
  } finally {
    savingNote.value = false
  }
}

async function retrySubmit(note) {
  if (savingNote.value) return
  savingNote.value = true
  try {
    const message = await submitRevision(note)
    await refreshNotes()
    showToast(message)
  } finally {
    savingNote.value = false
  }
}

async function withdrawNote(note) {
  try {
    await apiFetch(`/api/resources/${encodeURIComponent(note.resource_id)}/withdraw`, { method: 'POST' })
    await refreshNotes()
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
      <div>发布内容时请注明引用来源，并选择明确的可见范围。草稿仅供本人继续编辑，送审通过后按所选范围展示。</div>
    </div>
    <div v-if="listError" class="page-callout" role="alert">
      笔记加载失败：{{ listError }} <button class="mini-btn" @click="loadList">重试</button>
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
          <button v-if="note.status === 'draft'" class="mini-btn" :disabled="savingNote" @click="retrySubmit(note)">提交当前草稿</button>
          <button v-if="['draft','returned','published','hidden','review','pending'].includes(note.status)" class="mini-btn" :disabled="savingNote" @click="editNote(note)">编辑并重新审核</button>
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
      <p v-if="savedError" role="alert">收藏读取失败：{{ savedError }}，请刷新。</p>
      <div v-else-if="!savedBusy && !savedNotes.length" class="page-empty">还没有收藏可见的学习笔记。</div>
      <div v-for="item in savedNotes" :key="item.resource_id" class="page-list-row">
        <div class="page-list-content">
          <button class="text-link" @click="readResource(item.resource_id, $event)">{{ item.title }}</button>
          <p>{{ item.summary || '尚未填写摘要。' }}</p>
        </div>
        <button class="mini-btn" :disabled="savedBusy || !!savedError" @click="onSave({ resourceId: item.resource_id, title: item.title })">取消收藏</button>
      </div>
    </div>

    <div v-if="editingNote" class="page-panel mb-18">
      <div class="page-section-head">
        <div>
          <h2>编辑笔记</h2>
          <p>仅保存草稿不会送审。保存已发布笔记的修改后，原内容将停止展示。</p>
        </div>
        <button class="mini-btn" :disabled="savingNote" @click="editingNote = null">取消</button>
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
      <button class="outline-btn" :disabled="savingNote" @click="saveNote(true)">仅保存草稿</button>
      <button class="solid-btn" :disabled="savingNote" @click="saveNote(false)">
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
          <button class="open-card" @click="readResource(n.resourceId, $event)">阅读详情</button>
          <button v-if="authStore.loggedIn" class="mini-btn" :disabled="savedBusy || !!savedError" @click="onSave(n)">
            {{ savedResourceIds.has(n.resourceId) ? '已收藏' : '收藏' }}
          </button>
        </div>

      </article>

      <EmptyState
        v-if="!listError && !listLoading && !visible.length"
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

