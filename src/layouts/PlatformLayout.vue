<script setup>
import SiteHeader from '../components/SiteHeader.vue'
import SiteFooter from '../components/SiteFooter.vue'
import MobileTabBar from '../components/MobileTabBar.vue'
import GlobalSearchPanel from '../components/GlobalSearchPanel.vue'
import SearchResultsView from '../views/SearchResultsView.vue'
import { usePlatformLayoutViewModel } from '../viewmodels/layouts/PlatformLayoutViewModel.js'

const { showSearchResults } = usePlatformLayoutViewModel()
</script>

<template>
  <a class="skip-main" href="#top">跳至主要内容</a>
  <SiteHeader />
  <GlobalSearchPanel />

  <main class="main container" id="top" tabindex="-1">
    <!-- search=1 时在同一路由内展示完整结果视图；否则渲染栏目页面 -->
    <SearchResultsView v-if="showSearchResults" />
    <!-- 转场动画与原单文件原型一致：page-enter / page-exit -->
    <router-view v-else v-slot="{ Component }">
      <transition enter-active-class="page-enter" leave-active-class="page-exit" mode="out-in">
        <component :is="Component" />
      </transition>
    </router-view>
  </main>

  <SiteFooter />

  <!-- 手机端底部标签栏（桌面端不渲染） -->
  <MobileTabBar />
</template>
