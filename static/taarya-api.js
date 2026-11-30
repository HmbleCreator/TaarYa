/**
 * TaarYa — Shared API Client & Render Helpers
 * Include this in every screen BEFORE screen-specific scripts:
 *   <script src="/static/taarya-api.js"></script>
 */
(function (global) {
    'use strict';

    const BASE = '';   // same origin

    /* ── Utilities ─────────────────────────────────────────── */
    async function _get(path) {
        const r = await fetch(BASE + path);
        if (!r.ok) throw new Error(`GET ${path} → ${r.status}`);
        return r.json();
    }

    async function _post(path, body) {
        const r = await fetch(BASE + path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!r.ok) throw new Error(`POST ${path} → ${r.status}`);
        return r.json();
    }

    function qs(params) {
        const p = Object.entries(params).filter(([, v]) => v !== undefined && v !== null);
        return p.length ? '?' + p.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&') : '';
    }

    function readFileAsBase64(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => {
                const result = String(reader.result || '');
                const comma = result.indexOf(',');
                resolve(comma >= 0 ? result.slice(comma + 1) : result);
            };
            reader.onerror = () => reject(reader.error || new Error('Failed to read file'));
            reader.readAsDataURL(file);
        });
    }

    /* ── API Layer ──────────────────────────────────────────── */
    const api = {
        stats:   () => _get('/api/stats'),
        regions: () => _get('/api/regions'),
        spaceVolume: ({ limit = 8000, minParallax, magLimit } = {}) =>
            _get('/api/stars/space-volume' + qs({
                limit,
                min_parallax: minParallax,
                mag_limit: magLimit,
            })),
        mlClusters: ({ limit = 4000, minParallax, magLimit, clusterCount } = {}) =>
            _get('/api/stars/ml-clusters' + qs({
                limit,
                min_parallax: minParallax,
                mag_limit: magLimit,
                cluster_count: clusterCount,
            })),
        discovery: ({ limit = 15, poolLimit = 3000, radiusDeg = 0.08, mode = 'balanced' } = {}) =>
            _get('/api/stars/discovery' + qs({
                limit,
                pool_limit: poolLimit,
                radius_deg: radiusDeg,
                mode,
            })),

        ingestionStatus: () => _get('/api/ingest/status'),
        ingestCatalog: ({ catalogSource, filepath, limit, fieldMap } = {}) =>
            _post('/api/ingest/catalog', {
                catalog_source: catalogSource,
                filepath,
                limit,
                field_map: fieldMap,
            }),

        uploadCatalog: async ({ catalogSource, file, limit, fieldMap } = {}) => {
            if (!file) throw new Error('A file must be selected before upload');
            const contentBase64 = await readFileAsBase64(file);
            return _post('/api/ingest/catalog/upload', {
                catalog_source: catalogSource,
                filename: file.name || 'upload.csv',
                content_base64: contentBase64,
                limit,
                field_map: fieldMap,
            });
        },

        // Stars
        coneSearch: (ra, dec, radius, { unit = 'deg', frame = 'icrs', magLimit, minParallax, limit = 100 } = {}) =>
            _get('/api/stars/cone-search' + qs({ 
                ra, dec, radius, unit, frame, 
                mag_limit: magLimit, min_parallax: minParallax, limit 
            })),

        lookupStar: (sourceId) => _get(`/api/stars/lookup/${encodeURIComponent(sourceId)}`),

        getStarPhysics: (sourceId) => _get(`/api/stars/physics/${encodeURIComponent(sourceId)}`),

        convertCoords: (ra, dec, fromFrame) => 
            _get('/api/stars/convert-coords' + qs({ ra, dec, from_frame: fromFrame })),

        nearbyStar: (sourceId, { radius = 0.5, limit = 50 } = {}) =>
            _get(`/api/stars/nearby/${encodeURIComponent(sourceId)}` + qs({ radius, limit })),

        countStars: (ra, dec, radius) => _get('/api/stars/count' + qs({ ra, dec, radius })),

        // Papers
        searchPapers: (q, limit = 10) => _get('/api/papers/search' + qs({ q, limit })),
        papersByTopic: (keyword, limit = 20) => _get('/api/papers/topic' + qs({ keyword, limit })),
        papersByStar: (sourceId) => _get(`/api/papers/by-star/${encodeURIComponent(sourceId)}`),

        // Hybrid search
        hybridSearch: ({ q, ra, dec, radius, sourceId, limit = 20 } = {}) =>
            _get('/api/search/hybrid' + qs({ q, ra, dec, radius, source_id: sourceId, limit })),

        coneWithContext: (ra, dec, radius, limit = 50) =>
            _get('/api/search/cone-with-context' + qs({ ra, dec, radius, limit })),

        // Agent
        ask: (query, chatHistory = null) =>
            _post('/api/agent/ask', { query, chat_history: chatHistory }),

        askStream: async (query, chatHistory, onEvent) => {
            const r = await fetch(BASE + '/api/agent/ask/stream', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ query, chat_history: chatHistory }),
            });
            if (!r.ok) throw new Error(`POST /api/agent/ask/stream → ${r.status}`);

            const reader = r.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const chunks = buffer.split(/\r?\n\r?\n/);
                buffer = chunks.pop() || '';

                for (const chunk of chunks) {
                    const dataLines = chunk
                        .split(/\r?\n/)
                        .filter(line => line.startsWith('data:'))
                        .map(line => line.slice(5).trimStart());

                    if (!dataLines.length) continue;

                    try {
                        const parsed = JSON.parse(dataLines.join('\n'));
                        onEvent(parsed);
                    } catch (e) {
                        // skip malformed
                    }
                }
            }
        },
    };

    /* ── Export Helpers ─────────────────────────────────────── */
    const STAR_COLS = ['source_id', 'ra', 'dec', 'phot_g_mean_mag', 'parallax', 'pmra', 'pmdec'];

    function exportCSV(stars) {
        const header = STAR_COLS.join(',');
        const rows = stars.map(s =>
            STAR_COLS.map(k => {
                const v = s[k];
                if (v === null || v === undefined) return '';
                return typeof v === 'string' && v.includes(',') ? `"${v}"` : v;
            }).join(',')
        );
        const blob = new Blob([header + '\n' + rows.join('\n')], { type: 'text/csv' });
        _triggerDownload(blob, 'taarya_stars.csv');
    }

    function exportJSON(stars) {
        const blob = new Blob([JSON.stringify(stars, null, 2)], { type: 'application/json' });
        _triggerDownload(blob, 'taarya_stars.json');
    }

    function _triggerDownload(blob, filename) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
    }

    /* ── Render Helpers ─────────────────────────────────────── */
    const render = {

        /** Card for a single star */
        starCard: (star, { clickable = false } = {}) => {
            const dist = star.parallax && star.parallax > 0
                ? (1000 / star.parallax).toFixed(1) + ' ly'
                : '-';
            const mag = star.phot_g_mean_mag != null ? star.phot_g_mean_mag.toFixed(2) : '-';
            const ra = star.ra != null ? star.ra.toFixed(4) : '-';
            const dec = star.dec != null ? star.dec.toFixed(4) : '-';
            return `
        <div class="ty-star-card" data-source-id="${_escHtml(star.source_id || '')}">
          <div class="ty-card-row">
            <div>
              <div class="ty-card-id">${_escHtml(star.source_id || 'Unknown')}</div>
              <div class="ty-card-sub">RA ${ra} deg, Dec ${dec} deg</div>
            </div>
            <div class="ty-card-metric">
              <div class="ty-card-mag">G ${mag}</div>
              <div class="ty-card-meta">${dist}</div>
            </div>
          </div>
          ${star.angular_distance != null ? `<div class="ty-card-meta">offset ${(star.angular_distance * 60).toFixed(2)} arcmin</div>` : ''}
        </div>`;
        },

        /** Card for a paper */
        paperCard: (paper, { clickable = false } = {}) => {
            const authorsRaw = Array.isArray(paper.authors)
                ? paper.authors
                : (paper.authors || '').split(',');
            const authors = authorsRaw.slice(0, 2).join(', ') + (authorsRaw.length > 2 ? ' et al.' : '');
            const date = paper.published_date ? paper.published_date.slice(0, 7) : '';
            const score = paper.score != null ? (paper.score * 100).toFixed(0) + '% match' : '';
            const catsRaw = Array.isArray(paper.categories)
                ? paper.categories
                : (paper.categories || '').split(' ');
            const cats = catsRaw.filter(Boolean).slice(0, 2).map(c =>
                `<span class="ty-tag">${_escHtml(c)}</span>`
            ).join('');
            return `
        <div class="ty-paper-card" data-arxiv-id="${_escHtml(paper.arxiv_id || '')}">
          <div class="ty-card-row">
            <div style="flex:1;min-width:0;">
              <div class="ty-paper-title">${_escHtml(paper.title || 'Untitled')}</div>
              <div class="ty-card-sub">${_escHtml(authors)}</div>
              <div class="ty-tag-row">${cats}</div>
            </div>
            <div class="ty-card-metric">
              ${date ? `<div class="ty-card-meta">${_escHtml(date)}</div>` : ''}
              ${score ? `<div class="ty-card-meta">${_escHtml(score)}</div>` : ''}
              ${paper.arxiv_id ? `<a href="https://arxiv.org/abs/${encodeURIComponent(paper.arxiv_id)}" target="_blank" rel="noopener" class="ty-card-meta">arXiv</a>` : ''}
            </div>
          </div>
          ${paper.abstract ? `<div class="ty-paper-abstract">${_escHtml(paper.abstract)}</div>` : ''}
        </div>`;
        },

        /** Status badge for a backend */
        statusBadge: (name, statusObj) => {
            const ok = statusObj && statusObj.status !== 'error' && statusObj.status !== 'disconnected';
            return `<span class="status-pill" data-state="${ok ? 'ok' : 'error'}">${_escHtml(name)}: ${ok ? 'Online' : 'Offline'}</span>`;
        },

        /** Empty state for lists */
        emptyState: (msg = 'No results found') =>
            `<div class="state-box ty-state-center">
         <span class="material-icons" aria-hidden="true">search_off</span>
         <div>${_escHtml(msg)}</div>
       </div>`,

        /** Loading spinner */
        spinner: () =>
            `<div class="ty-state-center"><span class="ty-spinner" role="status" aria-label="Loading"></span></div>`,

        /** Agent message bubble */
        agentMessage: (text, role = 'assistant') => {
            const isUser = role === 'user';
            return `
        <div class="ty-card-row" style="margin-bottom:12px;">
          <div class="panel" style="width:100%;">
            <div class="ty-card-meta" style="margin-bottom:4px;">${isUser ? 'You' : 'TaarYa'}</div>
            <div class="ty-card-sub">${_escHtml(text)}</div>
          </div>
        </div>`;
        },

        /**
         * Full star results table with scrollable container + export buttons.
         * Replaces the old truncated resultTable.
         * @param {Array} stars
         * @param {number} maxRows - rows shown initially before "Show all" (used in agent context only)
         */
        resultTable: (stars = [], maxRows = 25) => {
            if (!stars.length) return '';

            // Generate a unique id so multiple tables on one page don't collide
            const uid = 'tbl-' + Math.random().toString(36).slice(2, 7);

            const rowsHTML = stars.map((s) => `
                <tr class="star-row">
                  <td class="ty-card-id">${_escHtml(s.source_id || '-')}</td>
                  <td class="col-num">${s.ra?.toFixed(5) ?? '-'}</td>
                  <td class="col-num">${s.dec?.toFixed(5) ?? '-'}</td>
                  <td class="col-num">${s.phot_g_mean_mag?.toFixed(2) ?? '-'}</td>
                  <td class="col-num">${s.parallax?.toFixed(3) ?? '-'}</td>
                  <td class="col-num">${s.pmra?.toFixed(2) ?? '-'}</td>
                  <td class="col-num">${s.pmdec?.toFixed(2) ?? '-'}</td>
                </tr>`).join('');

            window._taarya_export = window._taarya_export || {};
            window._taarya_export[uid] = stars;

            return `
        <div style="margin-top:12px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;flex-wrap:wrap;gap:8px;">
            <span class="ty-card-meta mono">
              ${stars.length} star${stars.length !== 1 ? 's' : ''}
            </span>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn btn-secondary" onclick="window._taarya_export_csv('${uid}')">
                <span class="material-icons" aria-hidden="true">download</span><span>CSV</span>
              </button>
              <button type="button" class="btn btn-secondary" onclick="window._taarya_export_json('${uid}')">
                <span class="material-icons" aria-hidden="true">data_object</span><span>JSON</span>
              </button>
            </div>
          </div>

          <div class="report-table-wrap" style="max-height:480px;">
            <table id="${uid}" class="report-table">
              <thead>
                <tr>
                  <th>Source ID</th>
                  <th class="col-num">RA deg</th>
                  <th class="col-num">Dec deg</th>
                  <th class="col-num">G mag</th>
                  <th class="col-num">Parallax mas</th>
                  <th class="col-num">pmRA</th>
                  <th class="col-num">pmDec</th>
                </tr>
              </thead>
              <tbody>${rowsHTML}</tbody>
            </table>
          </div>
        </div>`;
        },
    };

    /* ── Export handlers (global, called from inline onclick) ── */
    window._taarya_export_csv = function(uid) {
        const stars = (window._taarya_export || {})[uid];
        if (stars) exportCSV(stars);
    };
    window._taarya_export_json = function(uid) {
        const stars = (window._taarya_export || {})[uid];
        if (stars) exportJSON(stars);
    };

    /* ── Navigation helper ──────────────────────────────────── */
    function goToStar(sourceId) {
        window.location.href = `/static/stellar_detail.html?id=${encodeURIComponent(sourceId)}`;
    }

    /* ── Error boundary ────────────────────────────────────── */
    function withErrorBoundary(promise, { fallbackMsg, onError, containerSelector } = {}) {
        const container = containerSelector ? document.querySelector(containerSelector) : null;
        if (container) {
            container.innerHTML = render.spinner();
        }
        return promise
            .catch(err => {
                const msg = err?.message || String(err);
                console.error('[TaarYa API error]', msg, err);
                if (container) {
                    container.innerHTML = `
                        <div class="state-box ty-state-center" data-state="error">
                            <span class="material-icons" aria-hidden="true">error_outline</span>
                            <div><strong>Request failed</strong></div>
                            <div class="ty-card-meta">${_escHtml(fallbackMsg || msg)}</div>
                            <div><button type="button" class="btn btn-secondary" onclick="TaarYa.retryLast(this)">Retry</button></div>
                        </div>`;
                }
                if (onError) onError(err);
                return null;
            });
    }

    function _escHtml(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    /* ── Retry with exponential backoff ────────────────────── */
    async function withRetry(fn, { retries = 3, baseDelayMs = 800, onRetry } = {}) {
        let lastError;
        for (let attempt = 0; attempt <= retries; attempt++) {
            try {
                return await fn();
            } catch (err) {
                lastError = err;
                const isRetryable = err?.message?.match(/network|timeout|ECONNREFUSED|50[0-4]/i)
                    || (err?.status >= 500 && err?.status < 600);
                if (attempt < retries && isRetryable) {
                    const delay = baseDelayMs * Math.pow(2, attempt);
                    if (onRetry) onRetry({ attempt: attempt + 1, delay, error: err?.message });
                    await new Promise(r => setTimeout(r, delay));
                } else {
                    throw err;
                }
            }
        }
        throw lastError;
    }

    /* ── Timeout wrapper ───────────────────────────────────── */
    function withTimeout(promise, ms = 15000) {
        return Promise.race([
            promise,
            new Promise((_, reject) =>
                setTimeout(() => reject(Object.assign(new Error(`Request timed out after ${ms}ms`), { code: 'TIMEOUT' })), ms)
            ),
        ]);
    }

    /* ── Toast notification system ─────────────────────────── */
    const _toasts = [];
    let _toastZ = 9000;

    function _removeToast(id) {
        const el = document.getElementById('ty-toast-' + id);
        if (el) el.remove();
        const idx = _toasts.findIndex(t => t.id === id);
        if (idx >= 0) _toasts.splice(idx, 1);
    }

    function toast(message, { type = 'info', duration = 4000, title } = {}) {
        const id = Date.now() + Math.random();
        const icons = { success: 'check_circle', error: 'error', warning: 'warning', info: 'info' };
        const icon = icons[type] || icons.info;

        let container = document.getElementById('ty-toast-container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'ty-toast-container';
            container.className = 'ty-toast-container';
            document.body.appendChild(container);
        }

        const el = document.createElement('div');
        el.id = 'ty-toast-' + id;
        el.className = 'ty-toast';
        el.dataset.type = type;

        const iconEl = document.createElement('span');
        iconEl.className = 'material-icons';
        iconEl.setAttribute('aria-hidden', 'true');
        iconEl.textContent = icon;

        const body = document.createElement('div');
        if (title) {
            const titleEl = document.createElement('div');
            titleEl.style.fontWeight = '600';
            titleEl.textContent = title;
            body.appendChild(titleEl);
        }
        const msgEl = document.createElement('div');
        msgEl.textContent = String(message);
        body.appendChild(msgEl);

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'ty-toast-close';
        closeBtn.setAttribute('aria-label', 'Dismiss notification');
        closeBtn.textContent = '×';
        closeBtn.addEventListener('click', () => _removeToast(id));

        el.append(iconEl, body, closeBtn);
        container.appendChild(el);

        if (duration > 0) {
            setTimeout(() => _removeToast(id), duration);
        }

        _toasts.push({ id, el });
        return id;
    }

    /* ── Loading skeleton rows ─────────────────────────────── */
    function skeletonRows(n = 3, { height = 48, gap = 8 } = {}) {
        return Array.from({ length: n }, () => `
            <div class="panel" style="height:${height}px;margin-bottom:${gap}px;"></div>`).join('');
    }

    /* ── Retry last failed request ────────────────────────── */
    const _lastRetry = { fn: null, args: null };
    global.TaarYa = global.TaarYa || {};
    global.TaarYa.retryLast = function(btn) {
        if (_lastRetry.fn) {
            const container = btn?.closest('[data-retry-container]') || document.activeElement?.closest('.panel') || document.body;
            if (container) container.innerHTML = render.spinner();
            _lastRetry.fn(...(_lastRetry.args || [])).catch(console.error);
        }
    };
    global.TaarYa.dismissToast = function(id) {
        const el = document.getElementById('ty-toast-' + id);
        if (el) { el.style.opacity = '0'; el.style.transform = 'translateX(20px)'; el.style.transition = 'opacity .3s, transform .3s'; setTimeout(() => _removeToast(id), 300); }
    };

    /* ── Patch api methods with global error + retry ─────── */
    const _rawApi = { ...api };
    function _wrap(method) {
        return function(...args) {
            _lastRetry.fn = _rawApi[method];
            _lastRetry.args = args;
            return withErrorBoundary(
                withRetry(withTimeout(_rawApi[method](...args), 15000)),
                { fallbackMsg: 'API request failed. Check back-end status and retry.' }
            );
        };
    }
    for (const m of ['stats', 'regions', 'spaceVolume', 'mlClusters', 'discovery',
                       'ingestionStatus', 'coneSearch', 'lookupStar', 'getStarPhysics',
                       'papersByStar', 'hybridSearch', 'coneWithContext']) {
        api[m] = _wrap(m);
    }

    /* ── Expose helpers globally ──────────────────────────── */
    global.TaarYa = {
        ...global.TaarYa,
        api: _rawApi,
        render: { ...render,
            skeleton: skeletonRows,
            toast,
            errorBoundary: withErrorBoundary,
            withRetry,
            withTimeout,
        },
        goToStar,
        exportCSV,
        exportJSON,
        toast,
        dismissToast: (id) => _removeToast(id),
    };

    /* ── CSS keyframes ────────────────────────────────────── */
    const _style = document.createElement('style');
    _style.textContent = `
        @keyframes ty-spin { to { transform: rotate(360deg); } }
        @keyframes ty-toast-in { from { opacity:0; transform:translateX(20px); } to { opacity:1; transform:translateX(0); } }
        @keyframes ty-skeleton {
            0% { background-position:200% 0; }
            100% { background-position:-200% 0; }
        }
    `;
    document.head.appendChild(_style);

})(window);
