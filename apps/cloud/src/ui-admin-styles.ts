/** Account administration and account deletion pages. */
export const adminCss=`
.admin-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.admin-stat{display:grid;gap:4px;padding:16px 18px;background:var(--surface);border:1px solid var(--line);border-radius:12px}
.admin-stat span,.admin-stat small{color:var(--muted);font-size:12px}
.admin-stat strong{font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}
.admin-card-head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-bottom:14px}
.admin-card-head h2,.admin-identity p{margin:0}
.admin-identity p{color:var(--muted)}
.admin-search{display:flex;gap:8px;flex:0 1 420px}
.admin-search input:not([type=hidden]){margin:0}
.admin-table{width:100%;border-collapse:collapse;font-size:13px}
.admin-table th,.admin-table td{padding:11px 10px;text-align:left;vertical-align:middle;border-bottom:1px solid var(--line)}
.admin-table th{color:var(--muted);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.06em}
.admin-table .num{text-align:right;font-variant-numeric:tabular-nums}
.admin-table th,.admin-table .when{white-space:nowrap}
.admin-account{overflow-wrap:anywhere}
.admin-account a{display:grid;color:var(--text);text-decoration:none}
.admin-account a:hover strong{color:var(--accent)}
.admin-account small{color:var(--muted)}
.admin-badges{display:inline-flex;flex-wrap:wrap;gap:6px}
.admin-pager{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-top:14px;color:var(--muted);font-size:13px}
.admin-pager>span:last-child{display:flex;gap:8px}
.admin-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:0}
.admin-facts dt{color:var(--muted);font-size:12px}
.admin-facts dd{margin:2px 0 0;font-weight:600}
.admin-empty{color:var(--muted)}
.admin-notice{display:block;margin:0;padding:12px 16px;border:1px solid var(--line-strong);border-radius:10px;background:var(--surface-raised)}
.admin-notice.error{color:var(--danger);background:var(--danger-bg);border-color:var(--danger-border)}
.admin-back{justify-self:start}
.admin-action-block{padding-top:16px;margin-top:16px;border-top:1px solid var(--line)}
.admin-action{display:grid;gap:8px;justify-items:start;max-width:460px}
.admin-confirm{width:100%;margin:0}
.admin-danger.card{border-color:var(--danger-border)}
@media(max-width:860px){
  .admin-stats{grid-template-columns:repeat(2,minmax(0,1fr))}
  .admin-table thead{display:none}
  .admin-table,.admin-table tbody,.admin-table tr,.admin-table td{display:block}
  .admin-table tr{padding:10px 0;border-bottom:1px solid var(--line)}
  .admin-table td{display:flex;justify-content:space-between;gap:12px;padding:4px 0;border:0}
  .admin-table td[data-label]::before{content:attr(data-label);color:var(--muted)}
  .admin-search{flex:1 1 100%}
}
`;
