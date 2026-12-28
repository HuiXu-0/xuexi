<script setup>
import AppIcon from './AppIcon.vue'
import { useCoverPickerViewModel } from '../viewmodels/components/CoverPickerViewModel.js'

const props = defineProps({
  coverTitle: { type: String, default: '' },
  coverTemplate: { type: String, default: '' },
  coverUrl: { type: String, default: '' },
  resourceType: { type: String, default: '' },
  category: { type: String, default: '' },
  fallbackTitle: { type: String, default: '' },
})
const emit = defineEmits(['update:coverTitle', 'update:coverTemplate', 'update:coverUrl'])
const { templates, usingUpload, effectiveTemplate, previewTitle, previewImage, uploading, uploadError, titleValue, chooseTemplate, onFileChange, clearUpload, onPreviewError } = useCoverPickerViewModel(props, emit)
</script>

<template>
  <div class="cover-picker">
    <div class="cover-picker-head">
      <div>
        <strong>封面设置（可选）</strong>
        <p>封面标题由你填写，显示在封面左侧；未上传图片时使用下面的内置封面。</p>
      </div>
      <span class="cover-picker-hint">建议 16:9 · JPG/PNG/WebP · ≤3MB</span>
    </div>

    <div class="cover-picker-layout">
      <div class="cover cover-picker-preview" :class="usingUpload ? 'cover-uploaded' : 'cover-template-' + effectiveTemplate">
        <img class="cover-photo" :src="previewImage" alt="" @error="onPreviewError" />
        <div class="cover-veil" aria-hidden="true"></div>
        <div class="cover-top">
          <span class="cover-label">{{ usingUpload ? '已上传封面' : '封面预览' }}</span>
        </div>
        <div class="cover-title-wrap">
          <span class="cover-bar" aria-hidden="true"></span>
          <div class="cover-title">{{ previewTitle }}</div>
        </div>
      </div>

      <div class="cover-picker-controls">
        <label class="cover-picker-label" for="coverTitleInput">封面标题</label>
        <input
          id="coverTitleInput"
          v-model="titleValue"
          class="cover-title-input"
          maxlength="40"
          placeholder="例如：电路调试笔记（不填则使用资源标题）"
        />

        <div class="cover-template-grid" role="radiogroup" aria-label="选择内置封面">
          <button
            v-for="t in templates"
            :key="t.key"
            type="button"
            role="radio"
            class="cover-template-option"
            :class="{ active: !usingUpload && effectiveTemplate === t.key }"
            :aria-checked="String(!usingUpload && effectiveTemplate === t.key)"
            :title="t.desc"
            @click="chooseTemplate(t.key)"
          >
            <img :src="t.image" alt="" />
            <span>{{ t.label }}</span>
          </button>
        </div>

        <div class="cover-upload-row">
          <label class="outline-btn cover-upload-btn" :class="{ busy: uploading }">
            <input
              class="cover-file-input"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              :disabled="uploading"
              @change="onFileChange"
            />
            <AppIcon name="i-spark" />
            {{ uploading ? '上传中…' : '上传自己的封面图' }}
          </label>
          <button v-if="usingUpload" type="button" class="mini-btn" @click="clearUpload">移除上传图</button>
          <span v-if="usingUpload" class="cover-upload-ok">已上传，优先展示</span>
        </div>
        <p v-if="uploadError" class="auth-error" role="alert">{{ uploadError }}</p>
      </div>
    </div>
  </div>
</template>
