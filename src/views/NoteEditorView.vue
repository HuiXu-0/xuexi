<script setup>
import AppIcon from '../components/AppIcon.vue'
import CoverPicker from '../components/CoverPicker.vue'
import { useNoteEditorViewModel } from '../viewmodels/views/NoteEditorViewModel.js'

const { featureEnabled, isNew, loading, saving, submitting, error, conflict, savedAt, autosavedAt, dirty, baseVersion, publishedVersion, mode, form, categories, visibilities, licenses, bodyLength, bodyLimit, previewHtml, saveDraft, submitReview, reloadLatest, withdrawNote, backToNotes } = useNoteEditorViewModel()
</script>

<template>
  <section class="subpage note-editor-page">
    <div class="page-heading">
      <div>
        <div class="page-kicker">LONG-FORM NOTE EDITOR</div>
        <h1>{{ isNew ? '写一篇学习笔记' : '编辑学习笔记' }}</h1>
        <p>支持 Markdown 排版、代码块与预览；自动保留本地草稿，手动保存到服务器后才生成修订版本。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" type="button" @click="backToNotes">返回笔记库</button>
      </div>
    </div>

    <div v-if="!featureEnabled" class="page-callout" role="status">
      <AppIcon name="i-info" />
      <div>长文编辑功能当前未开启（由平台开关控制）。你仍可在笔记页使用简版编辑。</div>
    </div>

    <template v-else>
      <div v-if="loading" role="status">正在读取笔记工作稿…</div>
      <template v-else>
        <div class="page-callout" role="status">
          <AppIcon name="i-info" />
          <div>
            <span v-if="isNew">新建笔记先保存为草稿，草稿仅自己可见。</span>
            <span v-else>当前工作版本 v{{ baseVersion }}<template v-if="publishedVersion"> · 读者仍看到已发布第 {{ publishedVersion }} 版</template>。</span>
            <span v-if="autosavedAt" class="note-editor-time">本地草稿已自动保存 {{ new Date(autosavedAt).toLocaleTimeString() }}</span>
            <span v-if="savedAt" class="note-editor-time">服务器已保存 {{ new Date(savedAt).toLocaleTimeString() }}</span>
            <span v-if="dirty" class="note-editor-dirty">有未保存到服务器的修改</span>
          </div>
        </div>

        <div class="form-row">
          <label for="noteEditorTitle">标题</label>
          <input id="noteEditorTitle" v-model="form.title" maxlength="255" placeholder="用一句话说明这篇笔记的内容" />
        </div>
        <div class="form-row">
          <label for="noteEditorSummary">摘要</label>
          <textarea id="noteEditorSummary" v-model="form.summary" maxlength="8000" rows="2" placeholder="一两句话概括重点，会显示在卡片和搜索结果里" />
        </div>

        <div class="note-editor-tabs" role="tablist" aria-label="编辑与预览">
          <button type="button" class="filter-btn" :class="{ active: mode === 'edit' }" role="tab" :aria-selected="mode === 'edit'" @click="mode = 'edit'">编辑</button>
          <button type="button" class="filter-btn" :class="{ active: mode === 'preview' }" role="tab" :aria-selected="mode === 'preview'" @click="mode = 'preview'">预览</button>
          <span class="note-editor-count" :class="{ over: bodyLength > bodyLimit }">{{ bodyLength }} / {{ bodyLimit }} 字</span>
        </div>

        <div class="note-editor-workspace">
          <div v-show="mode === 'edit'" class="form-row">
            <label for="noteEditorBody">正文（Markdown：标题、列表、引用、`行内代码`、代码块、粗体、链接）</label>
            <textarea
              id="noteEditorBody"
              v-model="form.body"
              class="textarea-md note-editor-body"
              :maxlength="bodyLimit"
              placeholder="## 实验目标&#10;&#10;写下步骤、数据与结论…&#10;&#10;```python&#10;print('hello')&#10;```"
            />
          </div>
          <div v-show="mode === 'preview'" class="note-editor-preview">
            <div v-if="form.body.trim()" class="reading-markdown" v-html="previewHtml"></div>
            <p v-else class="page-empty">还没有正文可预览。</p>
          </div>
        </div>

        <div class="page-section">
          <h2>基础信息</h2>
          <div class="form-grid-two">
            <div class="form-row">
              <label for="noteEditorCategory">分类</label>
              <select id="noteEditorCategory" v-model="form.category">
                <option v-for="c in categories" :key="c.value" :value="c.value">{{ c.label }}</option>
              </select>
            </div>
            <div class="form-row">
              <label for="noteEditorTags">标签（用顿号或逗号分隔）</label>
              <input id="noteEditorTags" v-model="form.tagsText" maxlength="200" placeholder="例如：Python、实验记录" />
            </div>
          </div>
          <div class="form-grid-two">
            <div class="form-row">
              <label for="noteEditorVisibility">可见范围</label>
              <select id="noteEditorVisibility" v-model="form.visibility">
                <option v-for="v in visibilities" :key="v.value" :value="v.value">{{ v.label }}</option>
              </select>
            </div>
            <div class="form-row">
              <label for="noteEditorLicense">使用许可</label>
              <select id="noteEditorLicense" v-model="form.license_code">
                <option v-for="l in licenses" :key="l.code" :value="l.code">{{ l.label }}</option>
              </select>
            </div>
          </div>
          <div class="form-row">
            <label for="noteEditorSource">引用来源</label>
            <input id="noteEditorSource" v-model="form.source_note" maxlength="255" placeholder="原始链接、作者或来源说明（选填）" />
          </div>
          <CoverPicker
            v-model:coverTitle="form.cover_title"
            v-model:coverTemplate="form.cover_template"
            v-model:coverUrl="form.cover_url"
            resource-type="platform_note"
            :category="form.category"
            :fallback-title="form.title"
          />
        </div>

        <p v-if="error" class="note-editor-error" role="alert">{{ error }}</p>
        <div class="page-actions">
          <button v-if="conflict" class="outline-btn" type="button" @click="reloadLatest">重新加载最新稿</button>
          <button class="outline-btn" type="button" :disabled="saving || submitting" @click="saveDraft()">
            {{ saving ? '保存中…' : '保存草稿' }}
          </button>
          <button class="solid-btn" type="button" :disabled="saving || submitting" @click="submitReview">
            {{ submitting ? '送审中…' : '保存并提交审核' }}
          </button>
          <button v-if="!isNew && publishedVersion" class="outline-btn danger-outline" type="button" :disabled="saving || submitting" @click="withdrawNote">下架已发布笔记</button>
        </div>
      </template>
    </template>
  </section>
</template>
