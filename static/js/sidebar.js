(function () {
  'use strict';

  function ensureCommandPolyfill() {
    if (!('commandForElement' in HTMLButtonElement.prototype)) {
      import('https://esm.run/invokers-polyfill').catch(() => {
        document.addEventListener('click', (event) => {
          const btn = event.target.closest('button[commandfor][command]');
          if (!btn) return;
          const target = document.getElementById(btn.getAttribute('commandfor'));
          if (!target) return;
          const cmd = btn.getAttribute('command');
          if (cmd === 'show-modal' && typeof target.showModal === 'function') target.showModal();
          else if (cmd === 'close' && typeof target.close === 'function') target.close();
        });
      });
    }
  }

  function timeAgo(date) {
    const seconds = Math.floor((new Date() - date) / 1000);
    const intervals = [
      { label: 'y', seconds: 31536000 },
      { label: 'mo', seconds: 2592000 },
      { label: 'd', seconds: 86400 },
      { label: 'h', seconds: 3600 },
      { label: 'm', seconds: 60 },
    ];
    for (const i of intervals) {
      const interval = Math.floor(seconds / i.seconds);
      if (interval >= 1) return interval + i.label;
    }
    return 'now';
  }

  async function loadSessions() {
    const list = document.getElementById('session-list');
    if (!list) return;
    try {
      const res = await fetch('/api/sessions');
      if (!res.ok) throw new Error(`Sessions unavailable (${res.status})`);
      const sessions = await res.json();
      list.replaceChildren();
      for (const s of sessions) {
        const item = document.createElement('div');
        item.className = 'session-item';

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 's-delete';
        delBtn.dataset.id = s.id;
        delBtn.setAttribute('aria-label', 'Delete session');
        delBtn.textContent = '×';
        delBtn.addEventListener('click', async (e) => {
          e.stopPropagation();
          await fetch(`/api/sessions/${encodeURIComponent(s.id)}`, { method: 'DELETE' });
          loadSessions();
        });

        const title = document.createElement('span');
        title.className = 's-title';
        title.textContent = s.title || 'New conversation';

        const time = document.createElement('span');
        time.className = 's-time';
        time.textContent = timeAgo(new Date(s.updated_at));

        item.append(title, time, delBtn);
        item.addEventListener('click', () => {
          window.location.href = '/static/chat.html?session=' + encodeURIComponent(s.id);
        });
        list.appendChild(item);
      }
    } catch (e) {
      console.error('Failed to load sessions:', e);
    }
  }

  let projects = [];
  let activeProjectId = localStorage.getItem('taarya.activeProjectId');

  function setEmptyMessage(list, className, text) {
    const el = document.createElement('span');
    el.className = className;
    el.textContent = text;
    list.replaceChildren(el);
  }

  function selectProject(projectId) {
    activeProjectId = projectId;
    if (projectId) localStorage.setItem('taarya.activeProjectId', projectId);
    else localStorage.removeItem('taarya.activeProjectId');
    document.querySelectorAll('.project-row').forEach((row) => {
      row.setAttribute('aria-current', String(row.dataset.projectId === projectId));
    });
    const activeName = document.getElementById('active-project-name');
    if (activeName) {
      activeName.textContent = projects.find((p) => p.id === projectId)?.name || 'No project selected';
    }
    window.dispatchEvent(new CustomEvent('taarya:project-selected', { detail: { projectId } }));
    loadProjectItems(projectId);
  }

  async function loadProjectItems(projectId) {
    const list = document.getElementById('project-items-list');
    if (!list) return;
    list.replaceChildren();
    if (!projectId) {
      setEmptyMessage(list, 'project-items-empty', 'Create or select a project');
      return;
    }
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(projectId)}/items`);
      if (!response.ok) throw new Error(`Saved items unavailable (${response.status})`);
      const items = await response.json();
      if (!items.length) {
        setEmptyMessage(list, 'project-items-empty', 'Pinned sources and saved searches appear here');
        return;
      }
      const rows = items.map((item) => {
        const row = document.createElement('div');
        row.className = 'project-item-row';
        row.dataset.itemId = item.id;

        const icon = document.createElement('span');
        icon.className = 'material-icons';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = ({ star: 'star', paper: 'article', search: 'search', region: 'place' })[item.item_type] || 'bookmark';

        const title = document.createElement('span');
        title.className = 'project-item-title';
        title.textContent = item.title;

        const unpinBtn = document.createElement('button');
        unpinBtn.className = 'project-item-unpin-btn';
        unpinBtn.type = 'button';
        unpinBtn.title = 'Unpin item';
        unpinBtn.setAttribute('aria-label', `Unpin ${item.title}`);
        const unpinIcon = document.createElement('span');
        unpinIcon.className = 'material-icons';
        unpinIcon.setAttribute('aria-hidden', 'true');
        unpinIcon.textContent = 'close';
        unpinBtn.append(unpinIcon);

        unpinBtn.addEventListener('click', async (e) => {
          e.stopPropagation();
          unpinBtn.disabled = true;
          try {
            const delRes = await fetch(`/api/projects/${encodeURIComponent(projectId)}/items/${encodeURIComponent(item.id)}`, {
              method: 'DELETE',
            });
            if (!delRes.ok) throw new Error(`Unpin failed (${delRes.status})`);
            row.remove();
            if (!list.querySelectorAll('.project-item-row').length) {
              setEmptyMessage(list, 'project-items-empty', 'Pinned sources and saved searches appear here');
            }
          } catch (err) {
            console.error('[Projects] Could not unpin item:', err);
            unpinBtn.disabled = false;
          }
        });

        row.append(icon, title, unpinBtn);
        return row;
      });
      list.replaceChildren(...rows);
    } catch (error) {
      setEmptyMessage(list, 'project-items-empty', 'Could not load saved items');
      console.error('[Projects] Items failed to load:', error);
    }
  }
  window.TaarYaProjectsRefresh = () => loadProjectItems(activeProjectId);

  async function loadProjects() {
    const list = document.getElementById('project-list');
    if (!list) return;
    try {
      const response = await fetch('/api/projects');
      if (!response.ok) throw new Error(`Projects unavailable (${response.status})`);
      projects = await response.json();
      list.replaceChildren();
      const browserCount = document.getElementById('project-browser-count');
      if (browserCount) browserCount.textContent = String(projects.length);
      const mobileSelect = document.getElementById('mobile-project-select');
      if (mobileSelect) mobileSelect.replaceChildren();
      if (!projects.length) {
        setEmptyMessage(list, 'project-list-empty', 'Create a project to collect chats, searches, and sources.');
        if (mobileSelect) mobileSelect.add(new Option('No project', ''));
        selectProject(null);
        return;
      }
      const requestedProject = new URLSearchParams(window.location.search).get('project');
      if (requestedProject && projects.some((project) => project.id === requestedProject)) {
        activeProjectId = requestedProject;
      } else if (!projects.some((project) => project.id === activeProjectId)) {
        activeProjectId = projects[0].id;
      }
      const rows = projects.map((project) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'project-row';
        row.dataset.projectId = project.id;
        row.setAttribute('aria-current', String(project.id === activeProjectId));
        const icon = document.createElement('span');
        icon.className = 'material-icons';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = 'folder';
        const name = document.createElement('span');
        name.className = 'project-row-name';
        name.textContent = project.name;
        const count = document.createElement('span');
        count.className = 'project-row-count';
        count.textContent = project.session_count || '0';
        row.append(icon, name, count);
        row.addEventListener('click', () => selectProject(project.id));
        if (mobileSelect) mobileSelect.add(new Option(project.name, project.id));
        return row;
      });
      list.replaceChildren(...rows);
      if (mobileSelect) mobileSelect.value = activeProjectId;
      const activeName = document.getElementById('active-project-name');
      if (activeName) {
        activeName.textContent = projects.find((project) => project.id === activeProjectId)?.name || 'Research workspace';
      }
      localStorage.setItem('taarya.activeProjectId', activeProjectId);
      loadProjectItems(activeProjectId);
      window.dispatchEvent(new CustomEvent('taarya:projects-ready', { detail: { projects, projectId: activeProjectId } }));
    } catch (error) {
      setEmptyMessage(list, 'project-list-empty', 'Projects unavailable.');
      console.error('[Projects] List failed to load:', error);
    }
  }

  ensureCommandPolyfill();
  const isChatPage = window.location.pathname.endsWith('/chat.html') || window.location.pathname === '/';

  fetch('/static/partials/sidebar.html')
    .then((r) => r.text())
    .then(async (html) => {
      const mount = document.getElementById('sidebar-mount');
      if (!mount) return;
      const doc = new DOMParser().parseFromString(html, 'text/html');
      mount.replaceChildren(...doc.body.childNodes);

      document.querySelectorAll('.sidebar-nav a, .sidebar-footer a').forEach((a) => {
        const href = a.getAttribute('href') || '';
        const target = href.replace('/static', '');
        const active = window.location.pathname.endsWith(target);
        a.classList.toggle('active', active);
        if (active) a.setAttribute('aria-current', 'page');
      });

      if (!isChatPage) loadSessions();
      const newSessionButton = document.getElementById('new-chat-btn');
      if (newSessionButton && !isChatPage) {
        newSessionButton.addEventListener('click', () => {
          window.location.href = '/static/chat.html?new=1';
        });
      }

      document.getElementById('mobile-project-select')?.addEventListener('change', (event) => {
        if (event.target.value) selectProject(event.target.value);
      });

      const dialog = document.getElementById('project-create-dialog');
      const form = document.getElementById('project-create-form');
      form?.addEventListener('submit', async (event) => {
        event.preventDefault();
        const errorEl = document.getElementById('project-create-error');
        const submit = document.getElementById('project-submit-btn');
        errorEl.hidden = true;
        submit.disabled = true;
        try {
          const response = await fetch('/api/projects', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              name: document.getElementById('project-name').value,
              description: document.getElementById('project-description').value,
            }),
          });
          const project = await response.json();
          if (!response.ok) throw new Error(project.detail || `Project creation failed (${response.status})`);
          form.reset();
          dialog?.close();
          activeProjectId = project.id;
          await loadProjects();
          selectProject(project.id);
          if (!isChatPage) window.location.href = `/static/chat.html?project=${encodeURIComponent(project.id)}`;
        } catch (error) {
          errorEl.textContent = error.message;
          errorEl.hidden = false;
        } finally {
          submit.disabled = false;
        }
      });

      await loadProjects();
      document.dispatchEvent(new Event('sidebar-ready'));
    });
})();
