export const clearingBoardView = `
<section class="view clearing-board" v-if="tab===0">
  <header class="view-head"><h2>出清看板</h2><p class="muted">边际电价、叠供阶梯与演算痕迹</p></header>
  <div class="toolbar">
    <select v-model.number="selectedPeriod" @change="loadPeriodBoard(); loadMutexLocks()">
      <option v-for="p in periods" :key="p.id" :value="p.id">{{ p.trade_date }} {{ p.period_code }}</option>
    </select>
    <button class="btn accent" v-if="canDispatch" @click="doCloseGate">关申报闸</button>
    <button class="btn" v-if="canDispatch" @click="doFormalRun">正式出清</button>
    <button class="btn ghost" v-if="canDispatch" @click="doTrialRun">试算出清</button>
    <button class="btn" v-if="canDispatch" @click="doSealLatest">封存最近快照</button>
  </div>
  <div class="kpi-grid" v-if="board">
    <motion-card v-for="k in boardKpis" :key="k.label" :label="k.label" :value="k.value"/>
  </div>
  <p class="mutex-banner" :class="board ? board.mutex_state : ''" v-if="board">
    <span v-if="board.mutex_state === 'expired'">超时世代互斥已到期：持锁人 {{ board.mutex_holder }} 的正式考核写权已作废，需重新接管世代。</span>
    <span v-else-if="board.mutex_state === 'held'">超时世代互斥有效：G{{ board.mutex_generation }} · 剩余 {{ board.mutex_remaining_seconds }}s · 正式考核须携带同一世代号。</span>
    <span v-else>本时段尚未启用超时世代互斥，正式考核仅受阻塞锁前提约束。</span>
  </p>
  <svg class="merit-svg" viewBox="0 0 480 200" v-if="meritPolyline">
    <polyline :points="meritPolyline" fill="none" stroke="#48f2b5" stroke-width="2"/>
  </svg>
  <table class="data-table"><thead><tr><th>时间</th><th>模式</th><th>边际价</th><th>出清量</th></tr></thead>
    <tbody><tr v-for="r in clearingRuns" :key="r.id"><td>{{r.created_at}}</td><td>{{r.run_mode}}</td><td class="num">{{r.marginal_price}}</td><td class="num">{{r.total_cleared_mwh}}</td></tr></tbody>
  </table>
</section>`;
