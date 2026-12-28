<script setup>
import ResourceReader from './ResourceReader.vue'
import CoverPicker from './CoverPicker.vue'
import AppIcon from './AppIcon.vue'
import { useModalHostViewModel } from '../viewmodels/components/ModalHostViewModel.js'

const { modal, modalEl, backdropEl, closeBtnEl, formFields, feedbackConfig, createKind, submitting, submitError, inputValues, fieldId, onFormSubmit, closeModal, onBackdropClick, hasCoverFields, coverResourceType } = useModalHostViewModel()
</script>

<template>
  <div
    ref="backdropEl"
    class="modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="modalTitle"
    @click.self="onBackdropClick"
  >
    <div ref="modalEl" class="modal" :class="{ reader: modal.kind === 'reader' }">
      <div class="modal-head">
        <div>
          <h3 id="modalTitle">{{ modal.title }}</h3>
          <p v-if="modal.subtitle">{{ modal.subtitle }}</p>
        </div>
        <button ref="closeBtnEl" class="close-btn" aria-label="关闭" @click="closeModal">
          <AppIcon name="i-x" />
        </button>
      </div>

      <ResourceReader v-if="modal.kind === 'reader'" :id="modal.readerId" @title="modal.title = $event" />
      <div v-else class="modal-body">
        <!-- 详情 -->
        <template v-if="modal.kind === 'detail'">
          <p style="white-space: pre-wrap; overflow-wrap: anywhere">{{ modal.body }}</p>
          <a v-if="modal.url" class="text-link" :href="modal.url" target="_blank" rel="noopener noreferrer">
            打开原始资源（站外）
          </a>
          <div class="modal-info">
            <div v-for="f in modal.fields" :key="f[0]" class="info-cell">
              <span>{{ f[0] }}</span><strong>{{ f[1] }}</strong>
            </div>
          </div>
          <div v-if="modal.note" class="form-help">{{ modal.note }}</div>
          <div class="modal-actions">
            <button class="outline-btn" @click="closeModal">关闭详情</button>
          </div>
        </template>

        <!-- 规则说明 -->
        <template v-else-if="modal.kind === 'policy'">
          <p>{{ modal.body }}</p>
          <div class="form-help">{{ modal.note }}</div>
          <div class="modal-actions">
            <button class="solid-btn" @click="closeModal">知道了</button>
          </div>
        </template>

        <!-- 子页条目详情 -->
        <template v-else-if="modal.kind === 'pageItem'">
          <p>{{ modal.body }}</p>
          <div class="page-callout">
            <AppIcon name="i-info" />
            <div>此预览不连接真实账号、数据库或外部资源链接。</div>
          </div>
          <div class="modal-actions">
            <button class="solid-btn" @click="closeModal">关闭</button>
          </div>
        </template>

        <!-- 表单：反馈 / 创建 -->
        <template v-else-if="modal.kind === 'form'">
          <p v-if="!modal.isCreate">{{ feedbackConfig?.intro }}</p>
          <form :key="createKind" @submit.prevent="onFormSubmit">
            <div v-for="(field, i) in formFields" :key="fieldId(i)" class="form-row">
              <label :for="fieldId(i)">
                {{ field.label }}<template v-if="modal.isCreate && field.required">（必填）</template>
                <template v-else-if="!modal.isCreate && i === 0">（建议填写）</template>
              </label>

              <textarea
                v-if="field.type === 'textarea'"
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                :placeholder="field.placeholder"
                :required="field.required"
              ></textarea>

              <select
                v-else-if="field.type === 'select'"
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                class="page-select select-full"
              >
                <option v-for="opt in field.options" :key="opt[0]" :value="opt[0]">{{ opt[1] }}</option>
              </select>

              <input
                v-else
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                :type="field.type === 'url' ? 'url' : field.type === 'hidden' ? 'hidden' : 'text'"
                :readonly="field.readonly"
                :placeholder="field.placeholder"
                :required="field.required"
              />
            </div>

            <CoverPicker
              v-if="hasCoverFields"
              v-model:coverTitle="inputValues.coverTitle"
              v-model:coverTemplate="inputValues.coverTemplate"
              v-model:coverUrl="inputValues.coverUrl"
              :resource-type="coverResourceType"
              :category="inputValues.category"
              :fallback-title="inputValues.title"
            />

            <div class="form-help">
              {{
                modal.isCreate
                  ? '提交后将发送至平台，请勿填写密码等敏感信息。'
                  : '这是本地交互预览，不会将内容发送到服务器。'
              }}
            </div>

            <p v-if="submitError" role="alert" class="auth-error">{{ submitError }}</p>
            <div class="modal-actions">
              <button type="button" class="outline-btn" @click="closeModal">取消</button>
              <button v-if="createKind === 'note'" type="submit" value="draft" class="outline-btn" :disabled="submitting">
                仅保存草稿
              </button>
              <button type="submit" class="solid-btn" :disabled="submitting">
                {{ submitting ? '提交中…' : modal.isCreate ? modal.schema?.submit : feedbackConfig?.submit }}
                <AppIcon name="i-send" />
              </button>
            </div>
          </form>
        </template>
      </div>
    </div>
  </div>
</template>
