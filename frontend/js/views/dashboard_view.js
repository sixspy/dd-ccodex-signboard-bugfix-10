window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["dashboard-view"] = {
  template: `
  <div class="panel">
    <h2>总览</h2>
    <p class="lead">{{ meta.skeleton || "加载中…" }}</p>
    <div class="stats">
      <div class="stat" v-for="s in cards" :key="s.k"><b>{{ s.v }}</b><span>{{ s.l }}</span></div>
    </div>
    <p class="lead" v-if="meta.lose_ledger_count === 0">抢败台账：暂无抢败记账</p>
    <p class="err" v-else-if="meta.lose_ledger_count > 0 && !meta.lose_ledger_reviewed">
      抢败台账未复核：实账 {{ meta.lose_ledger_count }} 条（存在空账或半票，不得当已复核）
    </p>
    <p class="lead" v-else-if="meta.lose_ledger_count > 0">抢败台账已复核：实账 {{ meta.lose_ledger_count }} 条</p>
  </div>`,
  data() { return { meta: {}, cards: [] }; },
  async mounted() {
    const d = await SB.api("/api/dashboard");
    this.meta = d;
    this.cards = [
      { k: "screens", l: "屏幕总数", v: d.screens },
      { k: "online", l: "在线屏幕", v: d.online_screens },
      { k: "assets", l: "可播素材", v: d.ready_assets },
      { k: "pubs", l: "正式发布", v: d.official_publications },
      { k: "shadows", l: "待升正影子", v: d.open_shadows },
      { k: "ov", l: "生效覆盖", v: d.active_overrides },
      { k: "lose", l: "抢败实账", v: d.lose_ledger_count },
    ];
  }
};
