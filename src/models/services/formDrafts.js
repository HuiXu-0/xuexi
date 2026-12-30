/**
 * 账号隔离的本地草稿（笔记编辑用）。
 * key 带 userId，换账号看不到旧稿；退出/过期不删除（本人重新登录还能取回）。
 */
const NOTE_PREFIX = 'campus-note-draft:'

function safeParse(raw) {
  try {
    const value = JSON.parse(raw)
    return value && typeof value === 'object' ? value : null
  } catch (_) {
    return null
  }
}

function noteKey(userId, resourceId) {
  return `${NOTE_PREFIX}${userId || 'anon'}:${resourceId}`
}

export function readNoteDraft(userId, resourceId) {
  if (!userId || !resourceId || typeof localStorage === 'undefined') return null
  try {
    return safeParse(localStorage.getItem(noteKey(userId, resourceId)) || '')
  } catch (_) {
    return null
  }
}

export function writeNoteDraft(userId, draft) {
  if (!userId || !draft?.resourceId || typeof localStorage === 'undefined') return
  try {
    const payload = {
      title: draft.title || '',
      summary: draft.summary || '',
      body: draft.body || '',
      visibility: draft.visibility || 'campus',
      license_code: draft.license_code || 'all_rights_reserved',
      source_note: draft.source_note || '',
      category: draft.category || '',
      cover_title: draft.cover_title || '',
      cover_template: draft.cover_template || '',
      cover_url: draft.cover_url || '',
      savedAt: Date.now(),
    }
    localStorage.setItem(noteKey(userId, draft.resourceId), JSON.stringify(payload))
  } catch (_) {}
}

export function clearNoteDraft(userId, resourceId) {
  if (!userId || !resourceId || typeof localStorage === 'undefined') return
  try {
    localStorage.removeItem(noteKey(userId, resourceId))
  } catch (_) {}
}

/* ── 长文编辑页草稿（批次 5）：按账号 + 资源隔离，换账号看不到旧稿 ── */
const EDITOR_PREFIX = 'campus-note-editor-draft:'

function editorKey(userId, resourceKey) {
  return `${EDITOR_PREFIX}${userId || 'anon'}:${resourceKey || 'new'}`
}

export function readEditorDraft(userId, resourceKey) {
  if (!userId || typeof localStorage === 'undefined') return null
  try {
    return safeParse(localStorage.getItem(editorKey(userId, resourceKey)) || '')
  } catch (_) {
    return null
  }
}

export function writeEditorDraft(userId, resourceKey, draft) {
  if (!userId || typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(editorKey(userId, resourceKey), JSON.stringify({ ...draft, savedAt: Date.now() }))
  } catch (_) {}
}

export function clearEditorDraft(userId, resourceKey) {
  if (!userId || typeof localStorage === 'undefined') return
  try {
    localStorage.removeItem(editorKey(userId, resourceKey))
  } catch (_) {}
}
