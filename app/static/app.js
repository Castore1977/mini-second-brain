/**
 * Mini Second Brain - Obsidian & Linear Glass UI (Vanilla JS)
 * 100% Offline, Zero Dipendenze Esterne
 */

(function () {
  'use strict';

  // --- STATO DELL'APPLICAZIONE ---
  const state = {
    currentView: 'view-ingest',
    theme: localStorage.getItem('theme') || 'dark',
    notes: [],
    selectedNoteId: null,
    tags: [],
    chatHistory: [],
    graphData: { nodes: [], edges: [] },
    activeTagFilter: '',
    lastIngestedIds: [],
    searchDebounceTimer: null,
    llmName: 'LLM locale',
  };

  function getActiveLlmLabel() {
    return state.llmName || 'LLM locale';
  }

  function showToast(message, type = 'info', duration = 3500) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast-item toast-${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(6px)';
      setTimeout(() => toast.remove(), 220);
    }, duration);
  }

  // --- PARSER MARKDOWN SEMPLIFICATO INTEGRATO (Offline) ---
  function parseMarkdown(md) {
    if (!md) return '';
    let html = md
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');

    // Intestazioni
    html = html.replace(/^### (.*$)/gim, '<h3>$1</h3>');
    html = html.replace(/^## (.*$)/gim, '<h2>$1</h2>');
    html = html.replace(/^# (.*$)/gim, '<h1>$1</h1>');

    // Grassetto e corsivo
    html = html.replace(/\*\*\*(.*?)\*\*\*/gim, '<strong><em>$1</em></strong>');
    html = html.replace(/\*\*(.*?)\*\*/gim, '<strong>$1</strong>');
    html = html.replace(/\*(.*?)\*/gim, '<em>$1</em>');

    // Code blocks & inline code
    html = html.replace(/```([\s\S]*?)```/gim, '<pre><code>$1</code></pre>');
    html = html.replace(/`([^`]+)`/gim, '<code>$1</code>');

    // Liste puntate
    html = html.replace(/^\s*[-*]\s+(.*)$/gim, '<li>$1</li>');
    html = html.replace(/(<li>[\s\S]*?<\/li>)/gim, '<ul>$1</ul>');
    // Fix liste innestate multiple ul
    html = html.replace(/<\/ul>\s*<ul>/gim, '');

    // Paragrafi
    html = html.split('\n\n').map(p => {
      p = p.trim();
      if (!p) return '';
      if (p.startsWith('<h') || p.startsWith('<pre') || p.startsWith('<ul>') || p.startsWith('<li>')) {
        return p;
      }
      return `<p>${p.replace(/\n/g, '<br>')}</p>`;
    }).join('\n');

    return html;
  }

  // --- GESTIONE TEMA DARK / LIGHT & MENU OPZIONI ---
  function initTheme() {
    document.documentElement.setAttribute('data-theme', state.theme);
    const themeBtn = document.getElementById('theme-toggle');
    const themeLabel = document.getElementById('theme-toggle-label');
    const optionsToggle = document.getElementById('btn-options-toggle');
    const optionsMenu = document.getElementById('options-menu');
    const btnDelAllOptions = document.getElementById('btn-delete-all-options');

    function syncThemeLabel() {
      if (themeLabel) {
        themeLabel.textContent = state.theme === 'dark' ? 'Passa a Tema Chiaro' : 'Passa a Tema Scuro';
      }
    }
    syncThemeLabel();

    if (optionsToggle && optionsMenu) {
      optionsToggle.addEventListener('click', (e) => {
        e.stopPropagation();
        optionsMenu.classList.toggle('hidden');
      });
      document.addEventListener('click', (e) => {
        if (!optionsMenu.classList.contains('hidden') && !optionsMenu.contains(e.target) && e.target !== optionsToggle) {
          optionsMenu.classList.add('hidden');
        }
      });
    }

    if (themeBtn) {
      themeBtn.addEventListener('click', () => {
        state.theme = state.theme === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', state.theme);
        localStorage.setItem('theme', state.theme);
        syncThemeLabel();
        if (optionsMenu) optionsMenu.classList.add('hidden');
        if (state.currentView === 'view-graph') {
          drawGraph();
        }
      });
    }

    if (btnDelAllOptions) {
      btnDelAllOptions.addEventListener('click', () => {
        if (optionsMenu) optionsMenu.classList.add('hidden');
        deleteAllNotes();
      });
    }
  }

  // --- NAVIGAZIONE VISTE ---
  function initNavigation() {
    const navItems = document.querySelectorAll('.nav-item');
    const viewPanels = document.querySelectorAll('.view-panel');
    const breadcrumb = document.getElementById('header-breadcrumb');

    const viewTitles = {
      'view-ingest': '1. Inserisci Fonti & Coda Input',
      'view-vault': '2. Esplora Second Brain (Vault)',
      'view-graph': '3. Grafo della Conoscenza',
      'view-chat': '4. Chat RAG & Ricerca Semantica',
    };

    navItems.forEach(item => {
      item.addEventListener('click', () => {
        const targetView = item.dataset.view;
        switchView(targetView);
      });
    });

    window.switchView = function (viewId) {
      const prevView = state.currentView;
      if (prevView === 'view-vault' && viewId !== 'view-vault') {
        state.activeTagFilter = '';
      }
      state.currentView = viewId;
      navItems.forEach(btn => {
        btn.classList.toggle('active', btn.dataset.view === viewId);
      });
      viewPanels.forEach(panel => {
        panel.classList.toggle('active', panel.id === viewId);
      });
      if (breadcrumb) {
        breadcrumb.textContent = viewTitles[viewId] || 'Second Brain';
      }

      // Azioni on-view-switch
      if (viewId !== 'view-graph' && graphAnimFrame) {
        cancelAnimationFrame(graphAnimFrame);
        graphAnimFrame = null;
      }
      if (viewId === 'view-vault') {
        loadNotes();
      } else if (viewId === 'view-graph') {
        loadGraph();
      } else if (viewId === 'view-chat') {
        loadTagsForChat();
      }
    };
  }

  // --- STATUS & STATISTICHE SIDEBAR ---
  async function updateStatus() {
    try {
      const res = await fetch('/api/status');
      if (!res.ok) return;
      const data = await res.json();

      const counts = data.counts || {};
      document.getElementById('stat-notes').textContent = counts.notes ?? 0;
      document.getElementById('stat-chunks').textContent = counts.chunks ?? 0;
      document.getElementById('stat-tags').textContent = counts.tags ?? 0;
      document.getElementById('stat-links').textContent = counts.links ?? 0;

      const llm = data.llm || {};
      const modelLabel = llm.model || llm.mode || 'local-engine';
      state.llmName = llm.server_online ? `${modelLabel} (llama-server)` : `${modelLabel} (fallback locale)`;
      const dot = document.getElementById('llm-dot');
      const text = document.getElementById('llm-status-text');
      if (dot && text) {
        if (llm.status === 'online') {
          dot.className = 'pulse-dot online';
          text.textContent = `LLM: ${modelLabel}`;
          text.title = state.llmName;
        } else {
          dot.className = 'pulse-dot error';
          text.textContent = `LLM: ${llm.status || 'Offline'}`;
        }
      }
    } catch (e) {
      console.warn('Errore recupero status:', e);
    }
  }

  // --- VISTA 1: INGESTION ---
  function initIngestionView() {
    // 1. Dropzone Multi-File
    const dropzone = document.getElementById('file-dropzone');
    const fileInput = document.getElementById('file-input');
    const uploadStatus = document.getElementById('upload-status');

    if (dropzone && fileInput) {
      dropzone.addEventListener('click', () => fileInput.click());

      dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzone.classList.add('dragover');
      });

      dropzone.addEventListener('dragleave', () => {
        dropzone.classList.remove('dragover');
      });

      dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzone.classList.remove('dragover');
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          handleFileUpload(e.dataTransfer.files);
        }
      });

      fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length > 0) {
          handleFileUpload(fileInput.files);
        }
      });
    }

    let isUploading = false;

    async function handleFileUpload(fileList) {
      if (!fileList || fileList.length === 0) return;
      if (isUploading) {
        alert('Un caricamento è già in corso. Attendi il completamento prima di aggiungerne altri.');
        return;
      }
      isUploading = true;
      state.lastIngestedIds = [];
      const files = Array.from(fileList);
      const totalFiles = files.length; // x

      const progressContainer = document.getElementById('upload-progress-container');
      const counterBadge = document.getElementById('upload-counter-badge');
      const counterY = document.getElementById('upload-counter-y');
      const counterX = document.getElementById('upload-counter-x');
      const currentFilename = document.getElementById('upload-current-filename');
      const progressBar = document.getElementById('upload-progress-bar');
      const progressPct = document.getElementById('upload-progress-pct');
      const substatus = document.getElementById('upload-substatus');

      if (progressContainer) {
        progressContainer.classList.remove('hidden');
      }

      if (totalFiles > 1) {
        if (counterBadge) {
          counterBadge.classList.remove('hidden');
          counterBadge.style.display = 'inline-flex';
        }
        if (counterX) counterX.textContent = totalFiles;
        if (counterY) counterY.textContent = '1';
      } else {
        if (counterBadge) {
          counterBadge.classList.add('hidden');
          counterBadge.style.display = 'none';
        }
      }

      if (progressBar) progressBar.style.width = '0%';
      if (progressPct) progressPct.textContent = '0%';
      if (substatus) {
        substatus.textContent = totalFiles > 1 ? `Avvio importazione di ${totalFiles} file...` : 'Avvio importazione file...';
      }

      if (uploadStatus) {
        uploadStatus.classList.add('hidden');
        uploadStatus.className = 'status-box hidden';
        uploadStatus.innerHTML = '';
      }

      const results = [];
      let successCount = 0;
      let duplicateCount = 0;
      let errorCount = 0;

      for (let i = 0; i < totalFiles; i++) {
        const file = files[i];
        const currentIdx = i + 1; // y

        if (totalFiles > 1 && counterY) {
          counterY.textContent = currentIdx;
        }

        if (currentFilename) {
          currentFilename.textContent = file.name;
          currentFilename.title = file.name;
        }

        // Calcola percentuale dinamica per feedback immediato
        const startStepPct = Math.round((i / totalFiles) * 100);
        const intermediatePct = Math.min(98, Math.round(((i + 0.25) / totalFiles) * 100));
        if (progressBar) progressBar.style.width = `${Math.max(startStepPct, intermediatePct)}%`;
        if (progressPct) progressPct.textContent = `${Math.max(startStepPct, intermediatePct)}%`;
        if (substatus) {
          substatus.textContent = totalFiles > 1
            ? `[${currentIdx}/${totalFiles}] Elaborazione di "${file.name}" con ${getActiveLlmLabel()}...`
            : `Elaborazione di "${file.name}" con ${getActiveLlmLabel()}...`;
        }

        const formData = new FormData();
        formData.append('files', file);

        try {
          const res = await fetch('/api/ingest/upload', {
            method: 'POST',
            body: formData,
          });
          let data = {};
          try {
            data = await res.json();
          } catch (_) {
            data = {};
          }

          if (res.ok) {
            const fileRes = (data.results && data.results[0]) ? data.results[0] : data;
            if (fileRes.status === 'duplicate') {
              duplicateCount++;
              results.push({ name: file.name, status: 'duplicate' });
            } else if (fileRes.status === 'error' || fileRes.status === 'skipped') {
              errorCount++;
              const errMsg = fileRes.error || fileRes.reason || fileRes.detail || 'Errore sconosciuto durante l\'elaborazione.';
              results.push({ name: file.name, status: fileRes.status, error: errMsg });
            } else {
              successCount++;
              const newId = Number(fileRes.doc_id || fileRes.note_id || fileRes.id || 0);
              if (newId && !state.lastIngestedIds.includes(newId)) {
                state.lastIngestedIds.unshift(newId);
              }
              results.push({ name: file.name, status: 'success' });
            }
          } else {
            const errMsg = data.detail || data.error || `Errore server (HTTP ${res.status})`;
            results.push({ name: file.name, status: 'error', error: errMsg });
            errorCount++;
          }
        } catch (err) {
          results.push({ name: file.name, status: 'error', error: `Errore di connessione: ${err.message}` });
          errorCount++;
        }

        // Avanzamento al termine di questo file + aggiornamento immediato delle fonti lavorate
        const stepDonePct = Math.round((currentIdx / totalFiles) * 100);
        if (progressBar) progressBar.style.width = `${stepDonePct}%`;
        if (progressPct) progressPct.textContent = `${stepDonePct}%`;
        updateStatus();
        loadNotes();
      }

      // Conclusione
      if (progressBar) progressBar.style.width = '100%';
      if (progressPct) progressPct.textContent = '100%';
      if (substatus) {
        substatus.textContent = `Operazione conclusa: ${successCount} elaborati, ${duplicateCount} duplicati, ${errorCount} errori.`;
      }

      if (uploadStatus) {
        uploadStatus.classList.remove('hidden', 'success', 'error');
        const failedItems = results.filter(r => r.status === 'error' || r.status === 'skipped');
        const errorDetailsHtml = failedItems.length > 0
          ? `<ul style="margin:8px 0 0 18px; padding:0; font-size:13px; color:#ef4444;">${failedItems.map(r => `<li><strong>${escapeHtml(r.name)}</strong>: ${escapeHtml(r.error)}</li>`).join('')}</ul>`
          : '';

        if (errorCount === 0 && duplicateCount === 0) {
          uploadStatus.className = 'status-box success';
          uploadStatus.innerHTML = totalFiles > 1
            ? `<strong>Tutti i ${totalFiles} file importati con successo!</strong> Schede documentali e chunk creati nel Vault.`
            : `<strong>File "${escapeHtml(files[0].name)}" importato con successo!</strong> Scheda documentale creata nel Vault.`;
        } else if (successCount > 0 || duplicateCount > 0) {
          uploadStatus.className = 'status-box';
          uploadStatus.innerHTML = `<strong>Riepilogo Importazione:</strong> ${successCount} archiviati con successo${duplicateCount > 0 ? `, ${duplicateCount} duplicati ignorati` : ''}${errorCount > 0 ? `, <span style="color:#ef4444">${errorCount} non riusciti</span>` : ''}.${errorDetailsHtml}`;
        } else {
          uploadStatus.className = 'status-box error';
          uploadStatus.innerHTML = `<strong>Importazione non riuscita:</strong> Nessun file valido elaborato (${errorCount} errori).${errorDetailsHtml}`;
        }
      }

      if (fileInput) fileInput.value = '';
      isUploading = false;

      updateStatus();
      loadNotes();
    }

    // 2. Acquisizione Pagina Web (Snapshot Statico)
    const btnCheckUrl = document.getElementById('btn-check-url');
    const btnImportUrl = document.getElementById('btn-import-url');
    const webUrlInput = document.getElementById('web-url');
    const webTitleInput = document.getElementById('web-title');
    const urlCheckResult = document.getElementById('url-check-result');

    if (btnCheckUrl && btnImportUrl) {
      btnCheckUrl.addEventListener('click', async () => {
        const url = webUrlInput.value.trim();
        if (!url) {
          alert('Inserisci un URL valido.');
          return;
        }

        btnCheckUrl.disabled = true;
        urlCheckResult.classList.remove('hidden', 'success', 'error');
        urlCheckResult.textContent = 'Verifica accessibilità del link in corso...';

        try {
          const res = await fetch('/api/ingest/check-url', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: url }),
          });
          const data = await res.json();

          if (res.ok && data.status === 'ok') {
            urlCheckResult.className = 'status-box success';
            urlCheckResult.innerHTML = `<strong>Link Accessibile!</strong> Titolo rilevato: <em>${data.title || 'Nessuno'}</em> (${data.char_count || 0} caratteri).<br><small>Il contenuto verrà congelato permanentemente nel Vault come snapshot testuale.</small>`;
            if (!webTitleInput.value && data.title) {
              webTitleInput.value = data.title;
            }
            btnImportUrl.disabled = false;
          } else {
            urlCheckResult.className = 'status-box error';
            urlCheckResult.textContent = `Verifica fallita: ${data.detail || data.message || 'URL non raggiungibile'}`;
            btnImportUrl.disabled = true;
          }
        } catch (e) {
          urlCheckResult.className = 'status-box error';
          urlCheckResult.textContent = `Errore di connessione: ${e.message}`;
          btnImportUrl.disabled = true;
        } finally {
          btnCheckUrl.disabled = false;
        }
      });

      btnImportUrl.addEventListener('click', async () => {
        const url = webUrlInput.value.trim();
        const title = webTitleInput.value.trim();
        if (!url) return;

        btnImportUrl.disabled = true;
        urlCheckResult.textContent = `Download, estrazione snapshot e sintesi con ${getActiveLlmLabel()} in corso...`;

        try {
          const res = await fetch('/api/ingest/url', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: url, title: title }),
          });
          const data = await res.json();

          if (res.ok) {
            urlCheckResult.className = 'status-box success';
            urlCheckResult.textContent = `Snapshot archiviato con successo nel Second Brain! (ID Nota: ${data.note_id || 'OK'})`;
            const newId = Number(data.doc_id || data.note_id || data.id || 0);
            state.lastIngestedIds = newId ? [newId] : [];
            webUrlInput.value = '';
            webTitleInput.value = '';
            btnImportUrl.disabled = true;
            updateStatus();
            loadNotes();
          } else {
            urlCheckResult.className = 'status-box error';
            urlCheckResult.textContent = `Errore importazione: ${data.detail || 'Impossibile archiviare la pagina'}`;
          }
        } catch (e) {
          urlCheckResult.className = 'status-box error';
          urlCheckResult.textContent = `Errore: ${e.message}`;
        } finally {
          btnImportUrl.disabled = false;
        }
      });
    }

    // 3. Inserimento Nota Diretta
    const btnSaveText = document.getElementById('btn-save-text');
    const noteTitle = document.getElementById('note-title');
    const noteContent = document.getElementById('note-content');
    const textSaveStatus = document.getElementById('text-save-status');

    if (btnSaveText) {
      btnSaveText.addEventListener('click', async () => {
        const title = noteTitle.value.trim();
        const content = noteContent.value.trim();
        if (!title || !content) {
          alert('Inserisci sia il titolo che il testo della nota.');
          return;
        }

        btnSaveText.disabled = true;
        textSaveStatus.classList.remove('hidden', 'success', 'error');
        textSaveStatus.textContent = `Sintesi ed estrazione entità in corso con ${getActiveLlmLabel()}...`;

        try {
          const res = await fetch('/api/ingest/text', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title: title, content: content }),
          });
          const data = await res.json();

          if (res.ok) {
            textSaveStatus.className = 'status-box success';
            textSaveStatus.textContent = 'Nota sintetizzata e salvata con successo nel Vault!';
            const newId = Number(data.doc_id || data.note_id || data.id || 0);
            state.lastIngestedIds = newId ? [newId] : [];
            noteTitle.value = '';
            noteContent.value = '';
            updateStatus();
            loadNotes();
          } else {
            textSaveStatus.className = 'status-box error';
            textSaveStatus.textContent = `Errore: ${data.detail || 'Salvataggio fallito'}`;
          }
        } catch (e) {
          textSaveStatus.className = 'status-box error';
          textSaveStatus.textContent = `Errore: ${e.message}`;
        } finally {
          btnSaveText.disabled = false;
        }
      });
    }

    // 4. Scansione Cartella input/
    const btnScanFolder = document.getElementById('btn-scan-folder');
    const btnQuickScan = document.getElementById('btn-quick-scan');
    const btnReloadInputHero = document.getElementById('btn-reload-input-hero');
    const scanLogBox = document.getElementById('scan-log-box');

    async function triggerScan() {
      const preScanIds = new Set((state.notes || []).map(n => n.id));
      state.lastIngestedIds = [];
      const scanButtons = [btnScanFolder, btnQuickScan, btnReloadInputHero].filter(Boolean);
      scanButtons.forEach(btn => {
        btn.disabled = true;
        btn.dataset.prevHtml = btn.innerHTML;
        btn.innerHTML = '⏳ Elaborazione in corso...';
      });

      const scanProgressContainer = document.getElementById('scan-progress-container');
      const scanCounterBadge = document.getElementById('scan-counter-badge');
      const scanCounterY = document.getElementById('scan-counter-y');
      const scanCounterX = document.getElementById('scan-counter-x');
      const scanCurrentFilename = document.getElementById('scan-current-filename');
      const scanProgressBar = document.getElementById('scan-progress-bar');
      const scanProgressPct = document.getElementById('scan-progress-pct');
      const scanSubstatus = document.getElementById('scan-substatus');

      if (scanProgressContainer) scanProgressContainer.classList.remove('hidden');
      if (scanCounterBadge) {
        scanCounterBadge.classList.add('hidden');
        scanCounterBadge.style.display = 'none';
      }
      if (scanCurrentFilename) scanCurrentFilename.textContent = 'Analisi cartella input/...';
      if (scanProgressBar) scanProgressBar.style.width = '5%';
      if (scanProgressPct) scanProgressPct.textContent = '5%';
      if (scanSubstatus) scanSubstatus.textContent = `Scansione cartella input/ con ${getActiveLlmLabel()}...`;

      if (scanLogBox) {
        const logLine = document.createElement('div');
        logLine.className = 'log-line';
        logLine.textContent = `[${new Date().toLocaleTimeString()}] Avvio scansione cartella input/ (LLM: ${getActiveLlmLabel()})...`;
        scanLogBox.prepend(logLine);
      }

      let lastKnownDone = 0;
      let keepPollingAfterAlreadyProcessing = false;

      async function pollScanProgress() {
        try {
          const stRes = await fetch('/api/ingest/scan/status');
          if (!stRes.ok) return null;
          const stData = await stRes.json();
          const prog = stData.scan_progress || {};
          const tot = prog.total || 0;
          const cur = prog.current || 0;
          const doneNow = (prog.processed || 0) + (prog.duplicates || 0) + (prog.failed || 0);

          if (doneNow > lastKnownDone) {
            lastKnownDone = doneNow;
            updateStatus();
            loadNotes();
          }

          if (tot > 0) {
            if (scanCounterBadge) {
              scanCounterBadge.classList.remove('hidden');
              scanCounterBadge.style.display = 'inline-flex';
            }
            if (scanCounterY) scanCounterY.textContent = Math.max(1, cur);
            if (scanCounterX) scanCounterX.textContent = tot;
            if (prog.current_file && scanCurrentFilename) {
              scanCurrentFilename.textContent = prog.current_file;
              scanCurrentFilename.title = prog.current_file;
            }
            const pct = stData.is_processing
              ? Math.min(98, Math.max(5, Math.round(((Math.max(0, cur - 0.5)) / tot) * 100)))
              : 100;
            if (scanProgressBar) scanProgressBar.style.width = `${pct}%`;
            if (scanProgressPct) scanProgressPct.textContent = `${pct}%`;
            if (scanSubstatus) {
              scanSubstatus.textContent = prog.current_file
                ? `[${cur}/${tot}] Elaborazione di "${prog.current_file}" con ${getActiveLlmLabel()}...`
                : `Elaborazione (${cur}/${tot}) con ${getActiveLlmLabel()}...`;
            }
          }
          return stData;
        } catch (_) {
          return null;
        }
      }

      const pollTimer = setInterval(pollScanProgress, 400);

      try {
        const res = await fetch('/api/ingest/scan', { method: 'POST' });
        let data = {};
        try {
          data = await res.json();
        } catch (_) {
          data = {};
        }

        const logLine = document.createElement('div');
        logLine.className = 'log-line';
        if (res.ok) {
          if (data.status === 'already_processing') {
            keepPollingAfterAlreadyProcessing = true;
            logLine.textContent = `[${new Date().toLocaleTimeString()}] Scansione già in corso in background: aggancio barra di avanzamento...`;
            logLine.style.color = '#f59e0b';
            if (scanLogBox) scanLogBox.prepend(logLine);
            if (scanSubstatus) scanSubstatus.textContent = `Scansione già in corso con ${getActiveLlmLabel()}...`;

            // Continua il polling finché il watcher in background non ha concluso
            await new Promise((resolve) => {
              const waitTimer = setInterval(async () => {
                const stData = await pollScanProgress();
                if (!stData || !stData.is_processing) {
                  clearInterval(waitTimer);
                  resolve();
                }
              }, 500);
            });

            if (scanProgressBar) scanProgressBar.style.width = '100%';
            if (scanProgressPct) scanProgressPct.textContent = '100%';
            if (scanCurrentFilename) scanCurrentFilename.textContent = 'Scansione completata';
            if (scanSubstatus) scanSubstatus.textContent = 'Scansione completata in background.';
          } else {
            const countProc = Array.isArray(data.processed) ? data.processed.length : (data.processed || 0);
            const countDup = Array.isArray(data.duplicates) ? data.duplicates.length : (data.duplicates || 0);
            const failedList = Array.isArray(data.failed) ? data.failed : [];
            const countFail = failedList.length;
            const totalDone = countProc + countDup + countFail;

            if (scanProgressBar) scanProgressBar.style.width = '100%';
            if (scanProgressPct) scanProgressPct.textContent = '100%';
            if (totalDone > 0 && scanCounterBadge) {
              scanCounterBadge.classList.remove('hidden');
              scanCounterBadge.style.display = 'inline-flex';
              if (scanCounterY) scanCounterY.textContent = totalDone;
              if (scanCounterX) scanCounterX.textContent = totalDone;
            }
            if (scanCurrentFilename) {
              scanCurrentFilename.textContent = totalDone === 0 ? 'Nessun file trovato in input/' : 'Scansione completata';
            }
            if (scanSubstatus) {
              scanSubstatus.textContent = totalDone === 0
                ? 'Cartella input/ vuota: nessun nuovo file da elaborare.'
                : `Completato: ${countProc} elaborati, ${countDup} duplicati, ${countFail} errori.`;
            }

            logLine.textContent = `[${new Date().toLocaleTimeString()}] Scansione completata: ${countProc} nuovi file elaborati, ${countDup} duplicati, ${countFail} falliti.`;
            logLine.style.color = countFail > 0 ? '#f59e0b' : 'var(--accent-secondary)';
            if (scanLogBox) scanLogBox.prepend(logLine);

            // Mostra il dettaglio di ogni singolo file andato in errore e perché
            failedList.forEach(item => {
              const errLine = document.createElement('div');
              errLine.className = 'log-line';
              errLine.style.color = '#ef4444';
              const fname = item.file || item.filename || 'File sconosciuto';
              const reason = item.error || item.reason || 'Errore sconosciuto';
              errLine.textContent = `[${new Date().toLocaleTimeString()}] Errore su "${fname}": ${reason}`;
              if (scanLogBox) scanLogBox.prepend(errLine);
            });
          }
          updateStatus();
          await loadNotes();
          state.lastIngestedIds = (state.notes || [])
            .filter(n => !preScanIds.has(n.id))
            .map(n => n.id);
          renderIngestProcessedList();
        } else {
          if (scanProgressBar) scanProgressBar.style.width = '100%';
          if (scanProgressPct) scanProgressPct.textContent = 'Errore';
          if (scanSubstatus) scanSubstatus.textContent = `Errore scansione: ${data.detail || 'Errore sconosciuto'}`;
          logLine.textContent = `[${new Date().toLocaleTimeString()}] Errore scansione: ${data.detail || 'Errore sconosciuto'}`;
          logLine.style.color = '#ef4444';
          if (scanLogBox) scanLogBox.prepend(logLine);
        }
      } catch (e) {
        if (scanSubstatus) scanSubstatus.textContent = `Errore connessione: ${e.message}`;
        const logLine = document.createElement('div');
        logLine.className = 'log-line';
        logLine.textContent = `[${new Date().toLocaleTimeString()}] Errore connessione: ${e.message}`;
        logLine.style.color = '#ef4444';
        if (scanLogBox) scanLogBox.prepend(logLine);
      } finally {
        clearInterval(pollTimer);
        scanButtons.forEach(btn => {
          btn.disabled = false;
          if (btn.dataset.prevHtml) {
            btn.innerHTML = btn.dataset.prevHtml;
          }
        });
      }
    }

    if (btnScanFolder) btnScanFolder.addEventListener('click', triggerScan);
    if (btnQuickScan) btnQuickScan.addEventListener('click', triggerScan);
    if (btnReloadInputHero) btnReloadInputHero.addEventListener('click', triggerScan);
  }

  // --- VISTA 2: VAULT & SPLIT-VIEW ---
  async function loadNotes() {
    const listEl = document.getElementById('notes-cards-list');
    const searchVal = document.getElementById('vault-search')?.value.trim() || '';
    const typeVal = document.getElementById('vault-type-filter')?.value || '';
    const tagVal = state.activeTagFilter || '';

    if (!listEl) return;
    listEl.innerHTML = '<div class="text-muted" style="padding:10px;">Caricamento note...</div>';

    let url = `/api/notes?q=${encodeURIComponent(searchVal)}`;
    if (typeVal) url += `&source_type=${encodeURIComponent(typeVal)}`;
    if (tagVal) url += `&tag=${encodeURIComponent(tagVal)}`;

    try {
      const res = await fetch(url);
      const data = await res.json();
      state.notes = Array.isArray(data) ? data : (data.documents || []);
      renderNotesList();
      renderIngestProcessedList();
      renderTagsCloud();
    } catch (e) {
      listEl.innerHTML = `<div class="status-box error">Errore nel caricamento note: ${e.message}</div>`;
    }
  }

  function renderIngestProcessedList() {
    const container = document.getElementById('ingest-processed-list');
    if (!container) return;
    const recentNotes = (state.notes || []).filter(n => state.lastIngestedIds.includes(n.id));
    if (recentNotes.length === 0) {
      container.innerHTML = '<div class="text-muted" style="padding:12px;">Nessuna fonte elaborata nell\'ultimo inserimento. Carica un file, un URL o una nota qui sopra per vederne il risultato.</div>';
      return;
    }
    container.innerHTML = recentNotes.map(note => {
      const typeBadgeClass = note.source_type === 'pdf' ? 'badge-pdf' : note.source_type === 'web' ? 'badge-web' : 'badge-text';
      const typeLabel = note.source_type === 'pdf' ? 'PDF' : note.source_type === 'web' ? 'Web' : note.source_type === 'doc' ? 'Word' : 'Testo';
      return `
        <div class="processed-manage-row">
          <div class="processed-manage-info">
            <span class="badge ${typeBadgeClass}">${typeLabel}</span>
            <strong class="processed-manage-title">${escapeHtml(note.title)}</strong>
            <span class="text-muted" style="font-size:12px;">(${formatDate(note.created_at)})</span>
          </div>
          <div class="processed-manage-actions">
            <button class="btn btn-secondary btn-sm btn-open-from-ingest" data-id="${note.id}">Apri Scheda</button>
            <button class="btn btn-danger btn-sm btn-del-from-ingest" data-id="${note.id}" data-title="${escapeHtml(note.title)}">🗑 Elimina Fonte</button>
          </div>
        </div>
      `;
    }).join('');

    container.querySelectorAll('.btn-open-from-ingest').forEach(btn => {
      btn.onclick = () => {
        const id = Number(btn.getAttribute('data-id'));
        if (window.switchView) window.switchView('view-vault');
        selectNote(id);
      };
    });
    container.querySelectorAll('.btn-del-from-ingest').forEach(btn => {
      btn.onclick = () => {
        const id = Number(btn.getAttribute('data-id'));
        deleteNote(id);
      };
    });
  }

  function renderNotesList() {
    const listEl = document.getElementById('notes-cards-list');
    if (!listEl) return;
    listEl.innerHTML = '';

    const sortMode = document.getElementById('vault-sort')?.value || 'recent';
    const searchVal = document.getElementById('vault-search')?.value.trim() || '';
    const typeVal = document.getElementById('vault-type-filter')?.value || '';

    const activeFilterBar = document.getElementById('vault-active-filter-bar');
    if (activeFilterBar) {
      const parts = [];
      if (state.activeTagFilter) parts.push(`#${state.activeTagFilter}`);
      if (typeVal) parts.push(`Tipo: ${typeVal.toUpperCase()}`);
      if (searchVal) parts.push(`"${searchVal}"`);
      if (parts.length > 0) {
        activeFilterBar.classList.remove('hidden');
        activeFilterBar.innerHTML = `
          <span>Filtro attivo: <strong>${escapeHtml(parts.join(' • '))}</strong></span>
          <button type="button" class="active-filter-reset" id="btn-reset-vault-filters">✕ Rimuovi</button>
        `;
        const resetBtn = document.getElementById('btn-reset-vault-filters');
        if (resetBtn) {
          resetBtn.onclick = () => {
            state.activeTagFilter = '';
            const sInput = document.getElementById('vault-search');
            const tFilter = document.getElementById('vault-type-filter');
            if (sInput) sInput.value = '';
            if (tFilter) tFilter.value = '';
            loadNotes();
          };
        }
      } else {
        activeFilterBar.classList.add('hidden');
        activeFilterBar.innerHTML = '';
      }
    }

    const sortedNotes = [...state.notes];
    if (sortMode === 'links') {
      sortedNotes.sort((a, b) => (b.links_count ?? b.backlinks?.length ?? 0) - (a.links_count ?? a.backlinks?.length ?? 0));
    } else if (sortMode === 'title') {
      sortedNotes.sort((a, b) => (a.title || '').localeCompare(b.title || '', 'it'));
    }

    const countEl = document.getElementById('vault-results-count');
    if (countEl) {
      countEl.textContent = `${sortedNotes.length} ${sortedNotes.length === 1 ? 'nota trovata' : 'note trovate'}`;
    }

    if (sortedNotes.length === 0) {
      listEl.innerHTML = '<div class="text-muted" style="padding:16px; text-align:center;">Nessuna nota trovata con i filtri selezionati.</div>';
      return;
    }

    sortedNotes.forEach(note => {
      const card = document.createElement('div');
      card.className = `note-card ${note.id === state.selectedNoteId ? 'active' : ''}`;
      card.onclick = () => selectNote(note.id);

      const typeBadgeClass = note.source_type === 'pdf' ? 'badge-pdf' : note.source_type === 'web' ? 'badge-web' : 'badge-text';
      const typeLabel = note.source_type === 'pdf' ? 'PDF' : note.source_type === 'web' ? 'Web' : 'Testo';

      const tagsHtml = (note.tags || []).map(t => `<span class="tag-pill">#${t}</span>`).join(' ');

      card.innerHTML = `
        <div class="note-card-header">
          <span class="note-card-title" title="${escapeHtml(note.title)}">${escapeHtml(note.title)}</span>
          <div style="display:flex; gap:6px; align-items:center;">
            <span class="badge ${typeBadgeClass}">${typeLabel}</span>
            <button class="btn-card-delete" title="Elimina definitivamente questa fonte da processed/">🗑</button>
          </div>
        </div>
        <div class="note-card-meta">
          <span>${formatDate(note.created_at)}</span>
          <span>${(note.links_count ?? note.backlinks?.length ?? 0)} collegamenti</span>
        </div>
        <div class="note-card-tags">${tagsHtml}</div>
      `;
      const delBtn = card.querySelector('.btn-card-delete');
      if (delBtn) {
        delBtn.onclick = (e) => {
          e.stopPropagation();
          deleteNote(note.id);
        };
      }
      listEl.appendChild(card);
    });
  }

  async function renderTagsCloud() {
    const cloudEl = document.getElementById('vault-tags-cloud');
    if (!cloudEl) return;

    try {
      const res = await fetch('/api/tags');
      const tagsData = await res.json();
      state.tags = Array.isArray(tagsData) ? tagsData : (tagsData.tags || []);

      cloudEl.innerHTML = '';
      const allPill = document.createElement('span');
      allPill.className = `tag-pill ${!state.activeTagFilter ? 'active' : ''}`;
      allPill.textContent = 'Tutti i #tag';
      allPill.onclick = () => {
        state.activeTagFilter = '';
        loadNotes();
      };
      cloudEl.appendChild(allPill);

      state.tags.forEach(t => {
        const tagName = typeof t === 'string' ? t : t.name;
        const pill = document.createElement('span');
        pill.className = `tag-pill ${state.activeTagFilter === tagName ? 'active' : ''}`;
        pill.textContent = `#${tagName}`;
        pill.onclick = () => {
          state.activeTagFilter = state.activeTagFilter === tagName ? '' : tagName;
          loadNotes();
        };
        cloudEl.appendChild(pill);
      });
    } catch (e) {
      console.warn('Errore tag cloud:', e);
    }
  }

  async function selectNote(noteId) {
    state.selectedNoteId = noteId;
    renderNotesList();

    const detailCol = document.getElementById('vault-detail-col');
    if (!detailCol) return;
    detailCol.innerHTML = '<div class="text-muted" style="padding:20px;">Caricamento dettagli scheda...</div>';

    try {
      const res = await fetch(`/api/notes/${noteId}`);
      if (!res.ok) throw new Error('Nota non trovata');
      const note = await res.json();

      const typeBadgeClass = note.source_type === 'pdf' ? 'badge-pdf' : note.source_type === 'web' ? 'badge-web' : 'badge-text';
      const typeLabel = note.source_type === 'pdf' ? 'PDF' : note.source_type === 'web' ? 'Web Snapshot' : 'Testo Libero';

      const tagsHtml = (note.tags || []).map(t => `<span class="tag-pill">#${t}</span>`).join(' ');

      let backlinksHtml = '';
      if (note.backlinks && note.backlinks.length > 0) {
        backlinksHtml = `
          <div class="detail-backlinks-section">
            <h4 style="margin-bottom:8px;">Backlinks e Note Correlate (${note.backlinks.length})</h4>
            <div class="backlinks-grid">
              ${note.backlinks.map(b => `
                <div class="backlink-card" onclick="selectNote(${b.target_doc_id || b.id})">
                  <div class="backlink-card-title">${escapeHtml(b.title)}</div>
                  <div class="backlink-card-sim">Similarità semantica: ${(b.similarity ? (b.similarity * 100).toFixed(0) + '%' : 'Correlato')}</div>
                </div>
              `).join('')}
            </div>
          </div>
        `;
      }

      detailCol.innerHTML = `
        <div class="detail-header">
          <div class="detail-title-area">
            <h2>${escapeHtml(note.title)}</h2>
            <div class="detail-meta-row">
              <span class="badge ${typeBadgeClass}">${typeLabel}</span>
              <span>Creato il: ${formatDate(note.created_at)}</span>
              <div class="note-card-tags" style="display:inline-flex;">${tagsHtml}</div>
            </div>
          </div>
          <div class="detail-actions">
            <button class="btn btn-secondary btn-sm" id="btn-edit-note">Modifica Nota / Tag</button>
            <button class="btn btn-secondary btn-sm" id="btn-regen-note">Rigenera Sintesi</button>
            <button class="btn btn-danger btn-sm" id="btn-delete-note">🗑 Elimina Fonte</button>
          </div>
        </div>
        <div class="detail-summary-body">
          ${parseMarkdown(note.summary || note.content || 'Nessuna sintesi disponibile.')}
        </div>
        ${backlinksHtml}
      `;

      // Event listener azioni
      document.getElementById('btn-edit-note').onclick = () => openEditModal(note);
      document.getElementById('btn-regen-note').onclick = () => regenerateNote(note.id);
      document.getElementById('btn-delete-note').onclick = () => deleteNote(note.id);
    } catch (e) {
      detailCol.innerHTML = `<div class="status-box error">Errore caricamento dettagli: ${e.message}</div>`;
    }
  }

  // Azioni Nota: Modifica, Rigenera, Elimina
  function openEditModal(note) {
    const modal = document.getElementById('edit-note-modal');
    if (!modal) return;
    document.getElementById('edit-note-id').value = note.id;
    document.getElementById('edit-note-title').value = note.title;
    document.getElementById('edit-note-tags').value = (note.tags || []).join(', ');
    document.getElementById('edit-note-summary').value = note.summary || '';
    modal.classList.remove('hidden');
  }

  function initEditModal() {
    const modal = document.getElementById('edit-note-modal');
    const btnClose = document.getElementById('btn-close-edit-modal');
    const btnCancel = document.getElementById('btn-cancel-edit');
    const btnSave = document.getElementById('btn-save-edit');

    const closeModal = () => modal.classList.add('hidden');
    if (btnClose) btnClose.onclick = closeModal;
    if (btnCancel) btnCancel.onclick = closeModal;

    if (btnSave) {
      btnSave.onclick = async () => {
        const id = document.getElementById('edit-note-id').value;
        const title = document.getElementById('edit-note-title').value.trim();
        const tags = document.getElementById('edit-note-tags').value.split(',').map(s => s.trim()).filter(Boolean);
        const summary = document.getElementById('edit-note-summary').value;

        try {
          const res = await fetch(`/api/notes/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title, tags, summary }),
          });
          if (res.ok) {
            closeModal();
            loadNotes();
            selectNote(id);
          } else {
            alert('Errore salvataggio modifiche');
          }
        } catch (e) {
          alert('Errore: ' + e.message);
        }
      };
    }
  }

  async function regenerateNote(noteId) {
    if (!confirm('Rigenerare la sintesi con il motore LLM locale?')) return;
    try {
      const res = await fetch(`/api/notes/${noteId}/regenerate`, { method: 'POST' });
      if (res.ok) {
        selectNote(noteId);
      } else {
        alert('Errore durante la rigenerazione');
      }
    } catch (e) {
      alert('Errore: ' + e.message);
    }
  }

  async function deleteNote(noteId) {
    if (!confirm('Vuoi eliminare definitivamente questa fonte lavorata (scheda Markdown, file raw archiviato e indice RAG)?')) return;
    try {
      const res = await fetch(`/api/notes/${noteId}`, { method: 'DELETE' });
      if (res.ok) {
        if (state.selectedNoteId === noteId) {
          state.selectedNoteId = null;
          const detailCol = document.getElementById('vault-detail-col');
          if (detailCol) {
            detailCol.innerHTML = '<div class="empty-state"><p>Fonte eliminata definitivamente da processed/.</p></div>';
          }
        }
        await loadNotes();
        await updateStatus();
      } else {
        alert('Errore eliminazione fonte');
      }
    } catch (e) {
      alert('Errore: ' + e.message);
    }
  }

  async function deleteAllNotes() {
    if (!confirm('ATTENZIONE: Vuoi eliminare TUTTE le fonti lavorate dalla cartella processed/ e azzerare il database?')) return;
    try {
      const res = await fetch('/api/notes', { method: 'DELETE' });
      if (res.ok) {
        state.selectedNoteId = null;
        const detailCol = document.getElementById('vault-detail-col');
        if (detailCol) {
          detailCol.innerHTML = '<div class="empty-state"><p>Tutte le fonti lavorate sono state eliminate.</p></div>';
        }
        await loadNotes();
        await updateStatus();
      } else {
        alert('Errore durante lo svuotamento delle fonti');
      }
    } catch (e) {
      alert('Errore: ' + e.message);
    }
  }

  function initVaultFilters() {
    const searchInput = document.getElementById('vault-search');
    const typeFilter = document.getElementById('vault-type-filter');
    const sortSelect = document.getElementById('vault-sort');

    if (searchInput) {
      searchInput.addEventListener('input', () => {
        clearTimeout(state.searchDebounceTimer);
        state.searchDebounceTimer = setTimeout(loadNotes, 300);
      });
    }

    if (typeFilter) {
      typeFilter.addEventListener('change', loadNotes);
    }

    if (sortSelect) {
      sortSelect.addEventListener('change', renderNotesList);
    }
  }

  // --- VISTA 3: GRAFO DELLA CONOSCENZA (Vanilla HTML5 Canvas & Force Physics) ---
  let canvas, ctx;
  let graphNodes = [];
  let graphEdges = [];
  let graphAnimFrame = null;
  let graphSimTicks = 0;
  let graphShowTags = true;
  let graphSearchQuery = '';
  let transform = { x: 0, y: 0, scale: 1 };
  let isDraggingCanvas = false;
  let dragStart = { x: 0, y: 0 };
  let draggedNode = null;
  let hoveredNode = null;

  function wakeSimulation(resetTicks = false) {
    if (resetTicks) graphSimTicks = 0;
    if (!graphAnimFrame && state.currentView === 'view-graph') {
      runSimulation();
    }
  }

  async function loadGraph() {
    try {
      const res = await fetch('/api/graph');
      const data = await res.json();
      state.graphData = data || { nodes: [], edges: [] };
      setupGraphPhysics();
    } catch (e) {
      console.warn('Errore caricamento grafo:', e);
    }
  }

  function setupGraphPhysics() {
    canvas = document.getElementById('knowledge-graph');
    if (!canvas) return;
    ctx = canvas.getContext('2d');

    // Resize canvas
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = rect.width;
    canvas.height = rect.height;

    const width = canvas.width;
    const height = canvas.height;

    transform = { x: width / 2, y: height / 2, scale: 1 };

    // Inizializza nodi con posizioni radiali
    const rawNodes = (state.graphData.nodes || []).filter(n => graphShowTags || n.type !== 'tag');
    const count = rawNodes.length;

    graphNodes = rawNodes.map((n, i) => {
      const angle = (i / Math.max(1, count)) * 2 * Math.PI;
      const radius = 80 + Math.random() * 150;
      return {
        id: n.id,
        nodeType: n.type || 'document',
        title: n.title || n.label || 'Senza titolo',
        type: n.source_type || n.type || 'text',
        count: n.count || 0,
        summary: n.summary || '',
        created_at: n.created_at || '',
        x: Math.cos(angle) * radius,
        y: Math.sin(angle) * radius,
        vx: 0,
        vy: 0,
        radius: n.type === 'tag' ? 7 : 10,
      };
    });

    const nodeMap = new Map();
    graphNodes.forEach(n => nodeMap.set(n.id, n));

    const rawEdges = state.graphData.edges || [];
    graphEdges = rawEdges.map(e => ({
      source: nodeMap.get(e.source),
      target: nodeMap.get(e.target),
      similarity: e.similarity || 0.5,
    })).filter(e => e.source && e.target);

    // Eventi interattivi mouse
    initGraphInteractions();

    // Start simulation loop
    if (graphAnimFrame) cancelAnimationFrame(graphAnimFrame);
    graphAnimFrame = null;
    graphSimTicks = 0;
    wakeSimulation(true);
  }

  function initGraphInteractions() {
    if (!canvas) return;

    canvas.onmousedown = (e) => {
      const pos = getMousePos(e);
      const clicked = findNodeAt(pos.x, pos.y);
      if (clicked) {
        draggedNode = clicked;
        showNodePreview(clicked);
        wakeSimulation(true);
      } else {
        isDraggingCanvas = true;
        dragStart = { x: e.clientX - transform.x, y: e.clientY - transform.y };
      }
    };

    canvas.ondblclick = (e) => {
      const pos = getMousePos(e);
      const clicked = findNodeAt(pos.x, pos.y);
      if (clicked) {
        showNodePreview(clicked);
        const btnOpen = document.getElementById('btn-preview-open');
        if (btnOpen) btnOpen.click();
      }
    };

    window.onmousemove = (e) => {
      if (!canvas) return;
      if (draggedNode) {
        const pos = getMousePos(e);
        draggedNode.x = pos.x;
        draggedNode.y = pos.y;
        draggedNode.vx = 0;
        draggedNode.vy = 0;
        drawGraph();
      } else if (isDraggingCanvas) {
        transform.x = e.clientX - dragStart.x;
        transform.y = e.clientY - dragStart.y;
        if (!graphAnimFrame) drawGraph();
      } else {
        const pos = getMousePos(e);
        const prevHovered = hoveredNode;
        hoveredNode = findNodeAt(pos.x, pos.y);
        canvas.style.cursor = hoveredNode ? 'pointer' : 'default';
        if (prevHovered !== hoveredNode && !graphAnimFrame) drawGraph();
      }
    };

    window.onmouseup = () => {
      draggedNode = null;
      isDraggingCanvas = false;
    };

    canvas.onwheel = (e) => {
      e.preventDefault();
      const zoomFactor = e.deltaY < 0 ? 1.1 : 0.9;
      transform.scale = Math.min(Math.max(0.3, transform.scale * zoomFactor), 3);
      if (!graphAnimFrame) drawGraph();
    };

    const btnReset = document.getElementById('btn-graph-reset');
    if (btnReset) {
      btnReset.onclick = () => {
        transform = { x: canvas.width / 2, y: canvas.height / 2, scale: 1 };
        if (!graphAnimFrame) drawGraph();
      };
    }

    const btnRefresh = document.getElementById('btn-graph-refresh');
    if (btnRefresh) {
      btnRefresh.onclick = loadGraph;
    }

    const btnToggleTags = document.getElementById('btn-graph-toggle-tags');
    if (btnToggleTags) {
      btnToggleTags.textContent = graphShowTags ? 'Nascondi Tag' : 'Mostra Tag';
      btnToggleTags.onclick = () => {
        graphShowTags = !graphShowTags;
        btnToggleTags.textContent = graphShowTags ? 'Nascondi Tag' : 'Mostra Tag';
        setupGraphPhysics();
      };
    }

    const graphSearch = document.getElementById('graph-search-input');
    if (graphSearch) {
      graphSearch.oninput = () => {
        graphSearchQuery = graphSearch.value.trim().toLowerCase();
        if (!graphAnimFrame) drawGraph();
      };
      graphSearch.onkeydown = (e) => {
        if (e.key === 'Enter' && graphSearchQuery) {
          const match = graphNodes.find(n => (n.title || '').toLowerCase().includes(graphSearchQuery));
          if (match) {
            transform.x = canvas.width / 2 - match.x * transform.scale;
            transform.y = canvas.height / 2 - match.y * transform.scale;
            hoveredNode = match;
            showNodePreview(match);
            if (!graphAnimFrame) drawGraph();
          }
        }
      };
    }

    const btnPreviewClose = document.getElementById('btn-preview-close');
    if (btnPreviewClose) {
      btnPreviewClose.onclick = () => {
        const previewBox = document.getElementById('graph-node-preview');
        if (previewBox) previewBox.classList.add('hidden');
      };
    }
  }

  function getMousePos(e) {
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    return {
      x: (mouseX - transform.x) / transform.scale,
      y: (mouseY - transform.y) / transform.scale,
    };
  }

  function findNodeAt(x, y) {
    for (let i = graphNodes.length - 1; i >= 0; i--) {
      const n = graphNodes[i];
      const dx = n.x - x;
      const dy = n.y - y;
      if (dx * dx + dy * dy <= (n.radius + 4) * (n.radius + 4)) {
        return n;
      }
    }
    return null;
  }

  function showNodePreview(node) {
    const previewBox = document.getElementById('graph-node-preview');
    if (!previewBox) return;

    const isTagNode = node.nodeType === 'tag' || String(node.id).startsWith('tag_');
    previewBox.classList.remove('hidden');
    document.getElementById('preview-node-title').textContent = isTagNode ? `#${node.title}` : node.title;
    document.getElementById('preview-node-meta').textContent = isTagNode
      ? `TAG • ${node.count || 0} note collegate`
      : `${node.type.toUpperCase()} • ${node.created_at ? formatDate(node.created_at) : 'Nota'}`;
    document.getElementById('preview-node-summary').textContent =
      node.summary || (isTagNode ? 'Filtra il Vault per questo tag.' : 'Apri la scheda per leggere i dettagli.');

    const btnOpen = document.getElementById('btn-preview-open');
    if (btnOpen) {
      btnOpen.textContent = isTagNode ? 'Filtra nel Vault' : 'Apri nel Vault';
      btnOpen.onclick = async () => {
        if (isTagNode) {
          state.activeTagFilter = node.title;
          state.selectedNoteId = null;
          window.switchView('view-vault');
        } else {
          const cleanId = Number(String(node.id).replace(/^doc_/, ''));
          state.activeTagFilter = '';
          window.switchView('view-vault');
          if (cleanId) {
            await selectNote(cleanId);
          }
        }
      };
    }
  }

  function runSimulation() {
    if (state.currentView !== 'view-graph') {
      graphAnimFrame = null;
      return;
    }

    // Fisica: Repulsione fra nodi
    const kRepulse = 800;
    for (let i = 0; i < graphNodes.length; i++) {
      for (let j = i + 1; j < graphNodes.length; j++) {
        const n1 = graphNodes[i];
        const n2 = graphNodes[j];
        let dx = n2.x - n1.x;
        let dy = n2.y - n1.y;
        let dist = Math.sqrt(dx * dx + dy * dy) || 1;
        if (dist < 250) {
          let force = kRepulse / (dist * dist);
          let fx = (dx / dist) * force;
          let fy = (dy / dist) * force;
          n1.vx -= fx;
          n1.vy -= fy;
          n2.vx += fx;
          n2.vy += fy;
        }
      }
    }

    // Fisica: Attrazione archi (Molla)
    const kSpring = 0.04;
    const restLength = 90;
    graphEdges.forEach(e => {
      let dx = e.target.x - e.source.x;
      let dy = e.target.y - e.source.y;
      let dist = Math.sqrt(dx * dx + dy * dy) || 1;
      let force = (dist - restLength) * kSpring * (e.similarity || 0.5);
      let fx = (dx / dist) * force;
      let fy = (dy / dist) * force;
      e.source.vx += fx;
      e.source.vy += fy;
      e.target.vx -= fx;
      e.target.vy -= fy;
    });

    // Smorzamento e Centratura
    const damping = 0.85;
    const centerAttract = 0.005;
    let totalEnergy = 0;
    graphNodes.forEach(n => {
      if (n !== draggedNode) {
        n.vx -= n.x * centerAttract;
        n.vy -= n.y * centerAttract;
        n.vx *= damping;
        n.vy *= damping;
        n.x += n.vx;
        n.y += n.vy;
        totalEnergy += Math.abs(n.vx) + Math.abs(n.vy);
      }
    });

    drawGraph();
    graphSimTicks += 1;

    // Ferma il loop quando la simulazione si e' stabilizzata per risparmiare CPU
    if (!draggedNode && graphSimTicks > 40 && totalEnergy < 0.08 * Math.max(1, graphNodes.length)) {
      graphAnimFrame = null;
      return;
    }
    graphAnimFrame = requestAnimationFrame(runSimulation);
  }

  function drawGraph() {
    if (!ctx || !canvas) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.save();
    ctx.translate(transform.x, transform.y);
    ctx.scale(transform.scale, transform.scale);

    // Disegna tutti gli archi in un unico path (molto piu' veloce)
    ctx.lineWidth = 1;
    ctx.strokeStyle = state.theme === 'dark' ? 'rgba(255, 255, 255, 0.12)' : 'rgba(0, 0, 0, 0.12)';
    ctx.beginPath();
    graphEdges.forEach(e => {
      ctx.moveTo(e.source.x, e.source.y);
      ctx.lineTo(e.target.x, e.target.y);
    });
    ctx.stroke();

    // Disegna nodi
    const colors = {
      pdf: '#f59e0b',
      web: '#06b6d4',
      text: '#a855f7',
      tag: '#6366f1',
    };

    graphNodes.forEach(n => {
      const isSearchMatch = graphSearchQuery && (n.title || '').toLowerCase().includes(graphSearchQuery);
      ctx.beginPath();
      ctx.arc(n.x, n.y, isSearchMatch ? n.radius + 3 : n.radius, 0, 2 * Math.PI);
      ctx.fillStyle = colors[n.type] || '#6366f1';
      ctx.fill();

      if (isSearchMatch) {
        ctx.strokeStyle = '#facc15';
        ctx.lineWidth = 3;
        ctx.stroke();
      } else if (n === hoveredNode || n === draggedNode) {
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 2.5;
        ctx.stroke();
      }

      // Etichette testo
      ctx.font = '11px -apple-system, sans-serif';
      ctx.fillStyle = state.theme === 'dark' ? '#f3f4f6' : '#111827';
      ctx.textAlign = 'center';
      const truncated = n.title.length > 20 ? n.title.substring(0, 18) + '...' : n.title;
      ctx.fillText(truncated, n.x, n.y + n.radius + 14);
    });

    ctx.restore();
  }

  // --- VISTA 4: CHAT RAG & CITAZIONI VERIFICATE ---
  async function loadTagsForChat() {
    const select = document.getElementById('chat-tag-filter');
    if (!select) return;
    try {
      const res = await fetch('/api/tags');
      const tagsData = await res.json();
      const tags = Array.isArray(tagsData) ? tagsData : (tagsData.tags || []);
      select.innerHTML = '<option value="">Tutti i Tag</option>';
      tags.forEach(t => {
        const name = typeof t === 'string' ? t : t.name;
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = `#${name}`;
        select.appendChild(opt);
      });
    } catch (e) {
      console.warn('Errore tags chat:', e);
    }
  }

  function initChat() {
    const chatInput = document.getElementById('chat-input');
    const btnSend = document.getElementById('btn-send-chat');
    const messagesBox = document.getElementById('chat-messages');
    const btnExportPdf = document.getElementById('btn-export-pdf');
    const btnClearChat = document.getElementById('btn-clear-chat');
    const suggestions = document.querySelectorAll('.suggestion-chip');
    let isSendingChat = false;

    if (btnClearChat) {
      btnClearChat.addEventListener('click', () => {
        state.chatHistory = [];
        if (messagesBox) {
          messagesBox.innerHTML = `
            <div class="chat-bubble assistant-bubble">
              <div class="bubble-header"><span class="sender-name">Second Brain Assistant</span></div>
              <div class="bubble-content">
                Conversazione azzerata. Fai una nuova domanda per esplorare la tua base di conoscenza.
              </div>
            </div>
          `;
        }
        showToast('Nuova conversazione avviata', 'info', 2200);
      });
    }

    // Export PDF
    if (btnExportPdf) {
      btnExportPdf.addEventListener('click', () => {
        window.location.href = '/api/export/pdf';
      });
    }

    // Suggerimenti rapidi
    suggestions.forEach(chip => {
      chip.addEventListener('click', () => {
        if (chatInput) {
          chatInput.value = chip.textContent;
          sendChatMessage();
        }
      });
    });

    // Invio con Invio (Shift+Invio per a capo)
    if (chatInput) {
      chatInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          sendChatMessage();
        }
      });
    }

    if (btnSend) {
      btnSend.addEventListener('click', sendChatMessage);
    }

    async function sendChatMessage() {
      if (isSendingChat) return;
      const text = chatInput.value.trim();
      if (!text) return;

      isSendingChat = true;
      if (btnSend) btnSend.disabled = true;
      chatInput.value = '';
      appendUserMessage(text);

      const tagFilter = document.getElementById('chat-tag-filter')?.value || '';
      const sourceFilter = document.getElementById('chat-source-filter')?.value || '';

      const loadingBubble = appendAssistantLoading();

      try {
        const payload = {
          question: text,
          tag_filter: tagFilter,
          source_type: sourceFilter,
          history: state.chatHistory,
        };

        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });

        const data = await res.json();
        loadingBubble.remove();

        if (res.ok) {
          const ansText = data.answer_md || data.answer || '';
          appendAssistantMessage(ansText, data.citations || []);
          state.chatHistory.push({ role: 'user', content: text });
          state.chatHistory.push({ role: 'assistant', content: ansText });
        } else {
          appendErrorMessage(`Errore: ${data.detail || 'Impossibile completare la risposta'}`);
        }
      } catch (e) {
        loadingBubble.remove();
        appendErrorMessage(`Errore di connessione: ${e.message}`);
      } finally {
        isSendingChat = false;
        if (btnSend) btnSend.disabled = false;
      }
    }

    function appendUserMessage(text) {
      const bubble = document.createElement('div');
      bubble.className = 'chat-bubble user-bubble';
      bubble.innerHTML = `
        <div class="bubble-header"><span class="sender-name">Tu</span></div>
        <div class="bubble-content">${escapeHtml(text)}</div>
      `;
      messagesBox.appendChild(bubble);
      messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function appendAssistantLoading() {
      const bubble = document.createElement('div');
      bubble.className = 'chat-bubble assistant-bubble';
      bubble.innerHTML = `
        <div class="bubble-header"><span class="sender-name">Second Brain Assistant</span></div>
        <div class="thinking-indicator">
          <div class="thinking-spinner" aria-hidden="true"></div>
          <div class="thinking-text-group">
            <div class="thinking-title">
              Elaborazione in corso con ${escapeHtml(getActiveLlmLabel())}
              <span class="thinking-dots"><span>.</span><span>.</span><span>.</span></span>
            </div>
            <div class="thinking-sub">Ricerca semantica nelle fonti e sintesi della risposta...</div>
          </div>
        </div>
      `;
      messagesBox.appendChild(bubble);
      messagesBox.scrollTop = messagesBox.scrollHeight;
      return bubble;
    }

    function appendAssistantMessage(answer, citations) {
      const bubble = document.createElement('div');
      bubble.className = 'chat-bubble assistant-bubble';

      let citationsHtml = '';
      if (citations && citations.length > 0) {
        citationsHtml = `
          <div class="chat-citations">
            <span style="font-size:11px; font-weight:600; color:var(--text-faint);">CITAZIONI VERIFICATE:</span>
            ${citations.map(c => `
              <div class="citation-chip" onclick="openCitationNote(${c.doc_id || c.note_id || c.source_id})">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
                  <polyline points="14 2 14 8 20 8"></polyline>
                </svg>
                <span><strong>[Fonte: ${escapeHtml(c.title || 'Documento')}${(c.page_num || c.page) ? ', Pag. ' + (c.page_num || c.page) : ''}]</strong></span>
              </div>
            `).join('')}
          </div>
        `;
      }

      bubble.innerHTML = `
        <div class="bubble-header"><span class="sender-name">Second Brain Assistant</span></div>
        <div class="bubble-content">${parseMarkdown(answer)}</div>
        ${citationsHtml}
      `;
      messagesBox.appendChild(bubble);
      messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function appendErrorMessage(errorText) {
      const bubble = document.createElement('div');
      bubble.className = 'chat-bubble assistant-bubble';
      bubble.innerHTML = `
        <div class="bubble-header"><span class="sender-name" style="color:#ef4444;">Errore</span></div>
        <div class="bubble-content" style="color:#ef4444;">${escapeHtml(errorText)}</div>
      `;
      messagesBox.appendChild(bubble);
      messagesBox.scrollTop = messagesBox.scrollHeight;
    }
  }

  window.openCitationNote = function (noteId) {
    if (!noteId) return;
    window.switchView('view-vault');
    setTimeout(() => selectNote(noteId), 200);
  };

  // --- UTILITY ---
  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatDate(isoStr) {
    if (!isoStr) return 'Recente';
    try {
      const d = new Date(isoStr);
      return d.toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit', year: 'numeric' });
    } catch {
      return isoStr;
    }
  }

  // --- INIZIALIZZAZIONE GLOBALE ---
  document.addEventListener('DOMContentLoaded', () => {
    initTheme();
    initNavigation();
    initIngestionView();
    initVaultFilters();
    initEditModal();
    initChat();

    updateStatus();
    loadNotes().then(() => {
      const reqView = new URLSearchParams(window.location.search).get('view');
      if (reqView && window.switchView) {
        window.switchView(reqView);
        if (reqView === 'view-vault' && state.notes && state.notes.length > 0 && !state.selectedNoteId) {
          selectNote(state.notes[0].id);
        }
      }
    });
    setInterval(updateStatus, 15000); // Polling status ogni 15 secondi
  });
})();
