export const congestionView = `
<section class="view congestion" v-if="tab===3">
  <header class="view-head"><h2>阻塞锁</h2><p class="muted">断面越限处置、入账互锁与超时世代真伪</p></header>
  <table class="data-table">
    <thead><tr><th>交易日</th><th>时段</th><th>阻塞锁</th><th>锁定人</th><th>超时世代互斥</th><th>持锁人</th><th>世代</th><th>操作</th></tr></thead>
    <tbody>
      <tr v-for="row in congestionRows" :key="row.period_id">
        <td>{{ row.trade_date }}</td><td>{{ row.period_code }}</td>
        <td><span :class="row.locked ? 'pill locked' : 'pill open'">{{ row.locked ? '已锁定' : '未锁定' }}</span></td>
        <td>{{ row.locked_by || '—' }}</td>
        <td>
          <span class="pill mutex" :class="row.mutex_state">
            {{ row.mutex_state === 'held' ? '有效' : row.mutex_state === 'expired' ? '已超时·作废' : row.mutex_state === 'released' ? '已释放' : '未启用' }}
          </span>
          <span class="mutex-note" v-if="row.mutex_stale_holder">旧持有人 {{ row.mutex_holder }} 仍挂在行上，但写权已作废</span>
        </td>
        <td>{{ row.mutex_holder || '—' }}</td>
        <td class="num">{{ row.mutex_generation ? 'G' + row.mutex_generation : '—' }}</td>
        <td class="row-actions">
          <button class="btn sm" v-if="canDispatch ? !row.locked : false" @click="lockRow(row.period_id)">锁定</button>
          <button class="btn sm accent" v-if="canDispatch ? row.mutex_state !== 'held' : false" @click="acquireMutex(row.period_id, 300)">接管世代</button>
          <button class="btn sm" v-if="canDispatch ? row.mutex_state === 'held' : false" @click="renewMutex(row.period_id, 300)">续持</button>
        </td>
      </tr>
    </tbody>
  </table>
  <p class="hint">正式偏差考核须先完成阻塞锁定，且持有「超时世代互斥」的有效世代。锁一旦超时，旧持有人的写权当场作废，页面不得再显示其有效。</p>
</section>`;
