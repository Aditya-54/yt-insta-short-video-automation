/* AI Shorts Engine — Multi-Page Dashboard */

let currentMode = 'ai';
let currentPage = 'dashboard';
let eventSource = null;
let analyticsChart = null;
let isPaused = false;
let shuffleEnabled = true;

// ── Initialization ──

document.addEventListener('DOMContentLoaded', () => {
    const hash = window.location.hash.replace('#', '') || 'dashboard';
    navigateTo(hash, false);
    connectSSE();
    loadVideos();
    loadQueue();
    loadLogs();
    loadSettings();
    initChart();
    loadBgPreviews();
    setInterval(updateTimers, 1000);
});

// ── Page Navigation ──

function navigateTo(page, pushState = true) {
    const valid = ['dashboard', 'generate', 'agents'];
    if (!valid.includes(page)) page = 'dashboard';

    currentPage = page;

    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

    const target = document.getElementById('page-' + page);
    if (target) target.classList.add('active');

    const navItem = document.querySelector(`.nav-item[data-page="${page}"]`);
    if (navItem) navItem.classList.add('active');

    if (pushState) window.location.hash = page;

    if (page === 'dashboard') { loadVideos(); loadQueue(); loadSettings(); }
    if (page === 'agents') { loadLogs(); loadQueue(); }
}

window.addEventListener('hashchange', () => {
    navigateTo(window.location.hash.replace('#', ''));
});

// ── SSE Real-time Connection ──

function connectSSE() {
    if (eventSource) eventSource.close();
    eventSource = new EventSource('/api/events');

    eventSource.onmessage = (event) => {
        try {
            const payload = JSON.parse(event.data);
            if (payload.type === 'state') updateSystemState(payload.data);
        } catch (e) {
            console.error('SSE parse error:', e);
        }
    };

    eventSource.onopen = () => updateStatus('active', 'Connected');
    eventSource.onerror = () => {
        updateStatus('error', 'Disconnected');
        setTimeout(connectSSE, 5000);
    };
}

function updateSystemState(state) {
    isPaused = state.is_paused;
    updateStatus(
        state.is_paused ? 'paused' : 'active',
        state.is_paused ? 'Paused' : (state.is_running ? 'Running' : 'Active')
    );

    document.getElementById('pauseBtn').textContent = state.is_paused ? 'Resume' : 'Pause';

    if (state.agents) updateAgentGrid(state.agents);
    if (state.queue) updateQueueDisplay(state.queue);
    if (state.next_shuffle) window._nextShuffle = new Date(state.next_shuffle);
    if (state.next_strategy_update) window._nextStrategy = new Date(state.next_strategy_update);
    if (state.uptime_seconds) window._uptime = state.uptime_seconds;
}

function updateStatus(type, text) {
    const el = document.getElementById('systemStatus');
    el.querySelector('.status-dot').className = 'status-dot ' + type;
    el.querySelector('.status-text').textContent = text;
}

// ── Agent Grid ──

function updateAgentGrid(agents) {
    const grid = document.getElementById('agentGrid');
    if (!grid) return;

    const names = {
        'script_agent': 'Script',
        'hook_agent': 'Hook',
        'voice_agent': 'Voice',
        'caption_agent': 'Caption',
        'background_agent': 'Background',
        'composer_agent': 'Composer',
        'upload_agent': 'Upload',
        'analytics_agent': 'Analytics',
        'strategy_agent': 'Strategy',
        'research_agent': 'Research'
    };

    let html = '';
    for (const [key, data] of Object.entries(agents)) {
        const name = names[key] || key;
        const dur = data.last_run_duration > 0 ? `${data.last_run_duration}s` : '-';
        html += `
            <div class="agent-card" data-status="${data.status}">
                <div class="agent-name">${name}</div>
                <div class="agent-status">${data.status}</div>
                <div class="agent-time">${dur}</div>
            </div>
        `;
    }
    grid.innerHTML = html;
}

// ── Timers ──

function updateTimers() {
    if (window._nextShuffle) {
        const el = document.getElementById('shuffleTimer');
        if (el) el.textContent = formatCountdown(window._nextShuffle);
    }
    if (window._nextStrategy) {
        const el = document.getElementById('strategyTimer');
        if (el) el.textContent = formatCountdown(window._nextStrategy);
    }
    if (window._uptime !== undefined) {
        window._uptime += 1;
        const el = document.getElementById('uptimeTimer');
        if (el) el.textContent = formatDuration(window._uptime);
    }
}

function formatCountdown(target) {
    return formatDuration(Math.max(0, (target - new Date()) / 1000));
}

function formatDuration(seconds) {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

// ── Mode Selection ──

function setMode(mode) {
    currentMode = mode;
    document.querySelectorAll('.mode-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
    });

    const label = document.getElementById('inputLabel');
    const input = document.getElementById('generateInput');
    const aiOpts = document.getElementById('aiOptions');
    const aiOpts2 = document.getElementById('aiOptions2');
    const hint = document.getElementById('modeHint');
    const previewCol = document.getElementById('bgPreviewCol');

    if (mode === 'clip') {
        label.textContent = 'YouTube URL';
        input.placeholder = 'https://youtube.com/watch?v=...';
        aiOpts.style.display = 'none';
        aiOpts2.style.display = 'none';
        hint.textContent = 'Paste a YouTube URL — AI will find the best 30-40s hook and create a short';
        hint.style.borderLeftColor = 'var(--success)';
        if (previewCol) previewCol.style.display = 'none';
    } else {
        label.textContent = 'Topic';
        input.placeholder = 'Enter a topic for AI-generated short...';
        aiOpts.style.display = 'grid';
        aiOpts2.style.display = 'grid';
        hint.textContent = 'Generate a short from a topic using AI script, voice, and captions';
        hint.style.borderLeftColor = 'var(--accent)';
        if (previewCol) previewCol.style.display = 'block';
    }
}

// ── Generate ──

async function generate() {
    const input = document.getElementById('generateInput').value.trim();
    if (!input) return;

    const btn = document.getElementById('generateBtn');
    const progress = document.getElementById('progressBar');
    const status = document.getElementById('generateStatus');

    btn.disabled = true;
    btn.textContent = 'Generating...';
    progress.style.display = 'block';
    document.getElementById('progressFill').style.width = '30%';
    status.textContent = 'Pipeline started...';

    try {
        const body = {
            input: input,
            mode: currentMode,
            niche: document.getElementById('nicheSelect')?.value || '',
            background_template: document.getElementById('bgSelect')?.value || '',
            duration_seconds: parseInt(document.getElementById('durationSelect')?.value || '60'),
            add_captions: document.getElementById('captionToggle')?.value !== 'false',
        };

        const res = await fetch('/api/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });

        const data = await res.json();

        if (res.ok && data.status !== 'error') {
            document.getElementById('progressFill').style.width = '100%';
            const msg = data.status === 'queued' ? `Queued (priority) — ${data.mode}` : `Started: ${data.run_id || 'processing'}`;
            status.textContent = msg;
            addLog('info', 'system', data.status === 'queued' ? `Queued: ${data.mode}` : `Pipeline ${data.mode} started: ${data.run_id}`);
            loadQueue();
            setTimeout(loadVideos, 5000);
            setTimeout(loadVideos, 15000);
            setTimeout(loadVideos, 60000);
        } else {
            status.textContent = `Error: ${data.message || data.detail || 'Unknown error'}`;
            addLog('failed', 'system', data.detail || 'Generation failed');
        }
    } catch (e) {
        status.textContent = `Error: ${e.message}`;
    } finally {
        setTimeout(() => {
            btn.disabled = false;
            btn.textContent = 'Generate Short';
            progress.style.display = 'none';
            document.getElementById('progressFill').style.width = '0%';
        }, 3000);
    }
}

// ── Background Video Previews ──

async function loadBgPreviews() {
    const grid = document.getElementById('bgPreviewGrid');
    if (!grid) return;

    try {
        const res = await fetch('/api/backgrounds');
        const data = await res.json();

        if (!data.backgrounds || !data.backgrounds.length) {
            grid.innerHTML = '<div class="empty-state">No background videos found</div>';
            return;
        }

        grid.innerHTML = data.backgrounds.map(bg => `
            <div class="bg-preview-card" data-bg="${bg.id}" onclick="selectBgPreview('${bg.id}')">
                <video class="bg-preview-video" src="/api/backgrounds/${bg.filename}" 
                       muted loop preload="metadata"
                       onmouseenter="this.play()" onmouseleave="this.pause();this.currentTime=0;">
                </video>
                <div class="bg-preview-info">
                    <span class="bg-preview-name">${bg.name}</span>
                    <span class="bg-preview-badge">Example</span>
                </div>
            </div>
        `).join('');
    } catch (e) {
        grid.innerHTML = '<div class="empty-state">Could not load previews</div>';
    }
}

function selectBgPreview(id) {
    document.querySelectorAll('.bg-preview-card').forEach(c => c.classList.remove('selected'));
    const card = document.querySelector(`.bg-preview-card[data-bg="${id}"]`);
    if (card) card.classList.add('selected');

    const select = document.getElementById('bgSelect');
    if (select) {
        for (const opt of select.options) {
            if (opt.value === id) { select.value = id; return; }
        }
    }
}

function highlightBgPreview() {
    const val = document.getElementById('bgSelect')?.value || '';
    document.querySelectorAll('.bg-preview-card').forEach(c => {
        c.classList.toggle('selected', c.dataset.bg === val);
    });
}

// ── Queue ──

async function loadQueue() {
    try {
        const res = await fetch('/api/queue');
        const data = await res.json();
        updateQueueDisplay(data.queue || []);
    } catch (e) {
        console.error('Failed to load queue:', e);
    }
}

function updateQueueDisplay(queue) {
    const list = document.getElementById('queueList');
    const compact = document.getElementById('queueCompact');
    const render = (items) => {
        if (!items || !items.length) {
            return '<div class="empty-state">Queue empty</div>';
        }
        return items.map((q, i) => {
            const title = q.title || q.topic || q.source_url?.slice(0, 40) || 'Untitled';
            const isUser = q.priority >= 100;
            const isProc = q.status === 'processing';
            return `
                <div class="queue-item ${isProc ? 'processing' : ''}">
                    <span class="queue-pos">${i + 1}</span>
                    <span class="queue-mode ${q.mode}">${q.mode}</span>
                    <span class="queue-title">${escapeHtml(title)}</span>
                    ${isUser ? '<span class="queue-badge user">User</span>' : '<span class="queue-badge auto">Auto</span>'}
                    <span class="queue-status ${q.status}">${q.status}</span>
                </div>
            `;
        }).join('');
    };
    if (list) list.innerHTML = render(queue);
    if (compact) compact.innerHTML = render(queue);
}

// ── Videos ──

async function loadVideos() {
    try {
        const res = await fetch('/api/videos?limit=5');
        const data = await res.json();
        const list = document.getElementById('videoList');
        const count = document.getElementById('videoCount');

        if (count) count.textContent = data.videos.length;

        if (!list) return;
        if (!data.videos.length) {
            list.innerHTML = '<div class="empty-state">No videos yet — go to Generate to create one</div>';
            return;
        }

        list.innerHTML = data.videos.map(v => {
            const fname = (v.output_path || '').split(/[\\/]/).pop();
            const downloadBtn = fname
                ? `<a href="/download/${fname}" class="btn btn-xs" target="_blank" title="Download">DL</a>`
                : '';
            return `
                <div class="video-item">
                    <div class="video-info">
                        <div class="video-title">${escapeHtml(v.title || 'Untitled')}</div>
                        <div class="video-meta">
                            ${v.mode} · ${v.niche || '-'} · ${new Date(v.created_at).toLocaleString()}
                        </div>
                    </div>
                    <div class="video-actions">
                        ${downloadBtn}
                        <span class="video-status ${v.status}">${v.status}</span>
                    </div>
                </div>
            `;
        }).join('');
    } catch (e) {
        console.error('Failed to load videos:', e);
    }
}

// ── Logs ──

async function loadLogs() {
    try {
        const res = await fetch('/api/logs?limit=100');
        const data = await res.json();
        const container = document.getElementById('logsContainer');
        if (!container || !data.logs.length) return;

        container.innerHTML = data.logs.reverse().map(log => {
            const time = new Date(log.created_at).toLocaleTimeString();
            return `<div class="log-entry log-${log.status}">
                <span class="log-time">${time}</span>
                <span class="log-agent">[${log.agent_name}]</span>
                ${escapeHtml(log.message)}
            </div>`;
        }).join('');

        container.scrollTop = container.scrollHeight;
    } catch (e) {
        console.error('Failed to load logs:', e);
    }
}

function addLog(status, agent, message) {
    const container = document.getElementById('logsContainer');
    if (!container) return;
    const time = new Date().toLocaleTimeString();
    const entry = document.createElement('div');
    entry.className = `log-entry log-${status}`;
    entry.innerHTML = `<span class="log-time">${time}</span><span class="log-agent">[${agent}]</span>${escapeHtml(message)}`;
    container.appendChild(entry);
    container.scrollTop = container.scrollHeight;
}

function clearLogs() {
    const c = document.getElementById('logsContainer');
    if (c) c.innerHTML = '<div class="log-entry log-info">Logs cleared</div>';
}

// ── Settings ──

async function loadSettings() {
    try {
        const res = await fetch('/api/settings');
        const data = await res.json();
        const display = document.getElementById('settingsDisplay');
        if (!display) return;

        const show = ['niche', 'hook_style', 'caption_style', 'background_template',
                       'script_target_words', 'hook_max_words', 'shuffle_enabled', 'system_paused'];

        display.innerHTML = show
            .filter(k => data.settings[k] !== undefined)
            .map(k => `
                <div class="setting-item">
                    <div class="setting-key">${k.replace(/_/g, ' ')}</div>
                    <div class="setting-value">${escapeHtml(data.settings[k])}</div>
                </div>
            `).join('');

        shuffleEnabled = data.settings.shuffle_enabled !== 'false';
        const toggle = document.getElementById('shuffleToggle');
        if (toggle) {
            toggle.textContent = shuffleEnabled ? 'Disable Shuffle' : 'Enable Shuffle';
            toggle.classList.toggle('active', !shuffleEnabled);
        }
    } catch (e) {
        console.error('Failed to load settings:', e);
    }
}

// ── Instructions ──

async function instruction(action, value) {
    if (value === null) return;
    try {
        const res = await fetch('/api/instruction', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action, value: value || '' })
        });
        const data = await res.json();
        addLog(data.status === 'ok' ? 'success' : 'failed', 'instruction', `${action}: ${value || 'done'}`);
        loadSettings();
    } catch (e) {
        addLog('failed', 'instruction', e.message);
    }
}

function togglePause() { instruction(isPaused ? 'resume' : 'pause', ''); }
function toggleShuffle() { instruction(shuffleEnabled ? 'disable_shuffle' : 'enable_shuffle', ''); }
async function forceAction(action) { await instruction(action, ''); }

// ── Analytics Chart ──

function initChart() {
    const el = document.getElementById('analyticsChart');
    if (!el) return;

    analyticsChart = new Chart(el.getContext('2d'), {
        type: 'bar',
        data: {
            labels: [],
            datasets: [{
                label: 'Views',
                data: [],
                backgroundColor: 'rgba(108, 92, 231, 0.6)',
                borderColor: '#6c5ce7',
                borderWidth: 1,
                borderRadius: 4,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { labels: { color: '#9898b0', font: { size: 11 } } }
            },
            scales: {
                x: { ticks: { color: '#5a5a78', font: { size: 10 } }, grid: { color: 'rgba(42,42,69,0.5)' } },
                y: { ticks: { color: '#5a5a78', font: { size: 10 } }, grid: { color: 'rgba(42,42,69,0.5)' } }
            }
        }
    });

    loadAnalytics();
    setInterval(loadAnalytics, 60000);
}

async function loadAnalytics() {
    try {
        const res = await fetch('/api/analytics?hours=168');
        const data = await res.json();
        if (!analyticsChart || !data.analytics.length) return;

        analyticsChart.data.labels = data.analytics.map(a => (a.title || 'Video').substring(0, 15)).reverse().slice(-10);
        analyticsChart.data.datasets[0].data = data.analytics.map(a => a.views).reverse().slice(-10);
        analyticsChart.update();
    } catch (e) {
        console.error('Failed to load analytics:', e);
    }
}

// ── Utilities ──

function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

setInterval(loadLogs, 10000);
setInterval(loadVideos, 30000);
setInterval(loadQueue, 5000);
setInterval(loadSettings, 30000);
