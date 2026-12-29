<script setup>
import AppIcon from '../components/AppIcon.vue'
import { useLoginViewModel } from '../viewmodels/views/LoginViewModel.js'

const { router, localMode, registrationEnabled, turnstileSiteKey, emailCode, emailCodeRef, codeSending, codeSent, codeCountdown, sendEmailCode, mode, isRegister, selectedRole, roleOptions, pickDemoAccount, identifier, displayName, password, confirmPassword, remember, agreement, showPassword, submitting, showConfirm, identifierRef, displayNameRef, passwordRef, confirmRef, demoEnterRef, errors, notice, intro, title, subtitle, submitLabel, demoEnterLabel, strength, hasMinLength, hasMixed, setMode, onSubmit, resetOpen, resetCode, resetNewPassword, resetBusy, resetError, resetMessage, openReset, requestReset, confirmReset, enterPlatform, API_BASE } = useLoginViewModel()
</script>

<template>
  <section class="login-screen" id="loginPage">
    <!--
      左侧介绍区：登录/注册文案不同，切换时用淡入淡出过渡。
      容器固定高度且内容叠放（position:absolute），避免切换时把整页撑高、顶边位移。
    -->
    <div class="login-intro">
      <Transition name="swap">
        <div :key="mode" class="login-intro-swap">
          <div class="welcome-kicker"><span class="demo-dot"></span> {{ intro.kicker }}</div>
          <h1>
            {{ intro.lead }}<br /><span class="highlight">{{ intro.accent }}</span>
          </h1>
          <p>{{ intro.desc }}</p>

          <div class="login-benefits">
            <div v-for="b in intro.benefits" :key="b.title" class="login-benefit">
              <span class="icon-wrap"><AppIcon :name="b.icon" /></span>
              <div>
                <strong>{{ b.title }}</strong>{{ b.desc }}
              </div>
            </div>
          </div>
        </div>
      </Transition>
    </div>

    <div class="auth-card">
      <div class="auth-card-head">
        <h2>{{ title }}</h2>
        <p>{{ subtitle }}</p>
      </div>

      <div v-if="registrationEnabled" class="auth-tabs" role="tablist" aria-label="登录或注册">
        <!-- 滑动指示器：切换时用位移过渡，比直接变色更有方向感 -->
        <span class="auth-tabs-indicator" :class="{ 'on-register': isRegister }" aria-hidden="true"></span>
        <button
          :class="{ active: !isRegister }"
          type="button"
          role="tab"
          :aria-selected="String(!isRegister)"
          @click="setMode('login')"
        >
          登录
        </button>
        <button
          type="button"
          role="tab"
          :class="{ active: isRegister }"
          :aria-selected="String(isRegister)"
          @click="setMode('register')"
        >
          注册账号
        </button>
      </div>

      <!-- 提示条放在表单上方：底部提示在长表单下会被滚出视口 -->
      <div
        v-if="notice.visible"
        class="auth-notice visible"
        :class="{ error: notice.isError }"
        role="status"
        aria-live="polite"
      >
        <strong>{{ notice.title }}</strong><span>{{ notice.message }}</span>
      </div>

      <!--
        表单区：登录与注册字段不同，切换时整块淡入淡出。

        容器用 grid 叠放（两份表单占同一格），**不要用 position:absolute 叠放**：
        absolute 的包含块是最近的有定位的祖先，而 .auth-card 原本没有
        position:relative，包含块会一路向上找到 .welcome-gate，
        结果切换瞬间整份表单被拉到视口左上角 (0,0) 并撑成 100vw，
        压住左侧介绍区 —— 表现为「切一下就整页闪白 / 按钮横跨全屏」。

        min-height 固定为两模式中较高者，切换时容器高度恒定。
      -->
      <div v-if="!API_BASE" class="page-callout" role="status">当前为静态预览，未连接平台服务。请勿在预览站提交账号信息。</div>
      <div v-else class="auth-form-stack">
      <Transition name="swap">
        <form v-if="!resetOpen" :key="mode" novalidate class="auth-form" @submit.prevent="onSubmit">
        <!--
          演示账号快捷填充。

          **这里不再是「选择身份」** —— 早前它选出的角色会直接决定登录后的权限，
          于是点一下「平台管理员」就真的成了管理员。
          现在角色一律由后端解析（设计书 §9.1）；这三张卡片只负责把演示账号填进表单。
        -->
        <div v-if="localMode && !isRegister" class="auth-role">
          <div class="auth-role-head">
            <label>演示账号</label>
            <span>点击自动填入账号与密码，用于本地体验</span>
          </div>
          <div class="auth-role-list" role="radiogroup" aria-label="选择演示账号">
            <button
              v-for="r in roleOptions"
              :key="r.key"
              class="auth-role-item"
              :class="{ active: selectedRole === r.key }"
              type="button"
              role="radio"
              :aria-checked="String(selectedRole === r.key)"
              @click="pickDemoAccount(r)"
            >
              <span class="auth-role-icon"><AppIcon :name="r.icon" /></span>
              <span class="auth-role-text">
                <strong>{{ r.label }}</strong>
                <small>{{ r.desc }}</small>
              </span>
            </button>
          </div>
        </div>

        <!--
          浮动标签（floating label）。
          label 初始落在输入框内当占位符用，聚焦或已有内容时上浮成小标签，
          这样输入框聚焦时不会把提示文字清空 —— 用 placeholder 做不到这一点。
          placeholder 保留一个空格，是为了让 :not(:placeholder-shown) 能判断「有没有值」。
        -->
        <div class="auth-field" :class="{ filled: !!identifier }">
          <label for="authIdentifier">{{ isRegister ? '邮箱' : '邮箱或用户名' }}</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.identifier }">
            <AppIcon name="i-users" />
            <input
              id="authIdentifier"
              ref="identifierRef"
              v-model="identifier"
              autocomplete="username"
              placeholder=" "
              :aria-invalid="!!errors.identifier"
              :aria-describedby="errors.identifier ? 'errIdentifier' : undefined"
              required
            />
          </div>
          <p v-if="errors.identifier" id="errIdentifier" role="alert" class="auth-error">{{ errors.identifier }}</p>
        </div>

        <!-- 注册必须验证邮箱：先发送 6 位验证码，再凭码创建账号 -->
        <div v-if="isRegister" class="auth-field auth-code-field" :class="{ filled: !!emailCode }">
          <label for="authEmailCode">邮箱验证码</label>
          <div class="auth-code-row">
            <div class="auth-input-wrap" :class="{ 'is-error': errors.emailCode }">
              <AppIcon name="i-shield" />
              <input
                id="authEmailCode"
                ref="emailCodeRef"
                v-model="emailCode"
                inputmode="numeric"
                maxlength="6"
                autocomplete="one-time-code"
                placeholder=" "
                :aria-invalid="!!errors.emailCode"
                :aria-describedby="errors.emailCode ? 'errEmailCode' : undefined"
                required
              />
            </div>
            <button
              id="authSendCode"
              class="outline-btn auth-send-code"
              type="button"
              :disabled="codeSending || codeCountdown > 0 || submitting"
              @click="sendEmailCode"
            >
              {{ codeSending ? '发送中…' : codeCountdown > 0 ? `${codeCountdown}s 后重发` : codeSent ? '重新发送' : '发送验证码' }}
            </button>
          </div>
          <p v-if="errors.emailCode" id="errEmailCode" role="alert" class="auth-error">{{ errors.emailCode }}</p>
          <p v-else class="auth-code-hint">验证码 10 分钟内有效，仅可使用一次；未收到请检查垃圾箱。</p>
        </div>

        <!--
          注册时的显示名称字段。
          原来这里是一个两列 grid（显示名称 + 学校/院系），D3 决定「学校/院系」
          暂不入库 —— 改字段要动表结构，先不做。现在只剩一个字段，
          外层 grid 也一并去掉，否则单列会占掉半幅宽度。
        -->
        <div v-if="isRegister" class="auth-field" :class="{ filled: !!displayName }">
          <label for="authDisplayName">平台显示名称</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.displayName }">
            <AppIcon name="i-grid" />
            <input
              id="authDisplayName"
              ref="displayNameRef"
              v-model="displayName"
              autocomplete="nickname"
              placeholder=" "
              :aria-invalid="!!errors.displayName"
              :aria-describedby="errors.displayName ? 'err-displayName' : undefined"
              required
            />
          </div>
          <p v-if="errors.displayName" id="err-displayName" role="alert" class="auth-error">{{ errors.displayName }}</p>
        </div>

        <div class="auth-field" :class="{ filled: !!password }">
          <label for="authPassword">密码</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.password }">
            <AppIcon name="i-shield" />
            <input
              id="authPassword"
              ref="passwordRef"
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              :autocomplete="isRegister ? 'new-password' : 'current-password'"
              :minlength="isRegister ? 8 : undefined" maxlength="128"
              placeholder=" "
              :aria-invalid="!!errors.password"
              :aria-describedby="errors.password ? 'err-password' : undefined"
              required
            />
            <button
              class="auth-show-password"
              type="button"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? '隐藏' : '显示' }}
            </button>
          </div>
          <p v-if="errors.password" id="err-password" role="alert" class="auth-error">{{ errors.password }}</p>
        </div>

        <!-- 注册时给出密码规则与强度，避免用户填完才被拒 -->
        <div v-if="isRegister" class="auth-strength">
          <div class="auth-strength-bar" :class="strength.tone">
            <span :style="{ width: strength.percent + '%' }"></span>
          </div>
          <div class="auth-strength-meta">
            <span class="auth-strength-label">密码强度：{{ strength.label }}</span>
            <span class="auth-rule" :class="{ ok: hasMinLength }"><i></i>至少 8 位</span>
            <span class="auth-rule" :class="{ ok: hasMixed }"><i></i>字母与数字</span>
          </div>
        </div>

        <div v-if="isRegister" class="auth-field" :class="{ filled: !!confirmPassword }">
          <label for="authConfirmPassword">确认密码</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.confirm }">
            <AppIcon name="i-shield" />
            <input
              id="authConfirmPassword"
              ref="confirmRef"
              v-model="confirmPassword"
              :type="showConfirm ? 'text' : 'password'"
              autocomplete="new-password"
              :minlength="isRegister ? 8 : undefined" maxlength="128"
              placeholder=" "
              :aria-invalid="!!errors.confirm"
              :aria-describedby="errors.confirm ? 'err-confirm' : undefined"
              required
            />
            <button
              class="auth-show-password"
              type="button"
              :aria-label="showConfirm ? '隐藏确认密码' : '显示确认密码'"
              @click="showConfirm = !showConfirm"
            >
              {{ showConfirm ? '隐藏' : '显示' }}
            </button>
          </div>
          <p v-if="errors.confirm" id="err-confirm" role="alert" class="auth-error">{{ errors.confirm }}</p>
        </div>

        <div v-if="!isRegister" class="auth-options">
          <label class="auth-check">
            <input id="authRemember" v-model="remember" type="checkbox" /> 记住本次输入的账号
          </label>
          <button class="welcome-link" type="button" @click="openReset">忘记密码？</button>
        </div>

        <label v-else class="auth-check auth-agreement" :class="{ 'is-error': errors.agreement }">
          <input
            id="authAgreement"
            v-model="agreement"
            type="checkbox"
            :aria-invalid="!!errors.agreement"
            :aria-describedby="errors.agreement ? 'errAgreement' : undefined"
          />
          <span>我已阅读平台的内容规则与隐私说明</span>
        </label>
        <p v-if="errors.agreement" id="errAgreement" role="alert" class="auth-error">{{ errors.agreement }}</p>

        <!-- Cloudflare Turnstile 人机验证：后端配置 Site Key 时显示 -->
        <div v-if="isRegister && turnstileSiteKey" id="turnstileWidget" class="auth-turnstile"></div>

        <button class="solid-btn auth-submit" type="submit" :disabled="submitting">
          {{ submitting ? '处理中…' : submitLabel }} <AppIcon name="i-arrow" />
        </button>
        </form>
      </Transition>

      <!-- 找回密码（V1.0 M16）：申请 → 管理员核验发码 → 用码改密 -->
      <form v-if="resetOpen" class="auth-form auth-reset" novalidate @submit.prevent="confirmReset">
        <h2 class="auth-reset-title">找回密码</h2>
        <p class="auth-reset-hint">
          提交申请后由管理员核验身份，线下给你一次性重置码（30 分钟内有效）。
        </p>

        <div class="auth-field" :class="{ filled: !!identifier }">
          <label for="resetAccount">邮箱或用户名</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-users" />
            <input id="resetAccount" v-model="identifier" autocomplete="username" placeholder=" " />
          </div>
        </div>

        <button class="outline-btn" type="button" :disabled="resetBusy" @click="requestReset">
          {{ resetBusy ? '提交中…' : '提交重置申请' }}
        </button>

        <div class="auth-field" :class="{ filled: !!resetCode }">
          <label for="resetCode">一次性重置码</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-shield" />
            <input
              id="resetCode"
              v-model="resetCode"
              inputmode="numeric"
              maxlength="8"
              autocomplete="one-time-code"
              placeholder=" "
            />
          </div>
        </div>

        <div class="auth-field" :class="{ filled: !!resetNewPassword }">
          <label for="resetNewPassword">新密码（至少 8 位，含字母和数字）</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-shield" />
            <input
              id="resetNewPassword"
              v-model="resetNewPassword"
              type="password"
              autocomplete="new-password"
              maxlength="128"
              placeholder=" "
            />
          </div>
        </div>

        <button class="solid-btn auth-submit" type="submit" :disabled="resetBusy">
          {{ resetBusy ? '处理中…' : '用重置码设置新密码' }}
        </button>

        <p v-if="resetError" role="alert" class="auth-error">{{ resetError }}</p>
        <p v-else-if="resetMessage" role="status" class="auth-reset-msg">{{ resetMessage }}</p>

        <button class="welcome-link" type="button" @click="resetOpen = false">← 返回登录</button>
      </form>
      </div>

      <div class="auth-divider">或</div>

      <button
        v-if="localMode" ref="demoEnterRef"
        class="outline-btn auth-demo-enter"
        type="button"
        @click="enterPlatform"
      >
        {{ demoEnterLabel }}
      </button>

      <div v-if="API_BASE" class="auth-demo-note">
        <AppIcon name="i-info" />
        <span v-if="registrationEnabled">注册后默认是学生身份；教师身份需由管理员核验后授予。演示账号仅用于体验。</span>
        <span v-else>自助注册暂不可用。请联系管理员核验身份并开通账号。</span>
      </div>

      <div class="auth-back">
        <button type="button" class="welcome-link" @click="router.push({ name: 'welcome' })">
          ← 返回平台介绍
        </button>
      </div>
    </div>
  </section>
</template>
