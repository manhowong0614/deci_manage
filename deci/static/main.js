import {createApp, reactive, nextTick} from './vendor/vue-3.5.22.js'
import web from './browser.js'
import sentences from './lib/sentences.js'
import {atlasImage} from './lib/image-assets.js'

const WordPreview = {
  props: {words: Array, title: String, label: String, subtitle: {default: '本局词单'}},
  data() { return {open: false, meanings: true, voice: null} },
  computed: {
    sorted() { return [...(this.words || [])].sort((a,b) => a.en.localeCompare(b.en)) }
  },
  methods: {
    hasVoice(word) { return Object.hasOwn(sentences, word) },
    listen(word) {
      this.voice?.destroy()
      this.voice = web.createInnerAudioContext()
      this.voice.src = '/deci/static/assets/voice/' + encodeURIComponent(word) + '.wav'
      this.voice.play()
    },
    close() { this.open = false; this.voice?.destroy(); this.$refs.trigger?.focus() }
  },
  beforeUnmount() { this.voice?.destroy() },
  template: `<div v-if="sorted.length" class="preview">
    <button class="trigger" ref="trigger" @click="open=true;meanings=true;$nextTick(()=>$refs.close.focus())">{{label}} · {{sorted.length}}</button>
    <template v-if="open">
      <div class="shade" @click="close"></div>
      <div class="panel" role="dialog" aria-label="词汇预览" @keydown.esc="close">
        <div class="head"><strong>{{title}}</strong><button ref="close" class="close" @click="close">收起</button></div>
        <div class="tools">{{subtitle}} · 共 {{sorted.length}} 词<button @click="meanings=!meanings">{{meanings?'遮住释义':'显示释义'}}</button></div>
        <div class="list"><div class="row" v-for="word in sorted" :key="word.en+' '+word.zh">
          <div class="term">{{word.en}}<div v-if="meanings" class="meaning">{{word.zh}}</div></div>
          <button v-if="hasVoice(word.en)" class="listen" @click="listen(word.en)">▷ 听音</button>
        </div></div>
      </div>
    </template></div>`
}

const ChoicePicker = {
  props: ['range', 'rangeKey', 'value'],
  emits: ['change'],
  template: `<label class="choice-picker"><slot></slot><select :value="value ?? 0" @change="$emit('change',$event)">
    <option v-for="(entry,index) in range" :value="index">{{rangeKey ? entry[rangeKey] : entry}}</option>
  </select></label>`
}

async function start() {
  const name = document.body.dataset.page
  const {default: page} = await import('./pages/' + name + '/' + name + '.js')
  page.data = reactive(page.data)
  page.setData = (values, after) => {
    Object.assign(page.data, values)
    if (after) nextTick(after)
  }
  page.onLoad?.(Object.fromEntries(new URLSearchParams(location.search)))
  if (web.leaving) return
  page.onShow?.()
  const app = createApp({
    data: () => page.data,
    methods: {
      atlasImage,
      act(method, event) {
        page[method]({currentTarget: event.currentTarget, detail: {value: event.target.value}})
      }
    }
  })
  app.component('word-preview', WordPreview)
  app.component('choice-picker', ChoicePicker)
  app.mount('#challenge')
  page.onReady?.()
  window.addEventListener('pagehide', event => {
    page.onHide?.()
    if (!event.persisted) page.onUnload?.()
  })
  window.addEventListener('pageshow', event => { if (event.persisted) page.onShow?.() })
}

start().catch(error => {
  console.error(error)
  document.querySelector('#notice').textContent = '得词暂时无法打开，请刷新重试。'
})
