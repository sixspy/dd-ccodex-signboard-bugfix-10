window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["history-view"] = {
  template: `
  <div class="panel">
    <h2>变更历史</h2>
    <p class="lead">发布、撤屏、覆盖与台账变更同源可追溯；抢败记账以同票贯穿败方账、历史与审计。</p>
    <p class="lead" v-if="loseCount !== null">败方账实账 {{ loseCount }} 条，复核态：{{ loseReviewed ? "已复核" : "未复核" }}</p>
    <table>
      <thead><tr><th>ID</th><th>实体</th><th>动作</th><th>详情</th><th>操作者</th></tr></thead>
      <tbody>
        <tr v-for="h in items" :key="h.id" :class="h.entity_kind === 'publish_lose' ? 'row-lose' : ''">
          <td>{{ h.id }}</td><td>{{ h.entity_kind }}#{{ h.entity_id }}</td>
          <td>{{ h.action }}</td><td>{{ h.detail }}</td><td>{{ h.actor }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [], loseCount: null, loseReviewed: false }; },
  async mounted() {
    this.items = (await SB.api("/api/history")).items;
    const d = await SB.api("/api/dashboard");
    this.loseCount = d.lose_ledger_count;
    this.loseReviewed = d.lose_ledger_reviewed;
  }
};
