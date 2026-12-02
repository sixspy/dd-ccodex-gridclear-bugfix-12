export const imbalanceView = `
<section class="view imbalance" v-if="tab===4">
  <header class="view-head"><h2>偏差考核</h2><p class="muted">草案试算、世代互斥与正式罚没入账</p></header>
  <div class="mutex-strip" v-if="canDispatch">
    <span class="mutex-chip" :class="(mutexRowFor(imbForm.period_id)||{}).state || 'absent'">
      <strong>超时世代互斥</strong>
      {{ mutexLabel((mutexRowFor(imbForm.period_id)||{}).state, (mutexRowFor(imbForm.period_id)||{}).generation) }}
      <em v-if="mutexRowFor(imbForm.period_id)">持锁：{{ mutexRowFor(imbForm.period_id).holder }}</em>
    </span>
    <button class="btn sm accent" v-if="!(mutexRowFor(imbForm.period_id)||{}).effective" @click="acquireMutex(imbForm.period_id, 300)">取得世代锁</button>
    <button class="btn sm" v-if="(mutexRowFor(imbForm.period_id)||{}).effective" @click="renewMutex(imbForm.period_id, 300)">续持</button>
    <button class="btn sm ghost" v-if="(mutexRowFor(imbForm.period_id)||{}).effective" @click="releaseMutex">释放</button>
  </div>
  <form class="inline-form" v-if="canDispatch" @submit.prevent="assessFormal">
    <select v-model.number="imbForm.period_id" @change="loadMutexLocks"><option v-for="p in periods" :key="p.id" :value="p.id">{{p.period_code}}</option></select>
    <input v-model.number="imbForm.assessed_mwh" type="number" step="0.01" placeholder="偏差电量"/>
    <input v-model.number="imbForm.penalty_yuan" type="number" step="0.01" placeholder="考核金额"/>
    <label class="gen-field">世代号
      <input v-model.number="imbForm.lock_generation" type="number" min="1" placeholder="持锁世代"/>
    </label>
    <button class="btn warn">正式考核入账</button>
  </form>
  <p class="hint">正式考核的世代号须与「超时世代互斥」持锁世代逐字对齐；锁超时后旧世代当场作废，旧会话与旧持有人即便携带新世代号也不得写入。</p>
  <table class="data-table">
    <thead><tr><th>时段</th><th>偏差MWh</th><th>金额</th><th>性质</th><th>世代</th><th>写入人</th><th>时间</th></tr></thead>
    <tbody>
      <tr v-for="a in imbalanceRows" :key="a.id" :class="a.assessment_kind">
        <td>{{ a.period_code }}</td><td class="num">{{ a.assessed_mwh }}</td>
        <td class="num">{{ a.penalty_yuan }}</td>
        <td><span class="pill" :class="a.assessment_kind">{{ a.assessment_kind }}</span></td>
        <td class="num">{{ a.lock_generation ? 'G' + a.lock_generation : '—' }}</td>
        <td>{{ a.created_by }}</td><td>{{ a.created_at }}</td>
      </tr>
    </tbody>
  </table>
</section>`;
