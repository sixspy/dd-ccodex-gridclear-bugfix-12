export const auditView = `
<section class="view audit" v-if="tab===9">
  <header class="view-head"><h2>操作审计</h2><p class="muted">关闸、出清、封存、结算与世代争用留痕</p></header>
  <div class="toolbar">
    <select v-model="auditAction" @change="loadAudits">
      <option value="">全部动作</option>
      <option value="正式偏差考核">正式偏差考核</option>
      <option value="世代失配拒绝">世代失配拒绝</option>
      <option value="锁超时作废">锁超时作废</option>
      <option value="接管超时锁">接管超时锁</option>
      <option value="争用失败">争用失败</option>
      <option value="越权释放">越权释放</option>
      <option value="阻塞锁定">阻塞锁定</option>
      <option value="正式结算入账">正式结算入账</option>
    </select>
  </div>
  <div class="audit-summary" v-if="auditSummaryRows.length">
    <span v-for="s in auditSummaryRows" :key="s.action" class="audit-count">
      {{ s.action }} <strong>{{ s.cnt }}</strong>
    </span>
  </div>
  <ul class="audit-feed">
    <li v-for="a in auditRows" :key="a.id" :class="a.action">
      <time>{{ a.created_at }}</time>
      <strong>{{ a.actor }}</strong>
      <span class="audit-action">{{ a.action }}</span>
      <code>{{ a.target }}</code>
      <span class="audit-detail" v-if="a.detail_json">{{ a.detail_json }}</span>
    </li>
  </ul>
</section>`;
