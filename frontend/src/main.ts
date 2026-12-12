import {createApp,h} from 'vue'
import {createPinia} from 'pinia'
import {createRouter,createWebHistory,RouterView} from 'vue-router'
import App from './App.vue'
import Operations from './Operations.vue'
import './style.css'
const routes=[{path:'/operations',component:Operations},{path:'/',component:App},{path:'/case',component:App},{path:'/room/:code',component:App},{path:'/room/:code/:page',component:App}]
const router=createRouter({history:createWebHistory(),routes,scrollBehavior(){return {top:0}}})
createApp({render:()=>h(RouterView)}).use(createPinia()).use(router).mount('#app')
