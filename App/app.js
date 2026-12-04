const state = {
  projects: [],
  project: null,
  path: null,
  content: "",
  extension: "",
  selectedCode: "",
  lastTestOutput: "",
  topic: new URLSearchParams(window.location.search).get("topic"),
};

const $ = (selector) => document.querySelector(selector);
const projectList = $("#project-list");
const globalMessage = $("#global-message");

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Anfrage fehlgeschlagen (${response.status})`);
  return data;
}

function setGlobalMessage(message = "", isError = false) {
  globalMessage.textContent = message;
  globalMessage.classList.toggle("error-text", isError);
}

function encodeQuery(value) {
  return encodeURIComponent(value);
}

function previewDocument(extension, content) {
  if (extension === ".css") {
    const csp = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; script-src \'none\'">';
    const safeCss = content.replace(/<\/style/gi, "<\\/style");
    return `${csp}<style>${safeCss}</style><main><h1>CSS-Vorschau</h1><p>Beispieltext für deine Styles</p><button>Demo-Button</button></main>`;
  }
  const csp = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">';
  return csp + content;
}

function progressPercent(project) {
  const count = project.total || 0;
  return count ? Math.round((project.completed / count) * 100) : 0;
}

function renderTree(entries, project, container) {
  for (const entry of entries) {
    if (entry.type === "directory") {
      const wrapper = document.createElement("div");
      wrapper.className = "tree-directory";
      const label = document.createElement("div");
      label.className = "tree-label";
      label.innerHTML = `<span class="tree-folder-icon">▸</span><span class="file-name"></span>`;
      label.querySelector(".file-name").textContent = entry.name;
      const children = document.createElement("div");
      children.className = "tree";
      renderTree(entry.children || [], project, children);
      label.addEventListener("click", () => {
        const hidden = children.classList.toggle("hidden");
        label.querySelector(".tree-folder-icon").textContent = hidden ? "▸" : "▾";
      });
      wrapper.append(label, children);
      container.append(wrapper);
      continue;
    }
    const label = document.createElement("div");
    label.className = "tree-label tree-file";
    label.dataset.path = entry.path;
    label.innerHTML = `<span class="file-glyph">◈</span><span class="file-name"></span>`;
    label.querySelector(".file-name").textContent = entry.name;
    label.addEventListener("click", () => openFile(project.name, entry.path));
    container.append(label);
  }
}

function renderProjects() {
  projectList.replaceChildren();
  if (!state.projects.length) {
    projectList.innerHTML = '<p class="muted empty">Keine Projekte gefunden. Lege einen Projektordner in Code/ ab.</p>';
    return;
  }
  for (const project of state.projects) {
    const wrapper = document.createElement("div");
    const heading = document.createElement("div");
    heading.className = "project-header";
    heading.innerHTML = '<span class="project-icon">▣</span><span class="project-name"></span>';
    heading.querySelector(".project-name").textContent = project.name;
    const track = document.createElement("div");
    track.className = "progress-track";
    track.innerHTML = `<span style="width:${progressPercent(project)}%"></span>`;
    const tree = document.createElement("div");
    tree.className = "tree";
    renderTree(project.tree, project, tree);
    heading.addEventListener("click", () => tree.classList.toggle("hidden"));
    wrapper.append(heading, track, tree);
    projectList.append(wrapper);
  }
  updateSelectedFile();
}

async function loadProjects() {
  try {
    const topicQuery = state.topic ? `?topic=${encodeQuery(state.topic)}` : "";
    state.projects = await api(`/api/projects${topicQuery}`);
    renderProjects();
    setGlobalMessage("");
  } catch (error) {
    projectList.innerHTML = `<p class="error-text empty"></p>`;
    projectList.querySelector("p").textContent = error.message;
    setGlobalMessage(error.message, true);
  }
}

function updateSelectedFile() {
  document.querySelectorAll(".tree-file").forEach((item) => {
    item.classList.toggle("selected", item.dataset.path === state.path);
  });
}

async function openFile(project, path) {
  try {
    const data = await api(`/api/file?project=${encodeQuery(project)}&path=${encodeQuery(path)}`);
    state.project = project;
    state.path = path;
    state.content = data.content;
    state.extension = data.extension;
    state.selectedCode = "";
    $("#selection-preview").textContent = "Noch kein Code markiert.";
    $("#note-comment").value = "";
    $("#note-status").textContent = "";
    $("#save-note").disabled = true;
    $("#breadcrumb").innerHTML = "";
    const projectPart = document.createElement("span");
    projectPart.textContent = `${project}  /  `;
    const filePart = document.createElement("strong");
    filePart.textContent = path;
    $("#breadcrumb").append(projectPart, filePart);
    $("#file-label").textContent = path;
    $("#line-count").textContent = `${data.content.split("\n").length} Zeilen`;
    $("#code-view").innerHTML = renderCode(data.content, data.extension);
    $("#code-container").classList.remove("hidden");
    $("#file-summary").classList.add("hidden");
    $("#status-select").disabled = false;
    $("#tutor-actions").classList.remove("hidden");
    $("#challenge-section").classList.remove("hidden");
    $("#chat-section").classList.remove("hidden");
    $("#notes-section").classList.remove("hidden");
    const hasPreview = [".html", ".htm", ".css"].includes(data.extension);
    $("#html-preview-section").classList.toggle("hidden", !hasPreview);
    if (hasPreview) {
      $("#html-preview").srcdoc = previewDocument(data.extension, data.content);
    }
    const topicQuery = state.topic ? `&topic=${encodeQuery(state.topic)}` : "";
    const progress = await api(`/api/progress?project=${encodeQuery(project)}&path=${encodeQuery(path)}${topicQuery}`);
    $("#status-select").value = progress.status || "offen";
    const result = progress.last_result;
    $("#last-result-section").classList.toggle("hidden", !result);
    if (result) {
      $("#last-result").textContent = result.content;
      $("#result-time").textContent = new Date(result.timestamp).toLocaleString();
    }
    renderQaHistory(progress.qa_history || []);
    $("#challenge-code").value = progress.challenge_code || "";
    const test = progress.last_test;
    state.lastTestOutput = test?.output || "";
    $("#terminal-output").textContent = test?.output || "Noch kein lokaler Test ausgeführt.";
    $("#run-status").textContent = test?.timestamp ? `Letzter Test ${new Date(test.timestamp).toLocaleString()}` : "";
    await loadNotes();
    updateSelectedFile();
    setGlobalMessage("");
  } catch (error) {
    setGlobalMessage(error.message, true);
  }
}

function renderQaHistory(history) {
  const container = $("#qa-history");
  container.replaceChildren();
  if (!history.length) {
    container.innerHTML = '<span class="muted">Noch kein Verlauf.</span>';
    return;
  }
  for (const item of [...history].reverse()) {
    const details = document.createElement("details");
    details.className = "qa-item";
    const summary = document.createElement("summary");
    summary.textContent = item.question || "Tutor-Antwort";
    const answer = document.createElement("p");
    answer.textContent = item.answer || "";
    details.append(summary, answer);
    container.append(details);
  }
}

function escapeHtml(text) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

function highlightLine(line, extension) {
  let html = escapeHtml(line);
  const protectedMarkup = [];
  const protect = (markup) => {
    protectedMarkup.push(markup);
    return "\u0000TOKEN\u0000";
  };
  const commentStarts = { ".py": "#", ".sh": "#", ".rb": "#", ".js": "//", ".ts": "//", ".cpp": "//", ".c": "//", ".css": "/*" };
  const commentStart = commentStarts[extension];
  if (commentStart) {
    const index = html.indexOf(commentStart);
    if (index >= 0) html = `${html.slice(0, index)}${protect(`<span class="syntax-comment">${html.slice(index)}</span>`)}`;
  }
  if (!protectedMarkup.length) {
    html = html.replace(/(&quot;.*?&quot;|&#39;.*?&#39;|`.*?`)/g, (value) => protect(`<span class="syntax-string">${value}</span>`));
    html = html.replace(/\b(\d+(?:\.\d+)?)\b/g, '<span class="syntax-number">$1</span>');
    html = html.replace(/\b(def|class|return|if|else|elif|for|while|in|import|from|as|try|except|finally|with|async|await|function|const|let|var|new|throw|catch|public|private|static|void|int|float|bool|true|false|null|None|self|this|print|console)\b/g, '<span class="syntax-keyword">$1</span>');
  }
  let tokenIndex = 0;
  html = html.replace(/\u0000TOKEN\u0000/g, () => protectedMarkup[tokenIndex++]);
  return html || " ";
}

function renderCode(content, extension) {
  return content.split("\n").map((line, index) =>
    `<span class="code-line"><span class="line-number">${index + 1}</span>${highlightLine(line, extension)}</span>`,
  ).join("");
}

function captureCodeSelection() {
  const selection = window.getSelection();
  if (!selection || !selection.toString().trim()) return;
  const codeView = $("#code-view");
  if (!codeView.contains(selection.anchorNode) || !codeView.contains(selection.focusNode)) return;
  state.selectedCode = selection.toString().trim();
  $("#selection-preview").textContent = state.selectedCode;
}

async function loadNotes() {
  const notes = await api(`/api/notes?project=${encodeQuery(state.project)}&path=${encodeQuery(state.path)}`);
  const container = $("#notes-list");
  container.replaceChildren();
  if (!notes.length) {
    container.textContent = "Noch keine Notizen.";
    container.className = "muted";
    return;
  }
  container.className = "";
  for (const note of notes) {
    const details = document.createElement("details");
    details.className = "note-item";
    const summary = document.createElement("summary");
    summary.textContent = note.filename;
    const content = document.createElement("pre");
    content.textContent = note.content;
    details.append(summary, content);
    container.append(details);
  }
}

async function saveNote() {
  if (!state.project || !state.path) return;
  const comment = $("#note-comment").value.trim();
  if (!comment) {
    $("#note-status").textContent = "Bitte schreibe zuerst einen Kommentar.";
    $("#note-status").className = "error-text";
    return;
  }
  try {
    const result = await api("/api/notes", {
      method: "POST",
      body: JSON.stringify({ project: state.project, path: state.path, selected_code: state.selectedCode, comment }),
    });
    $("#note-comment").value = "";
    $("#note-status").textContent = `Gespeichert: ${result.filename}`;
    $("#note-status").className = "success-text";
    await loadNotes();
  } catch (error) {
    $("#note-status").textContent = error.message;
    $("#note-status").className = "error-text";
  }
}

async function requestTutor(mode, message = "", code = "", terminalOutput = "") {
  if (!state.project || !state.path) return;
  const panel = $("#tutor-content");
  panel.classList.add("loading");
  setGlobalMessage("");
  try {
    const result = await api("/api/tutor", {
      method: "POST",
      body: JSON.stringify({
        project: state.project, path: state.path, mode, message, code, terminal_output: terminalOutput,
        topic: state.topic,
      }),
    });
    $("#last-result-section").classList.remove("hidden");
    $("#last-result").textContent = result.answer;
    $("#result-time").textContent = result.model;
    if (mode === "chat" || mode === "review") {
      const topicQuery = state.topic ? `&topic=${encodeQuery(state.topic)}` : "";
      const progress = await api(`/api/progress?project=${encodeQuery(state.project)}&path=${encodeQuery(state.path)}${topicQuery}`);
      renderQaHistory(progress.qa_history || []);
    }
  } catch (error) {
    setGlobalMessage(error.message, true);
    $("#last-result-section").classList.remove("hidden");
    $("#last-result").textContent = error.message;
  } finally {
    panel.classList.remove("loading");
    await loadProjects();
  }
}

async function runCode() {
  if (!state.project || !state.path) return;
  const code = $("#challenge-code").value;
  const extension = state.extension;
  const language = extension === ".py" ? "python" : [".js", ".mjs", ".cjs"].includes(extension) ? "javascript" : extension.slice(1);
  $("#run-code").disabled = true;
  $("#run-status").textContent = "Läuft …";
  let output;
  try {
    if ([".html", ".htm", ".css"].includes(extension)) {
      $("#html-preview-section").classList.remove("hidden");
      $("#html-preview").srcdoc = previewDocument(extension, code);
      output = "HTML/CSS-Vorschau wurde im isolierten iframe aktualisiert.";
    } else {
      const result = await api("/api/run", { method: "POST", body: JSON.stringify({ language, code }) });
      output = [result.message, result.stdout, result.stderr, result.exit_code === null ? "" : `Exit-Code: ${result.exit_code}`].filter(Boolean).join("\n");
      if (!result.supported) {
        const simulated = await api("/api/tutor", {
          method: "POST",
          body: JSON.stringify({
            project: state.project,
            path: state.path,
            mode: "simulate",
            message: result.message,
            code,
            topic: state.topic,
          }),
        });
        output += `\n\nKI-Dry-Run (keine echte Ausführung):\n${simulated.answer}`;
        $("#last-result-section").classList.remove("hidden");
        $("#last-result").textContent = simulated.answer;
        $("#result-time").textContent = simulated.model;
      }
    }
    state.lastTestOutput = output || "(keine Ausgabe)";
    $("#terminal-output").textContent = state.lastTestOutput;
    $("#run-status").textContent = "Test beendet";
    await api("/api/test-result", {
      method: "POST",
      body: JSON.stringify({
        project: state.project, path: state.path, mode: "test", code, terminal_output: state.lastTestOutput, topic: state.topic,
      }),
    });
  } catch (error) {
    state.lastTestOutput = error.message;
    $("#terminal-output").textContent = error.message;
    $("#run-status").textContent = "Fehler";
  } finally {
    $("#run-code").disabled = false;
  }
}

async function updateStatus(status) {
  if (!state.project || !state.path) return;
  try {
    await api("/api/status", {
      method: "PUT",
      body: JSON.stringify({ project: state.project, path: state.path, status, topic: state.topic }),
    });
    await loadProjects();
  } catch (error) {
    setGlobalMessage(error.message, true);
  }
}

$("#refresh-button").addEventListener("click", loadProjects);
window.addEventListener("learning-topic-selected", (event) => {
  state.topic = event.detail;
  loadProjects();
});
$("#collapse-sidebar").addEventListener("click", () => $(".workspace").classList.toggle("sidebar-collapsed"));
$("#collapse-tutor").addEventListener("click", () => $(".workspace").classList.toggle("tutor-collapsed"));
$("#status-select").addEventListener("change", (event) => updateStatus(event.target.value));
$("#save-note").addEventListener("click", saveNote);
$("#run-code").addEventListener("click", runCode);
$("#send-review").addEventListener("click", () => requestTutor("review", "Bitte prüfe meine Lösung.", $("#challenge-code").value, state.lastTestOutput));
$("#send-chat").addEventListener("click", () => {
  const input = $("#chat-message");
  if (!input.value.trim()) return;
  const message = input.value.trim();
  input.value = "";
  requestTutor("chat", message);
});
document.querySelectorAll(".mode-button").forEach((button) => {
  button.addEventListener("click", () => requestTutor(button.dataset.mode));
});
$("#code-view").addEventListener("mouseup", captureCodeSelection);
$("#code-view").addEventListener("keyup", captureCodeSelection);
$("#code-view").addEventListener("click", () => {
  $("#save-note").disabled = false;
});
$("#note-comment").addEventListener("input", () => {
  $("#save-note").disabled = !$("#note-comment").value.trim() || !state.path;
});
$("#code-view").addEventListener("mouseup", () => {
  $("#save-note").disabled = !state.path;
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && state.path) {
    event.preventDefault();
    saveNote();
  }
});

loadProjects();
