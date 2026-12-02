import { createApi } from "./api.js";
import { clearingBoardView } from "./views/clearing_board.js";
import { bidCurvesView } from "./views/bid_curves.js";
import { settlementLedgerView } from "./views/settlement_ledger.js";
import { congestionView } from "./views/congestion_view.js";
import { imbalanceView } from "./views/imbalance_view.js";
import { calendarView } from "./views/calendar_view.js";
import { unitsView } from "./views/units_view.js";
import { participantsView } from "./views/participants_view.js";
import { stubsView } from "./views/stubs_view.js";
import { auditView } from "./views/audit_view.js";

const { createApp, ref, computed, onMounted } = Vue;

const MotionCard = {
  props: ["label", "value"],
  template: `<div class="kpi-card"><span class="kpi-label">{{ label }}</span><span class="kpi-value">{{ value }}</span></div>`,
};

const shellTemplate = `
<div class="gridclear-app" :class="{ authed: !!token }">
  <div v-if="!token" class="login-screen">
    <div class="login-panel">
      <div class="brand">
        <div class="bolt"></div>
        <h1>电力现货出清台</h1>
        <p>边际出清 · 封存结算 · 阻塞考核</p>
      </div>
      <form @submit.prevent="login">
        <label>账号<input v-model="username" autocomplete="username"/></label>
        <label>密码<input v-model="password" type="password" autocomplete="current-password"/></label>
        <p class="err" v-if="err">{{ err }}</p>
        <button class="btn accent block">进入出清席</button>
      </form>
      <ul class="role-hint">
        <li>dispatcher / grid123 出清调度</li>
        <li>trader / bid123 申报员</li>
        <li>viewer / view123 只读</li>
      </ul>
    </div>
  </div>
  <template v-else>
    <aside class="rail">
      <motion-card label="登录身份" :value="user + ' · ' + role"/>
      <nav>
        <button v-for="(n,i) in nav" :key="n" :class="{ active: tab===i }" @click="tab=i">{{ n }}</button>
      </nav>
      <button class="btn ghost block" @click="logout">退出</button>
    </aside>
    <main class="stage">
      <p class="flash ok" v-if="actionOk">{{ actionOk }}</p>
      <p class="flash err" v-if="actionErr">{{ actionErr }}</p>
      ${clearingBoardView}
      ${bidCurvesView}
      ${settlementLedgerView}
      ${congestionView}
      ${imbalanceView}
      ${calendarView}
      ${unitsView}
      ${participantsView}
      ${stubsView}
      ${auditView}
    </main>
  </template>
</div>`;

createApp({
  components: { MotionCard },
  setup() {
    const token = ref(localStorage.getItem("gridclear_token") || "");
    const user = ref(localStorage.getItem("gridclear_user") || "");
    const role = ref(localStorage.getItem("gridclear_role") || "");
    const mySession = ref(localStorage.getItem("gridclear_session") || "");
    const username = ref("dispatcher");
    const password = ref("grid123");
    const err = ref("");
    const actionErr = ref("");
    const actionOk = ref("");
    const tab = ref(0);
    const nav = [
      "出清看板",
      "申报曲线",
      "结算流水",
      "阻塞锁",
      "偏差考核",
      "交易日历",
      "机组",
      "主体",
      "空桩桥",
      "操作审计",
    ];
    const api = createApi(token);
    const periods = ref([]);
    const selectedPeriod = ref(0);
    const board = ref(null);
    const clearingRuns = ref([]);
    const bids = ref([]);
    const ledger = ref([]);
    const congestionRows = ref([]);
    const imbalanceRows = ref([]);
    const marketDays = ref([]);
    const units = ref([]);
    const participantRows = ref([]);
    const auditRows = ref([]);
    const stubErr = ref("");
    const bidForm = ref({
      unit_code: "U-GAS-04",
      segment_no: 2,
      price_yuan_mwh: 330,
      quantity_mwh: 40,
    });
    const imbForm = ref({
      period_id: 0,
      assessed_mwh: 5,
      penalty_yuan: 1200,
      lock_key: "超时世代互斥",
      lock_generation: null,
    });
    const mutexLocks = ref([]);
    const auditAction = ref("");
    const auditSummaryRows = ref([]);

    const canDispatch = computed(() => role.value === "dispatcher");
    const canTrade = computed(() => role.value === "trader" || role.value === "dispatcher");

    function mutexLabel(state, generation) {
      const gen = generation ? `G${generation}` : "—";
      if (state === "held") return `有效 ${gen}`;
      if (state === "expired") return `已超时·作废 ${gen}`;
      if (state === "released") return `已释放 ${gen}`;
      return "未启用";
    }

    function mutexRowFor(periodId) {
      return mutexLocks.value.find((m) => m.scope_period_id === periodId) || null;
    }

    const boardKpis = computed(() => {
      if (!board.value) return [];
      const snap = board.value.latest_snapshot;
      return [
        { label: "申报闸", value: board.value.gate_state === "closed" ? "已关闸" : "开放" },
        { label: "边际电价", value: snap ? snap.marginal_price : "—" },
        { label: "出清量 MWh", value: snap ? snap.total_cleared_mwh : "—" },
        { label: "快照状态", value: snap ? snap.snapshot_status : "无" },
        { label: "正式结算", value: board.value.formal_settlement_mwh + " MWh" },
        { label: "阻塞锁", value: board.value.congestion_locked ? "已锁定" : "未锁定" },
        {
          label: "世代互斥",
          value: mutexLabel(board.value.mutex_state, board.value.mutex_generation),
        },
      ];
    });

    const meritPolyline = computed(() => {
      if (!bids.value.length) return "";
      const sorted = [...bids.value].sort(
        (a, b) => a.price_yuan_mwh - b.price_yuan_mwh
      );
      let cum = 0;
      const max = Math.max(...sorted.map((s) => s.quantity_mwh)) * sorted.length;
      const pts = sorted.map((s, i) => {
        cum += s.quantity_mwh;
        const x = 20 + (cum / max) * 440;
        const y = 180 - (s.price_yuan_mwh / 500) * 160;
        return `${x},${y}`;
      });
      return pts.join(" ");
    });

    const bidGroups = computed(() => {
      const map = {};
      for (const b of bids.value) {
        map[b.unit_code] = map[b.unit_code] || {
          unit: b.unit_code,
          fuel: b.fuel_type,
          segments: [],
        };
        map[b.unit_code].segments.push(b);
      }
      return Object.values(map);
    });

    const filteredLedger = computed(() =>
      ledger.value.filter((r) => !selectedPeriod.value || r.period_id === selectedPeriod.value)
    );
    const formalCount = computed(
      () => filteredLedger.value.filter((r) => r.entry_kind === "formal").length
    );
    const draftCount = computed(
      () => filteredLedger.value.filter((r) => r.entry_kind === "draft").length
    );
    const totalEnergy = computed(() =>
      filteredLedger.value
        .filter((r) => r.entry_kind === "formal")
        .reduce((s, r) => s + Number(r.energy_mwh), 0)
        .toFixed(2)
    );

    function flashOk(msg) {
      actionOk.value = msg;
      actionErr.value = "";
      setTimeout(() => (actionOk.value = ""), 3500);
    }
    function flashErr(e) {
      actionErr.value = String(e.message || e);
      actionOk.value = "";
    }

    async function login() {
      err.value = "";
      try {
        const data = await api.login(username.value, password.value);
        token.value = data.token;
        user.value = data.username;
        role.value = data.role;
        mySession.value = data.session_id || "";
        localStorage.setItem("gridclear_token", token.value);
        localStorage.setItem("gridclear_user", user.value);
        localStorage.setItem("gridclear_role", role.value);
        localStorage.setItem("gridclear_session", mySession.value);
        await refreshAll();
      } catch (e) {
        err.value = e.message;
      }
    }

    function logout() {
      token.value = "";
      user.value = "";
      role.value = "";
      mySession.value = "";
      localStorage.removeItem("gridclear_token");
      localStorage.removeItem("gridclear_user");
      localStorage.removeItem("gridclear_role");
      localStorage.removeItem("gridclear_session");
    }

    async function refreshAll() {
      const p = await api.periods();
      periods.value = p.items;
      if (!selectedPeriod.value && periods.value.length) {
        selectedPeriod.value = periods.value[0].id;
        imbForm.value.period_id = selectedPeriod.value;
      }
      await Promise.all([
        loadPeriodBoard(),
        loadBids(),
        loadLedger(),
        loadCongestion(),
        loadImbalance(),
        loadCalendar(),
        loadUnits(),
        loadParticipants(),
        loadAudits(),
        loadRuns(),
        loadMutexLocks(),
      ]);
    }

    async function loadPeriodBoard() {
      if (!selectedPeriod.value) return;
      board.value = await api.dashboard(selectedPeriod.value);
    }
    async function loadRuns() {
      clearingRuns.value = (await api.runs()).items;
    }
    async function loadBids() {
      if (!selectedPeriod.value) return;
      bids.value = (await api.bids(selectedPeriod.value)).items;
    }
    async function loadLedger() {
      ledger.value = (await api.ledger()).items;
    }
    async function loadCongestion() {
      congestionRows.value = (await api.congestion()).items;
    }
    async function loadImbalance() {
      imbalanceRows.value = (await api.imbalance()).items;
    }
    async function loadCalendar() {
      marketDays.value = (await api.days()).items;
    }
    async function loadUnits() {
      units.value = (await api.units()).items;
    }
    async function loadParticipants() {
      participantRows.value = (await api.participants()).items;
    }
    async function loadAudits() {
      const q = auditAction.value ? `?action=${encodeURIComponent(auditAction.value)}` : "";
      auditRows.value = (await api.audits(q)).items;
      auditSummaryRows.value = (await api.auditSummary()).items;
    }
    async function loadMutexLocks() {
      if (!selectedPeriod.value) return;
      const data = await api.mutexLocks(selectedPeriod.value);
      mutexLocks.value = data.items;
      const mine = mutexRowFor(selectedPeriod.value);
      const isMine =
        mine &&
        mine.effective &&
        (mine.holder === user.value && mine.holder_session === mySession.value);
      if (isMine) {
        imbForm.value.lock_key = mine.lock_key;
        imbForm.value.lock_generation = mine.generation;
      } else {
        // 别人持锁或锁已超时：清掉表单里的旧世代号，避免把作废世代带去写口。
        imbForm.value.lock_generation = null;
      }
    }

    async function doCloseGate() {
      try {
        await api.closeGate(selectedPeriod.value);
        flashOk("申报闸已关闭");
        await refreshAll();
      } catch (e) {
        flashErr(e);
      }
    }
    async function doFormalRun() {
      try {
        await api.runClearing({ period_id: selectedPeriod.value, run_mode: "formal" });
        flashOk("正式出清完成");
        await refreshAll();
      } catch (e) {
        flashErr(e);
      }
    }
    async function doTrialRun() {
      try {
        await api.runClearing({ period_id: selectedPeriod.value, run_mode: "trial" });
        flashOk("试算出清完成（不落正式封存链）");
        await refreshAll();
      } catch (e) {
        flashErr(e);
      }
    }
    async function doSealLatest() {
      try {
        const snaps = (await api.snapshots()).items.filter(
          (s) => s.period_id === selectedPeriod.value && s.snapshot_status === "pending_seal"
        );
        if (!snaps.length) throw new Error("无可封存快照");
        await api.sealSnapshot(snaps[0].id);
        flashOk("出清快照已封存");
        await refreshAll();
      } catch (e) {
        flashErr(e);
      }
    }
    async function doPostFormal() {
      try {
        await api.postFormal(selectedPeriod.value);
        flashOk("正式结算已入账");
        await loadLedger();
        await loadPeriodBoard();
      } catch (e) {
        flashErr(e);
      }
    }
    async function doPromote() {
      try {
        await api.post("/api/settlements/promote", { period_id: selectedPeriod.value });
        flashOk("草案已升正");
        await loadLedger();
      } catch (e) {
        flashErr(e);
      }
    }
    async function submitBid() {
      try {
        await api.post("/api/market/bids", {
          period_id: selectedPeriod.value,
          ...bidForm.value,
        });
        flashOk("报价段已保存");
        await loadBids();
      } catch (e) {
        flashErr(e);
      }
    }
    function barWidth(qty) {
      const max = Math.max(...bids.value.map((b) => b.quantity_mwh), 1);
      return Math.min(100, (qty / max) * 100);
    }
    async function lockRow(pid) {
      try {
        await api.lockCongestion(pid, "前端触发锁定");
        flashOk("阻塞段已锁定");
        await loadCongestion();
      } catch (e) {
        flashErr(e);
      }
    }
    async function assessFormal() {
      try {
        const payload = { ...imbForm.value };
        if (payload.lock_generation === null || payload.lock_generation === undefined) {
          delete payload.lock_generation;
        }
        await api.assessFormal(payload);
        flashOk("正式考核已入账（世代对齐）");
        await loadImbalance();
        await loadMutexLocks();
        await loadPeriodBoard();
      } catch (e) {
        flashErr(e);
        await loadMutexLocks().catch(() => {});
      }
    }
    async function acquireMutex(pid, ttl) {
      try {
        const data = await api.acquireLock({
          lock_key: "超时世代互斥",
          period_id: pid,
          ttl_seconds: ttl || 300,
        });
        flashOk(`已取得世代互斥 G${data.generation}`);
        await loadMutexLocks();
        await loadCongestion();
        await loadPeriodBoard();
      } catch (e) {
        flashErr(e);
        await loadMutexLocks().catch(() => {});
      }
    }
    async function renewMutex(pid, ttl) {
      try {
        await api.renewLock({ lock_key: "超时世代互斥", ttl_seconds: ttl || 300 });
        flashOk("世代租约已续持");
        await loadMutexLocks();
      } catch (e) {
        flashErr(e);
        await loadMutexLocks().catch(() => {});
      }
    }
    async function releaseMutex() {
      try {
        await api.releaseLock({ lock_key: "超时世代互斥" });
        flashOk("世代互斥已释放");
        imbForm.value.lock_generation = null;
        await loadMutexLocks();
        await loadCongestion();
      } catch (e) {
        flashErr(e);
      }
    }
    async function tryScada() {
      stubErr.value = "";
      try {
        await api.post("/api/stubs/scada_meter_bridge/pull", { meter_ids: ["M1"] });
      } catch (e) {
        stubErr.value = e.message;
      }
    }
    async function tryCim() {
      stubErr.value = "";
      try {
        await api.get("/api/stubs/cim_topology_bridge/nodes");
      } catch (e) {
        stubErr.value = e.message;
      }
    }

    onMounted(() => {
      if (token.value) refreshAll().catch((e) => flashErr(e));
    });

    return {
      token,
      user,
      role,
      username,
      password,
      err,
      actionErr,
      actionOk,
      tab,
      nav,
      periods,
      selectedPeriod,
      board,
      boardKpis,
      meritPolyline,
      clearingRuns,
      bids,
      bidGroups,
      bidForm,
      ledger,
      filteredLedger,
      formalCount,
      draftCount,
      totalEnergy,
      congestionRows,
      imbalanceRows,
      imbForm,
      mutexLocks,
      mutexLabel,
      mutexRowFor,
      auditAction,
      auditSummaryRows,
      marketDays,
      units,
      participantRows,
      auditRows,
      stubErr,
      canDispatch,
      canTrade,
      login,
      logout,
      loadPeriodBoard,
      loadBids,
      doCloseGate,
      doFormalRun,
      doTrialRun,
      doSealLatest,
      doPostFormal,
      doPromote,
      submitBid,
      barWidth,
      lockRow,
      assessFormal,
      acquireMutex,
      renewMutex,
      releaseMutex,
      loadAudits,
      loadMutexLocks,
      tryScada,
      tryCim,
    };
  },
  template: shellTemplate,
}).mount("#app");