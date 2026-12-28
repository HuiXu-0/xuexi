<script setup>
import AppIcon from '../components/AppIcon.vue'
import { useWelcomeLayoutViewModel } from '../viewmodels/layouts/WelcomeLayoutViewModel.js'

const { theme, goHome, goLogin, goWelcome, onThemeToggle, scrollToFeatures } = useWelcomeLayoutViewModel()
</script>

<template>
  <div class="welcome-gate">
    <div class="welcome-backdrop" aria-hidden="true">
      <div class="welcome-orb one"></div>
      <div class="welcome-orb two"></div>
    </div>

    <header class="welcome-header">
      <a class="brand" href="/welcome" aria-label="陕西科技大学镐京学院学习平台介绍页" @click.prevent="goWelcome">
        <div class="brand-stack">
          <img class="brand-logo" src="/assets/haojing-logo.png" alt="陕西科技大学镐京学院" width="300" height="42" />
          <div class="brand-row">
            <img class="brand-logo-sub" src="/assets/iflytek-logo.png" alt="科大讯飞 iFLYTEK" width="90" height="30" />
            <span class="brand-title">校园学习平台</span>
          </div>
        </div>
      </a>

      <div class="welcome-header-actions">
        <!-- data-welcome-scroll 作为移动端媒体查询的隐藏钩子（与参考文件一致） -->
        <button
          class="welcome-link"
          type="button"
          data-welcome-scroll="welcomeFeatures"
          @click="scrollToFeatures"
        >
          平台特色
        </button>
        <button
          class="icon-btn"
          type="button"
          :aria-label="theme === 'dark' ? '切换到浅色模式' : '切换到深色模式'"
          :title="theme === 'dark' ? '切换到浅色模式' : '切换到深色模式'"
          @click="onThemeToggle"
        >
          <AppIcon :name="theme === 'dark' ? 'i-sun' : 'i-moon'" />
        </button>
        <button class="welcome-link" type="button" @click="goLogin">登录 / 注册</button>
        <button class="solid-btn" type="button" @click="goHome">
          进入平台 <AppIcon name="i-arrow" />
        </button>
      </div>
    </header>

    <!--
      宣传页 ↔ 登录页不加 page-enter/page-exit 转场：
      参考文件这里是即时切换（只切 hidden），且 WelcomeView 是三段式片段根节点，
      套 <Transition> 会报「non-element root」并和 welcome-copy 自带的
      revealUp 叠加成双重动画，mode=out-in 还会留出一段空白。
      平台内 10 个页面的转场仍由 PlatformLayout 负责，与原原型一致。
    -->
    <router-view />
  </div>
</template>
