/**
 * NoteEditor 的 ViewModel —— View: src/views/NoteEditorView.vue
 *
 * 长文创作独立成页（批次 5）：
 * - `/notes/new` 新建、`/notes/:id/edit` 编辑；复用工作稿保存协议；
 * - 本地自动保存（按账号 + 资源隔离）+ 手动保存到服务器 + 送审；
 * - 离开提醒、版本冲突保留输入、不覆盖最新稿；
 * - Markdown 预览与公开阅读共用同一个安全渲染函数。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue"
import { useRoute, useRouter, onBeforeRouteLeave } from "vue-router"
import { apiFetch } from "../../models/services/api.js"
import { featureStore } from "../../models/stores/features.js"
import { authStore } from "../../models/stores/auth.js"
import { showToast } from "../../composables/useToast.js"
import { categoryOptions } from "../../models/data/categories.js"
import { usageLicenses, visibilityScopes, visibilityOrder } from "../../models/data/dict.js"
import { renderMarkdown } from "../../models/services/markdown.js"
import {
  readEditorDraft,
  writeEditorDraft,
  clearEditorDraft,
} from "../../models/services/formDrafts.js"

const BODY_LIMIT = 15000

export function useNoteEditorViewModel() {
  const route = useRoute()
  const router = useRouter()

  const featureEnabled = computed(() => featureStore.long_form_editor)
  const resourceId = ref(route.params.id ? String(route.params.id) : "")
  const isNew = computed(() => !resourceId.value)
  const loading = ref(false)
  const saving = ref(false)
  const submitting = ref(false)
  const error = ref("")
  const conflict = ref(false)
  const savedAt = ref(0)
  const autosavedAt = ref(0)
  const dirty = ref(false)
  const baseVersion = ref(1)
  const publishedVersion = ref(null)
  const mode = ref("edit")
  const hydrating = ref(false)

  const form = reactive({
    title: "",
    summary: "",
    body: "",
    visibility: "campus",
    license_code: "all_rights_reserved",
    source_note: "",
    category: "programming",
    tagsText: "",
    cover_title: "",
    cover_template: "",
    cover_url: "",
    content_format: "markdown",
  })

  const categories = categoryOptions("note").map(([value, label]) => ({ value, label }))
  const visibilities = visibilityOrder
    .filter((code) => visibilityScopes[code])
    .map((code) => ({ value: code, label: visibilityScopes[code].label }))
  const licenses = usageLicenses
  const bodyLength = computed(() => form.body.length)
  const previewHtml = computed(() => renderMarkdown(form.body))
  const parsedTags = computed(() =>
    form.tagsText
      .split(/[,，、\n]/)
      .map((t) => t.trim())
      .filter(Boolean)
      .slice(0, 12)
  )

  function snapshot() {
    return JSON.stringify({ ...form })
  }

  function applyCard(card, { keepCover = false } = {}) {
    form.title = card.title || ""
    form.summary = card.summary || ""
    form.body = card.body || ""
    form.visibility = card.visibility || "campus"
    form.license_code = card.license_code || "all_rights_reserved"
    form.source_note = card.source_note || ""
    form.category = card.category_id || card.category || "other"
    form.tagsText = (card.tags || []).join("、")
    if (!keepCover) {
      form.cover_title = card.cover_title || ""
      form.cover_template = card.cover_template || ""
      form.cover_url = card.cover_url || ""
    }
    form.content_format = card.content_format || "markdown"
  }

  function restoreLocalDraft() {
    const draft = readEditorDraft(authStore.userId, resourceId.value || "new")
    if (!draft) return
    const keys = ["title", "summary", "body", "visibility", "license_code", "source_note", "category", "tagsText", "cover_title", "cover_template", "cover_url"]
    const differs = keys.some((k) => typeof draft[k] === "string" && draft[k] !== (form[k] || ""))
    if (!differs) return
    hydrating.value = true
    for (const k of keys) if (typeof draft[k] === "string") form[k] = draft[k]
    hydrating.value = false
    dirty.value = true
    autosavedAt.value = draft.savedAt || Date.now()
    showToast("已恢复上次未保存的本地草稿。")
  }

  async function load() {
    if (!featureEnabled.value) {
      loading.value = false
      return
    }
    error.value = ""
    conflict.value = false
    if (isNew.value) {
      dirty.value = false
      restoreLocalDraft()
      return
    }
    loading.value = true
    try {
      const card = await apiFetch(`/api/resources/${encodeURIComponent(resourceId.value)}/draft`)
      hydrating.value = true
      applyCard(card)
      hydrating.value = false
      baseVersion.value = card.working_version || card.version || 1
      publishedVersion.value = card.published_version || null
      dirty.value = false
      restoreLocalDraft()
    } catch (err) {
      error.value = err?.message || "笔记读取失败"
    } finally {
      loading.value = false
    }
  }

  // 功能开关在应用启动后异步读取：等它变为开启再加载，避免先判 false 后不再加载
  watch(
    featureEnabled,
    (enabled) => {
      if (enabled) load()
    },
    { immediate: true },
  )

  onMounted(() => {
    window.addEventListener("beforeunload", onBeforeUnload)
  })
  onBeforeUnmount(() => {
    window.removeEventListener("beforeunload", onBeforeUnload)
    if (autosaveTimer) clearTimeout(autosaveTimer)
  })

  watch(
    () => route.params.id,
    (next) => {
      const id = next ? String(next) : ""
      if (id === resourceId.value) return
      resourceId.value = id
      load()
    },
  )

  // 本地自动保存：输入停止约 0.8 秒后写入本账号草稿（不逐字写服务器，不产生服务端版本）
  let autosaveTimer = null
  watch(
    form,
    () => {
      if (hydrating.value) return
      dirty.value = true
      if (autosaveTimer) clearTimeout(autosaveTimer)
      autosaveTimer = setTimeout(() => {
        autosaveTimer = null
        if (!authStore.userId) return
        writeEditorDraft(authStore.userId, resourceId.value || "new", { ...form })
        autosavedAt.value = Date.now()
      }, 800)
    },
    { deep: true },
  )

  function validate() {
    if (!form.title.trim()) return "请填写笔记标题。"
    if (!form.body.trim()) return "请填写笔记正文。"
    if (form.body.length > BODY_LIMIT) return `正文不能超过 ${BODY_LIMIT} 字（当前 ${form.body.length} 字）。`
    return ""
  }

  async function saveDraft({ silent = false } = {}) {
    if (saving.value || submitting.value) return false
    if (!featureEnabled.value) {
      showToast("长文编辑功能当前未开启。")
      return false
    }
    const invalid = validate()
    if (invalid) {
      error.value = invalid
      if (!silent) showToast(invalid)
      return false
    }
    saving.value = true
    error.value = ""
    try {
      const payload = {
        title: form.title.trim(),
        summary: form.summary.trim(),
        body: form.body,
        visibility: form.visibility,
        license_code: form.license_code,
        source_note: form.source_note.trim() || null,
        cover_title: (form.cover_title || "").trim(),
        cover_template: form.cover_template || "",
        cover_url: form.cover_url || "",
        tags: parsedTags.value,
        content_format: "markdown",
      }
      let card
      const wasNew = isNew.value
      if (wasNew) {
        card = await apiFetch("/api/resources", {
          method: "POST",
          body: {
            ...payload,
            resource_type: "platform_note",
            category_id: form.category || null,
          },
        })
        resourceId.value = card.resource_id
        baseVersion.value = card.version || 1
        publishedVersion.value = card.published_version || null
        // 先清脏标记再跳转：否则离开守卫会把刚保存的稿当成未保存修改拦下来
        dirty.value = false
        conflict.value = false
        if (authStore.userId) {
          clearEditorDraft(authStore.userId, "new")
          clearEditorDraft(authStore.userId, card.resource_id)
        }
        await router.replace({ name: "noteEdit", params: { id: card.resource_id } })
        if (!silent) showToast("草稿已保存，可继续编辑。")
      } else {
        card = await apiFetch(`/api/resources/${encodeURIComponent(resourceId.value)}/note`, {
          method: "PATCH",
          body: { ...payload, base_version: baseVersion.value },
        })
        baseVersion.value = card.working_version || card.version || baseVersion.value + 1
        publishedVersion.value = card.published_version || null
        if (!silent) {
          showToast(
            card.has_unpublished_changes && card.published_version
              ? `已发布第 ${card.published_version} 版，修订稿已保存，尚未送审。`
              : "草稿已保存，尚未送审。"
          )
        }
      }
      dirty.value = false
      conflict.value = false
      savedAt.value = Date.now()
      if (authStore.userId) {
        if (wasNew) clearEditorDraft(authStore.userId, "new")
        clearEditorDraft(authStore.userId, resourceId.value || "new")
      }
      return true
    } catch (err) {
      if (err?.status === 409) {
        conflict.value = true
        error.value = "笔记已在其他页面更新，本次未覆盖。你的输入仍保留，可先复制内容再「重新加载最新稿」。"
      } else {
        error.value = `保存失败：${err?.message || "请稍后重试"}。输入已保留。`
      }
      if (!silent) showToast(error.value)
      return false
    } finally {
      saving.value = false
    }
  }

  async function reloadLatest() {
    if (dirty.value && authStore.userId) {
      writeEditorDraft(authStore.userId, resourceId.value || "new", { ...form })
    }
    conflict.value = false
    error.value = ""
    const card = await apiFetch(`/api/resources/${encodeURIComponent(resourceId.value)}/draft`)
    hydrating.value = true
    applyCard(card)
    hydrating.value = false
    baseVersion.value = card.working_version || card.version || 1
    publishedVersion.value = card.published_version || null
    dirty.value = false
    showToast("已加载服务器最新稿。")
  }

  async function submitReview() {
    if (submitting.value || saving.value) return
    const ok = dirty.value || isNew.value ? await saveDraft({ silent: true }) : true
    if (!ok) {
      showToast(error.value || "请先保存草稿。")
      return
    }
    submitting.value = true
    try {
      const response = await apiFetch("/api/moderation/check", {
        method: "POST",
        body: {
          content_type: "platform_note",
          content_id: resourceId.value,
          content_version: baseVersion.value,
        },
      })
      const status = {
        approved: "审核通过，已发布",
        rejected: "审核未通过，请查看审核说明",
        returned_to_author: "已退回修改",
        pending_human_review: "已进入人工复核",
        analyzing: "审核中",
      }[response?.data?.case_status] || "已收到送审请求"
      showToast(`已送审：${status}（案件 ${response?.data?.case_id || "待生成"}）。`)
    } catch (err) {
      showToast(`草稿已保存，送审未能确认：${err?.message || "请稍后重试"}。`)
    } finally {
      submitting.value = false
    }
  }

  function onBeforeUnload(event) {
    if (!dirty.value) return
    event.preventDefault()
    event.returnValue = ""
  }

  onBeforeRouteLeave(() => {
    if (!dirty.value) return true
    return window.confirm("笔记有尚未保存到服务器的修改。离开后本账号下次打开可恢复本地草稿，确定离开吗？")
  })

  async function withdrawNote() {
    if (!resourceId.value) return
    if (typeof window !== "undefined" && !window.confirm("下架后读者将立即无法从原链接、搜索或收藏读到这篇笔记，确定下架吗？")) return
    try {
      error.value = ""
      await apiFetch(`/api/resources/${encodeURIComponent(resourceId.value)}/withdraw`, { method: "POST" })
      dirty.value = false
      if (authStore.userId) clearEditorDraft(authStore.userId, resourceId.value)
      publishVersionAfterWithdraw()
      showToast("笔记已下架，读者不再能访问。")
    } catch (err) {
      error.value = err?.message || "下架失败，请稍后重试。"
      showToast(error.value)
    }
  }

  function publishVersionAfterWithdraw() {
    publishedVersion.value = null
  }

  function backToNotes() {
    router.push({ name: "notes", hash: "#library" })
  }

  return {
    featureEnabled,
    route,
    isNew,
    resourceId,
    loading,
    saving,
    submitting,
    error,
    conflict,
    savedAt,
    autosavedAt,
    dirty,
    baseVersion,
    publishedVersion,
    mode,
    form,
    categories,
    visibilities,
    licenses,
    bodyLength,
    bodyLimit: BODY_LIMIT,
    previewHtml,
    parsedTags,
    saveDraft,
    submitReview,
    reloadLatest,
    withdrawNote,
    backToNotes,
  }
}
