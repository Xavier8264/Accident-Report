/* ===========================================================================
   common.js -- the tiny shared client runtime (standalone Accident Report).

   The incident page only needs a JSON POST helper and HTML escaping, so this is
   the minimal BT object those depend on (a trimmed copy of the Bay Tracker's).
   ========================================================================== */
const BT = (function () {
  async function post(url, body) {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await r.json(); } catch (e) {}
    return { ok: r.ok && data.ok !== false, status: r.status, data };
  }
  async function get(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) return { ok: false, status: r.status, data: null };
    return { ok: true, status: r.status, data: await r.json() };
  }
  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  return { post, get, escapeHtml };
})();
