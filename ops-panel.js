/* Operations panel: display only public ledger metadata and public operations notes. */
(() => {
  'use strict';
  const root = document.getElementById('opsPanel');
  if (!root) return;
  const asOf = document.getElementById('opsAsOf');
  const summaryBox = document.getElementById('opsSummary');
  const todoRows = document.getElementById('opsTodoRows');
  const problemRows = document.getElementById('opsProblemRows');
  const timelineBox = document.getElementById('opsTimeline');
  const dialog = document.getElementById('opsDialog');
  const dlgTitle = document.getElementById('opsDlgTitle');
  const dlgBody = document.getElementById('opsDlgBody');
  const dlgFoot = document.getElementById('opsDlgFoot');
  const refreshBtn = document.getElementById('opsRefreshBtn');
  const titleBtn = document.getElementById('opsTitleBtn');
  const refreshStatus = document.getElementById('opsRefreshStatus');
  const badges = {
    judge: { cls: 'badge-judge', label: '要判断' },
    work: { cls: 'badge-work', label: '要作業' },
    handover: { cls: 'badge-handover', label: '要引き継ぎ' }
  };
  const make = (tag, cls, value) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (value !== undefined) n.textContent = String(value);
    return n;
  };
  const details = new Map();
  let consistency = null;
  let notes = null;
  const appText = item => [item.app_id, item.app_name].filter(v => typeof v === 'string' && v).join(' ');

  const validConsistency = x => x && x.schema_version === 1 &&
    x.classification === 'public_ledger_metadata_only' &&
    x.summary && Number.isInteger(x.summary.errors) &&
    Number.isInteger(x.summary.warnings) && x.review &&
    Number.isInteger(x.review.total) && Number.isInteger(x.review.reviewed);
  const validNotes = x => x && x.schema_version === 1 &&
    x.classification === 'public_operations_notes_only' &&
    Array.isArray(x.todos) && Array.isArray(x.problems) && Array.isArray(x.timeline);
  const warningCount = check => {
    if (!consistency || !Array.isArray(consistency.warnings_by_check)) return null;
    const hit = consistency.warnings_by_check.find(w => w.check === check);
    return hit ? hit.count : 0;
  };
  const jstDate = iso => {
    const t = iso ? new Date(iso) : null;
    if (!t || !Number.isFinite(t.getTime())) return null;
    return new Intl.DateTimeFormat('ja-JP', {
      timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit'
    }).format(t).replaceAll('/', '-');
  };

  function openDetail(id) {
    const d = details.get(id);
    if (!d || !dialog) return;
    dlgTitle.textContent = d.title || '';
    dlgBody.replaceChildren();
    const app = appText(d);
    if (app) dlgBody.append(make('p', 'dlg-app', app));
    (d.sections || []).forEach(sec => {
      if (sec.heading) {
        const cls = 'dlg-sec' + (sec.tone === 'recommend' ? ' sec-recommend' : sec.tone === 'status' ? ' sec-status' : '');
        dlgBody.append(make('span', cls, sec.heading));
      }
      if (sec.text) dlgBody.append(make('p', '', sec.text));
    });
    if (typeof d.after === 'string' && d.after) {
      dlgBody.append(make('span', 'dlg-sec sec-after', '終わったら'));
      dlgBody.append(make('p', '', d.after));
    }
    dlgFoot.replaceChildren();
    if (d.link && typeof d.link.href === 'string' && d.link.href.startsWith('https://')) {
      const a = make('a', '', d.link.label || d.link.href);
      a.href = d.link.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      dlgFoot.append(a);
    }
    dialog.showModal();
  }

  function rowButton(item, labelText, opts) {
    const btn = make('button', 'ops-row' + (opts && opts.known ? ' is-known' : ''));
    btn.type = 'button';
    if (opts && opts.badge && badges[opts.badge]) {
      btn.append(make('span', 'ops-badge ' + badges[opts.badge].cls, badges[opts.badge].label));
    }
    if (opts && opts.known) btn.append(make('span', 'mark mark-known', '―'));
    const text = make('span', 'ops-text');
    const app = appText(item);
    if (app) text.append(make('span', 'ops-app', app));
    text.append(make('span', 'ops-item', labelText));
    btn.append(text);
    if (item.hint) btn.append(make('span', 'ops-note', item.hint));
    if (item.date) btn.append(make('span', 'ops-date', item.date));
    btn.append(make('span', 'ops-chevron', '›'));
    if (item.detail) {
      details.set(item.id, Object.assign({}, item.detail, { app_id: item.app_id, app_name: item.app_name }));
      btn.addEventListener('click', () => openDetail(item.id));
    }
    return btn;
  }

  function sumCard(cls, mark, label, numText, smallText, sub) {
    const card = make('div', 'sum-card ' + cls);
    const lab = make('span', 'sum-label');
    lab.append(make('span', '', mark), document.createTextNode(label));
    card.append(lab);
    const num = make('div', 'sum-num', numText);
    if (smallText) num.append(make('small', '', smallText));
    card.append(num, make('span', 'sum-sub', sub));
    return card;
  }

  function render() {
    details.clear();
    /* Summary cards */
    summaryBox.replaceChildren();
    const todoCount = notes ? notes.todos.length : null;
    let problemCount = null;
    if (notes) {
      problemCount = notes.problems.filter(p => {
        const c = p.check ? warningCount(p.check) : null;
        return c === null || c > 0;
      }).length;
    }
    summaryBox.append(
      sumCard('sum-amber', '●', '要対応', todoCount === null ? '—' : String(todoCount), todoCount === null ? '' : ' 件', 'あなたの判断・確認待ち'),
      sumCard('sum-red', '⚠', '問題', problemCount === null ? '—' : String(problemCount), problemCount === null ? '' : ' 件', '既知・対応不要は除く'),
      sumCard('', '✎', 'レビュー済み',
        consistency ? String(consistency.review.reviewed) : '—',
        consistency ? ' / ' + consistency.review.total : '',
        '技術レビュー完了のアプリ'),
      sumCard('sum-green', '✓', '整合性エラー',
        consistency ? String(consistency.summary.errors) : '—',
        consistency ? ' 件' : '',
        consistency ? '警告 ' + consistency.summary.warnings + '件は下の「問題」に整理' : '検査データ未取得')
    );
    /* As-of label */
    const genDate = consistency ? jstDate(consistency.generated_at) : null;
    asOf.textContent = genDate ? genDate + ' 時点' : (notes && notes.updated_at ? notes.updated_at + ' 時点' : '');

    /* Todo rows */
    todoRows.replaceChildren();
    if (notes) {
      notes.todos.forEach(t => todoRows.append(rowButton(t, t.label, { badge: t.badge })));
    } else {
      todoRows.append(make('p', 'ops-empty', '運用記録を取得できませんでした。'));
    }
    /* Problem rows (ops notes cross-checked against the latest check counts) */
    problemRows.replaceChildren();
    if (notes) {
      notes.problems.forEach(p => {
        const c = p.check ? warningCount(p.check) : null;
        if (c !== null && c === 0) return;
        let label = p.label;
        let detail = p.detail;
        if (c !== null && c > 0 && p.count_suffix) {
          label = p.label + ' ×' + c + p.count_suffix;
          if (detail) detail = Object.assign({}, detail, { title: detail.title + ' ×' + c + p.count_suffix });
        }
        const item = Object.assign({}, p, { detail });
        problemRows.append(rowButton(item, label, {}));
      });
      if (notes.known) problemRows.append(rowButton(notes.known, notes.known.label, { known: true }));
    } else {
      problemRows.append(make('p', 'ops-empty', '運用記録を取得できませんでした。'));
    }
    /* Timeline */
    timelineBox.replaceChildren();
    if (notes) {
      notes.timeline.forEach(ev => {
        const li = make('li', 'tl-item' + (ev.future ? ' is-future' : ''));
        li.append(make('span', 'tl-time', ev.time || ''));
        li.append(make('span', 'tl-dot' + (ev.live ? ' is-live' : ev.future ? ' is-future' : '')));
        const body = make('span', 'tl-body');
        const app = appText(ev);
        if (app) body.append(make('span', 'tl-app', app));
        body.append(make('span', 'tl-label', ev.label || ''));
        if (ev.live && ev.live_badge) body.append(make('span', 'tl-live-badge', ev.live_badge));
        if (ev.sub) body.append(make('span', 'tl-sub', ev.sub));
        (ev.links || []).forEach(l => {
          if (typeof l.href === 'string' && l.href.startsWith('https://')) {
            const a = make('a', '', l.label || l.href);
            a.href = l.href;
            a.target = '_blank';
            a.rel = 'noopener noreferrer';
            body.append(document.createTextNode(' '), a);
          }
        });
        li.append(body);
        timelineBox.append(li);
      });
    } else {
      timelineBox.append(make('li', 'ops-empty', '運用記録を取得できませんでした。'));
    }
  }

  if (dialog) {
    document.getElementById('opsDlgClose').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', e => {
      const r = dialog.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close();
    });
  }

  /* Cache-busting query + no-store so a home-screen (standalone) launch,
     which has no browser reload, still picks up freshly deployed data. */
  const load = (url, valid) => fetch(url + '?t=' + Date.now(), { cache: 'no-store' })
    .then(r => { if (!r.ok) throw new Error('unavailable'); return r.json(); })
    .then(x => { if (!valid(x)) throw new Error('invalid'); return x; })
    .catch(() => null);
  const jstTime = () => new Intl.DateTimeFormat('ja-JP', {
    timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit', hour12: false
  }).format(new Date());
  let refreshing = false;
  function refresh(manual) {
    if (refreshing) return;
    refreshing = true;
    if (manual) {
      if (refreshBtn) { refreshBtn.disabled = true; refreshBtn.classList.add('is-refreshing'); }
      if (refreshStatus) {
        refreshStatus.textContent = '更新中…';
        refreshStatus.classList.remove('is-error');
      }
    }
    Promise.all([
      load('./data/consistency.json', validConsistency),
      load('./data/ops-notes.json', validNotes)
    ]).then(([c, n]) => {
      /* Keep the previous data on a failed fetch; the status line reports
         the failure instead of blanking the panel. */
      if (c) consistency = c;
      if (n) notes = n;
      render();
      if (manual && refreshStatus) {
        if (c && n) {
          refreshStatus.textContent = '更新しました ' + jstTime();
          refreshStatus.classList.remove('is-error');
        } else if (c || n) {
          refreshStatus.textContent = '一部更新できませんでした';
          refreshStatus.classList.add('is-error');
        } else {
          refreshStatus.textContent = '更新できませんでした';
          refreshStatus.classList.add('is-error');
        }
      }
    }).finally(() => {
      refreshing = false;
      if (refreshBtn) { refreshBtn.disabled = false; refreshBtn.classList.remove('is-refreshing'); }
    });
  }
  if (refreshBtn) refreshBtn.addEventListener('click', () => refresh(true));
  if (titleBtn) titleBtn.addEventListener('click', () => refresh(true));
  refresh(false);
})();
