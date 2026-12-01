import {createApp} from 'vue'
import {createPinia} from 'pinia'
import {createRouter,createWebHistory} from 'vue-router'
import App from './App.vue'
import './style.css'
const routes=[{path:'/',component:App},{path:'/case',component:App},{path:'/room/:code',component:App},{path:'/room/:code/:page',component:App}]
const router=createRouter({history:createWebHistory(),routes,scrollBehavior(){return {top:0}}})
createApp(App).use(createPinia()).use(router).mount('#app')
