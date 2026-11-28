window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["screens-view"] = {
  template: `
  <div class="panel">
    <h2>屏幕台账</h2>
    <p class="lead">物理终端绑定分区、分辨率与在线状态；抢败记账按屏幕归属可追。</p>
    <p class="lead" v-if="loseCount !== null">本页可见败方账实账 {{ loseCount }} 条，复核态：{{ loseReviewed ? "已复核" : "未复核" }}</p>
    <table>
      <thead><tr><th>编码</th><th>标题</th><th>分区</th><th>分辨率</th><th>状态</th><th>风险</th></tr></thead>
      <tbody>
        <tr v-for="s in items" :key="s.id">
          <td>{{ s.code }}</td><td>{{ s.title }}</td><td>{{ s.zone_title }}</td>
          <td>{{ s.resolution }}</td>
          <td><span class="badge" :class="s.status==='online'?'':(s.status==='maintenance'?'bad':'warn')">{{ s.status_label }}</span></td>
          <td>{{ s.risk_level }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [], loseCount: null, loseReviewed: false }; },
  async mounted() {
    this.items = (await SB.api("/api/screens")).items;
    const d = await SB.api("/api/dashboard");
    this.loseCount = d.lose_ledger_count;
    this.loseReviewed = d.lose_ledger_reviewed;
  }
};
