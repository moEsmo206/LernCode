(() => {
  const $ = (selector) => document.querySelector(selector);
  const setupView = $("#setup-view");
  const learningView = $("#learning-view");
  const explorerView = $(".workspace");
  const topicInput = $("#topic-input");
  const sourceInput = $("#source-path");
  const modeInput = $("#learning-mode");
  const setupStatus = $("#setup-status");
  const dialog = $("#end-session-dialog");
  const queryTopic = new URLSearchParams(window.location.search).get("topic");
  let content = null;
  let currentLesson = 0;
  let completedLessons = [];
  let answers = {};
  let feedback = {};
  let knowledgeTests = {};
  let programmingResults = {};
  let passRatio = 0.6;
  let animationTimer = null;
  let animationIndex = 0;
  let animationPlaying = true;
  let saveTimer = null;

  async function api(url, options = {}) {
    const response = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Anfrage fehlgeschlagen (${response.status})`);
    return data;
  }

  function showSetup(message = "", isError = false) {
    setupView.classList.remove("hidden");
    learningView.classList.add("hidden");
    explorerView.classList.add("hidden");
    setupStatus.textContent = message;
    setupStatus.className = isError ? "error-text" : "muted";
  }

  async function loadSettings() {
    try {
      const data = await api("/api/start-config");
      renderSourceFolders(data.source_folders, data.settings.source_path);
      topicInput.value = data.settings.topic;
      modeInput.value = data.settings.learning_mode;
      renderSavedTopics(data.topics);
    } catch (error) {
      showSetup(error.message, true);
    }
  }

  function renderSourceFolders(folders, selectedPath) {
    sourceInput.replaceChildren();
    for (const folder of folders) {
      const option = document.createElement("option");
      option.value = folder.path;
      option.textContent = folder.label;
      sourceInput.append(option);
    }
    if (!folders.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "Keine Projektordner in Code/ gefunden";
      sourceInput.append(option);
      sourceInput.disabled = true;
      return;
    }
    sourceInput.disabled = false;
    sourceInput.value = folders.some((folder) => folder.path === selectedPath)
      ? selectedPath
      : folders[0].path;
  }

  function renderSavedTopics(topics) {
    const container = $("#saved-topics-list");
    container.replaceChildren();
    if (!topics.length) {
      container.innerHTML = '<span class="muted">Noch keine Themen gespeichert.</span>';
      return;
    }
    for (const item of topics) {
      const row = document.createElement("div");
      row.className = "saved-topic";
      const text = document.createElement("div");
      const title = document.createElement("span");
      title.className = "saved-topic-title";
      title.textContent = item.topic;
      const info = document.createElement("span");
      info.className = "saved-topic-info";
      info.textContent = `${item.mode === "theory" ? "Theorie" : "Code"} · ${item.completed}/${item.lesson_count} Lektionen abgeschlossen`;
      text.append(title, info);
      const open = document.createElement("button");
      open.className = "secondary-button";
      open.textContent = "Öffnen";
      open.addEventListener("click", () => openTopic(item.topic));
      row.append(text, open);
      container.append(row);
    }
  }

  async function saveSettings() {
    const settings = {
      source_path: sourceInput.value.trim(),
      topic: topicInput.value.trim(),
      learning_mode: modeInput.value,
    };
    const saved = await api("/api/start-config", {
      method: "PUT",
      body: JSON.stringify(settings),
    });
    topicInput.value = saved.topic;
    sourceInput.value = saved.source_path;
    setupStatus.textContent = "Einstellungen lokal in start.json gespeichert.";
    setupStatus.className = "success-text";
  }

  async function generateAndOpen(event) {
    if (event) event.preventDefault();
    const button = $("#generate-learning");
    button.disabled = true;
    setupStatus.textContent = "Einstellungen werden gespeichert …";
    setupStatus.className = "muted";
    try {
      await saveSettings();
      setupStatus.textContent = "Lerninhalt wird lokal generiert oder aus dem gespeicherten Kurs geladen …";
      const result = await api("/api/learning/generate", {
        method: "POST",
        body: JSON.stringify({ topic: topicInput.value.trim() }),
      });
      await showLearning(result.content);
      await loadSettings();
    } catch (error) {
      showSetup(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function openTopic(topic) {
    setupStatus.textContent = `„${topic}“ wird geöffnet …`;
    setupStatus.className = "muted";
    try {
      const result = await api("/api/learning/generate", {
        method: "POST",
        body: JSON.stringify({ topic }),
      });
      topicInput.value = topic;
      await showLearning(result.content);
    } catch (error) {
      showSetup(error.message, true);
    }
  }

  async function showLearning(learning) {
    content = learning;
    const saved = learning.progress || {};
    currentLesson = Math.min(saved.current_lesson || 0, learning.lessons.length - 1);
    completedLessons = saved.completed_lessons || [];
    answers = saved.answers || {};
    feedback = saved.feedback || {};
    knowledgeTests = saved.knowledge_tests || {};
    programmingResults = saved.programming_tasks || {};
    topicInput.value = learning.topic;
    window.dispatchEvent(new CustomEvent("learning-topic-selected", { detail: learning.topic }));
    setupView.classList.add("hidden");
    explorerView.classList.add("hidden");
    learningView.classList.remove("hidden");
    $("#go-learning").disabled = false;
    $("#learning-topic-title").textContent = learning.topic;
    $("#learning-meta").textContent = `${learning.mode === "theory" ? "Theorie" : "Code"} · ${learning.lessons.length} Lektionen`;
    renderLessonList();
    renderLesson();
  }

  function renderLessonList() {
    const list = $("#lesson-list");
    list.replaceChildren();
    for (const [index, lesson] of content.lessons.entries()) {
      const button = document.createElement("button");
      button.className = "lesson-list-item";
      if (index === currentLesson) button.classList.add("active");
      if (completedLessons.includes(index)) button.classList.add("completed");
      const bullet = document.createElement("span");
      bullet.className = "lesson-bullet";
      bullet.textContent = completedLessons.includes(index) ? "✓" : `${index + 1}.`;
      const title = document.createElement("span");
      title.textContent = lesson.title;
      button.append(bullet, title);
      button.addEventListener("click", () => selectLesson(index));
      list.append(button);
    }
    const count = content.lessons.length;
    const percent = count ? Math.round((completedLessons.length / count) * 100) : 0;
    $("#lesson-progress-bar").style.width = `${percent}%`;
    $("#lesson-progress-label").textContent = `${completedLessons.length} von ${count} Lektionen verstanden`;
  }

  function renderAnimation(steps) {
    if (animationTimer) window.clearInterval(animationTimer);
    const stage = $("#animation-stage");
    stage.replaceChildren();
    animationIndex = 0;
    const visibleSteps = steps.length ? steps.slice(0, 5) : ["Begriff", "Zusammenhang", "Anwendung"];
    visibleSteps.forEach((step, index) => {
      if (index) {
        const arrow = document.createElement("span");
        arrow.className = "animation-arrow";
        arrow.textContent = "→";
        stage.append(arrow);
      }
      const block = document.createElement("div");
      block.className = "animation-step";
      block.textContent = step;
      stage.append(block);
    });
    const blocks = [...stage.querySelectorAll(".animation-step")];
    const update = () => {
      blocks.forEach((block, index) => block.classList.toggle("active", index === animationIndex));
      $("#animation-caption").textContent = visibleSteps[animationIndex];
      animationIndex = (animationIndex + 1) % blocks.length;
    };
    update();
    animationTimer = window.setInterval(() => {
      if (animationPlaying) update();
    }, 1900);
  }

  function renderLesson() {
    if (!content || !content.lessons.length) return;
    const lesson = content.lessons[currentLesson];
    $("#lesson-counter").textContent = `LEKTION ${currentLesson + 1} / ${content.lessons.length}`;
    $("#lesson-title").textContent = lesson.title;
    $("#lesson-summary").textContent = lesson.summary;
    $("#lesson-explanation").textContent = lesson.content;
    $("#lesson-example").textContent = lesson.example || "Für diese Lektion gibt es kein separates Codebeispiel.";
    $("#lesson-exercise").textContent = lesson.exercise || lesson.quiz || "Erkläre die wichtigsten Punkte dieser Lektion mit eigenen Worten.";
    $("#lesson-answer").value = answers[String(currentLesson)] || "";
    $("#answer-feedback").textContent = feedback[String(currentLesson)] || "";
    $("#answer-feedback").classList.toggle("hidden", !feedback[String(currentLesson)]);
    $("#answer-status").textContent = "";
    $("#submit-lesson-status").textContent = "";
    $("#previous-lesson").disabled = currentLesson === 0;
    $("#next-lesson").textContent = currentLesson === content.lessons.length - 1 ? "Fertig" : "Weiter →";
    $("#lesson-finish").textContent = completedLessons.includes(currentLesson) ? "Als offen markieren" : "Als verstanden markieren";
    $("#animation-panel").classList.toggle("hidden", content.mode !== "theory");
    renderAnimation(lesson.animation_steps || []);
    renderKnowledgeTest(lesson);
    renderProgrammingTasks(lesson);
    renderLessonAssessment(lesson);
    loadAttempts(currentLesson);
    renderLessonList();
  }

  function renderKnowledgeTest(lesson) {
    const section = $("#knowledge-test");
    const container = $("#knowledge-test-questions");
    const questions = Array.isArray(lesson.knowledge_test) ? lesson.knowledge_test : [];
    container.replaceChildren();
    $("#knowledge-test-status").textContent = "";
    section.classList.toggle("hidden", !questions.length);
    if (!questions.length) return;

    const saved = knowledgeTests[String(currentLesson)];
    const results = new Map((saved?.results || []).map((item) => [item.question_id, item]));
    questions.forEach((question, index) => {
      const result = results.get(question.id);
      const fieldset = document.createElement("fieldset");
      fieldset.className = "knowledge-question";
      fieldset.dataset.questionId = question.id;
      if (result) fieldset.classList.add(result.correct ? "is-correct" : "is-wrong");
      const legend = document.createElement("legend");
      legend.textContent = `${index + 1}. ${question.question}`;
      fieldset.append(legend);
      if (question.source_example) {
        const example = document.createElement("pre");
        example.textContent = question.source_example;
        fieldset.append(example);
      }
      for (const option of question.options || []) {
        const label = document.createElement("label");
        label.className = "knowledge-option";
        const input = document.createElement("input");
        input.type = "radio";
        input.name = `knowledge-${currentLesson}-${question.id}`;
        input.value = option.id;
        input.checked = saved?.answers?.[question.id] === option.id;
        const text = document.createElement("span");
        text.textContent = option.text;
        if (result && option.id === result.correct_option) label.classList.add("correct-option");
        if (result && !result.correct && option.id === result.chosen_option) label.classList.add("wrong-choice");
        label.append(input, text);
        fieldset.append(label);
      }
      if (result) {
        const note = document.createElement("p");
        note.className = "knowledge-feedback";
        const verdict = result.correct ? "Richtig." : result.answered ? "Leider falsch." : "Nicht beantwortet.";
        note.textContent = `${verdict} ${result.feedback}`.trim();
        fieldset.append(note);
      }
      container.append(fieldset);
    });
    if (saved) {
      $("#knowledge-test-status").textContent = `Ergebnis: ${saved.score} von ${saved.max_score} Punkten`;
      $("#knowledge-test-status").className = saved.score === saved.max_score ? "success-text" : "muted";
    }
  }

  async function checkKnowledgeTest() {
    const lesson = content.lessons[currentLesson];
    const questions = lesson.knowledge_test || [];
    const chosen = {};
    for (const question of questions) {
      const selected = document.querySelector(`input[name="knowledge-${currentLesson}-${CSS.escape(question.id)}"]:checked`);
      if (selected) chosen[question.id] = selected.value;
    }
    const status = $("#knowledge-test-status");
    if (Object.keys(chosen).length < questions.length) {
      status.textContent = "Bitte beantworte zuerst alle Fragen.";
      status.className = "error-text";
      return;
    }
    const button = $("#check-knowledge-test");
    const lessonIndex = currentLesson;
    button.disabled = true;
    status.textContent = "Wird ausgewertet …";
    status.className = "muted";
    try {
      const result = await api("/api/learning/knowledge-test", {
        method: "POST",
        body: JSON.stringify({ topic: content.topic, lesson_index: lessonIndex, answers: chosen }),
      });
      knowledgeTests[String(lessonIndex)] = { answers: chosen, ...result };
      if (lessonIndex === currentLesson) {
        renderKnowledgeTest(lesson);
        renderLessonAssessment(lesson);
      }
      loadAttempts(lessonIndex);
    } catch (error) {
      status.textContent = error.message;
      status.className = "error-text";
    } finally {
      button.disabled = false;
    }
  }

  function renderProgrammingTasks(lesson) {
    const section = $("#programming-tasks");
    const list = $("#programming-task-list");
    const tasks = (lesson.programming_tasks || []).filter((task) => Array.isArray(task.criteria));
    list.replaceChildren();
    section.classList.toggle("hidden", !tasks.length);
    const savedForLesson = programmingResults[String(currentLesson)] || {};
    tasks.forEach((task, index) => {
      const saved = savedForLesson[task.id];
      const results = new Map((saved?.results || []).map((item) => [item.check_id, item]));
      const box = document.createElement("div");
      box.className = "programming-task";
      if (saved) box.classList.add(saved.score === saved.max_score ? "is-correct" : "is-wrong");
      const title = document.createElement("h3");
      title.textContent = `Aufgabe ${index + 1} (${task.max_points} Punkte)`;
      const prompt = document.createElement("p");
      prompt.textContent = task.prompt;
      const criteria = document.createElement("ul");
      criteria.className = "programming-criteria";
      for (const criterion of task.criteria) {
        const item = document.createElement("li");
        const result = results.get(criterion.id);
        const mark = result ? (result.passed ? "✓ " : "✗ ") : "";
        item.textContent = `${mark}${criterion.description} (${criterion.points} P.)`;
        if (result) item.className = result.passed ? "passed" : "failed";
        criteria.append(item);
      }
      const editor = document.createElement("textarea");
      editor.spellcheck = false;
      editor.dataset.taskId = task.id;
      editor.placeholder = task.language ? `Dein ${task.language}-Code …` : "Dein Code …";
      editor.value = saved ? saved.code : task.starter_code || "";
      const actions = document.createElement("div");
      actions.className = "practice-actions";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "primary-button";
      button.textContent = "Code auswerten";
      const status = document.createElement("span");
      if (saved) {
        status.textContent = `Ergebnis: ${saved.score} von ${saved.max_score} Punkten`;
        status.className = saved.score === saved.max_score ? "success-text" : "muted";
      } else {
        status.className = "muted";
      }
      button.addEventListener("click", () => checkProgrammingTask(lesson, task, editor, button, status));
      actions.append(button, status);
      box.append(title, prompt, criteria, editor, actions);
      list.append(box);
    });
  }

  async function checkProgrammingTask(lesson, task, editor, button, status) {
    const code = editor.value;
    if (!code.trim()) {
      status.textContent = "Schreibe zuerst Code.";
      status.className = "error-text";
      return;
    }
    const lessonIndex = currentLesson;
    button.disabled = true;
    status.textContent = "Wird ausgewertet …";
    status.className = "muted";
    try {
      const result = await api("/api/learning/programming-task", {
        method: "POST",
        body: JSON.stringify({ topic: content.topic, lesson_index: lessonIndex, task_id: task.id, code }),
      });
      const key = String(lessonIndex);
      programmingResults[key] = { ...(programmingResults[key] || {}), [task.id]: { code, ...result } };
      if (lessonIndex === currentLesson) {
        renderProgrammingTasks(lesson);
        renderLessonAssessment(lesson);
      }
      loadAttempts(lessonIndex);
    } catch (error) {
      status.textContent = error.message;
      status.className = "error-text";
      button.disabled = false;
    }
  }

  function renderLessonAssessment(lesson) {
    const section = $("#lesson-assessment");
    const overview = lesson.assessment;
    section.classList.toggle("hidden", !overview);
    if (!overview) return;
    const key = String(currentLesson);
    const knowledge = knowledgeTests[key];
    const submissions = programmingResults[key] || {};
    const tasks = lesson.programming_tasks || [];
    const done = tasks.filter((task) => submissions[task.id]);
    const knowledgeScore = knowledge ? knowledge.score : 0;
    const programmingScore = done.reduce((sum, task) => sum + submissions[task.id].score, 0);
    const total = knowledgeScore + programmingScore;
    const complete = Boolean(knowledge) && done.length === tasks.length;
    const passed = complete && overview.max_points > 0 && total >= passRatio * overview.max_points;
    $("#lesson-assessment-summary").textContent =
      `Wissenstest: ${knowledge ? `${knowledgeScore} / ${overview.knowledge_test.max_points}` : "offen"} · ` +
      `Programmieraufgaben: ${programmingScore} / ${overview.programming_tasks.max_points} ` +
      `(${done.length} von ${tasks.length} ausgewertet) · ` +
      `Gesamt: ${total} / ${overview.max_points} Punkte · ` +
      (complete ? (passed ? "bestanden" : "nicht bestanden") : "noch nicht vollständig");
    $("#lesson-assessment-summary").className = complete ? (passed ? "success-text" : "error-text") : "";
  }

  const STATUS_TEXT = { passed: "bestanden", failed: "nicht bestanden", incomplete: "unvollständig", partial: "Teilabgabe" };
  const KIND_TEXT = { lesson: "Gesamtabgabe", knowledge_test: "Wissenstest", programming_task: "Programmieraufgabe" };

  async function loadAttempts(lessonIndex) {
    const list = $("#attempt-history");
    try {
      const data = await api(`/api/learning/attempts?topic=${encodeURIComponent(content.topic)}&lesson_index=${lessonIndex}`);
      if (lessonIndex !== currentLesson) return;
      if (passRatio !== data.pass_ratio) {
        passRatio = data.pass_ratio;
        renderLessonAssessment(content.lessons[lessonIndex]);
      }
      list.replaceChildren();
      const attempts = data.attempts.slice().reverse();
      if (!attempts.length) {
        const empty = document.createElement("li");
        empty.className = "muted";
        empty.textContent = "Noch keine Versuche.";
        list.append(empty);
        return;
      }
      for (const attempt of attempts) {
        const item = document.createElement("li");
        const time = new Date(attempt.submitted_at).toLocaleString("de-DE");
        const parts = [];
        if (attempt.knowledge_test) parts.push(`Wissenstest ${attempt.knowledge_test.score}/${attempt.knowledge_test.max_score}`);
        for (const [taskId, result] of Object.entries(attempt.programming_tasks || {})) {
          parts.push(`${taskId} ${result.score}/${result.max_score}`);
        }
        item.textContent = `Versuch ${attempt.attempt} · ${time} · ${KIND_TEXT[attempt.kind] || attempt.kind} · ` +
          `${parts.join(", ")} · ${attempt.score}/${attempt.max_score} Punkte · ${STATUS_TEXT[attempt.status] || attempt.status}`;
        if (attempt.status === "passed" || attempt.status === "failed") item.className = attempt.status;
        list.append(item);
      }
    } catch (error) {
      list.replaceChildren();
      const item = document.createElement("li");
      item.className = "error-text";
      item.textContent = error.message;
      list.append(item);
    }
  }

  async function submitLesson() {
    const lesson = content.lessons[currentLesson];
    const status = $("#submit-lesson-status");
    const answersChosen = {};
    for (const question of lesson.knowledge_test || []) {
      const selected = document.querySelector(`input[name="knowledge-${currentLesson}-${CSS.escape(question.id)}"]:checked`);
      if (selected) answersChosen[question.id] = selected.value;
    }
    const programs = {};
    for (const editor of document.querySelectorAll("#programming-task-list textarea")) {
      programs[editor.dataset.taskId] = editor.value;
    }
    const lessonIndex = currentLesson;
    const button = $("#submit-lesson");
    button.disabled = true;
    status.textContent = "Abgabe wird ausgewertet …";
    status.className = "muted";
    try {
      const result = await api("/api/learning/submission", {
        method: "POST",
        body: JSON.stringify({ topic: content.topic, lesson_index: lessonIndex, answers: answersChosen, programs }),
      });
      const key = String(lessonIndex);
      knowledgeTests[key] = result.knowledge_test;
      programmingResults[key] = { ...(programmingResults[key] || {}), ...result.programming_tasks };
      if (lessonIndex === currentLesson) {
        renderKnowledgeTest(lesson);
        renderProgrammingTasks(lesson);
        renderLessonAssessment(lesson);
        status.textContent = `Versuch ${result.attempt.attempt}: ${result.attempt.score} von ${result.attempt.max_score} Punkten – ${STATUS_TEXT[result.attempt.status]}`;
        status.className = result.attempt.status === "passed" ? "success-text" : "error-text";
      }
      loadAttempts(lessonIndex);
    } catch (error) {
      status.textContent = error.message;
      status.className = "error-text";
    } finally {
      button.disabled = false;
    }
  }

  async function persistProgress() {
    if (!content) return;
    const answer = $("#lesson-answer").value;
    answers[String(currentLesson)] = answer;
    try {
      await api("/api/learning/progress", {
        method: "PUT",
        body: JSON.stringify({
          topic: content.topic,
          current_lesson: currentLesson,
          completed_lessons: completedLessons,
          answer,
        }),
      });
      $("#answer-status").textContent = "Lokal gespeichert";
      $("#answer-status").className = "success-text";
    } catch (error) {
      $("#answer-status").textContent = error.message;
      $("#answer-status").className = "error-text";
    }
  }

  function queueProgressSave() {
    answers[String(currentLesson)] = $("#lesson-answer").value;
    if (saveTimer) window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(persistProgress, 500);
  }

  async function selectLesson(index) {
    if (index === currentLesson || index < 0 || index >= content.lessons.length) return;
    if (saveTimer) window.clearTimeout(saveTimer);
    await persistProgress();
    currentLesson = index;
    await persistProgress();
    renderLesson();
  }

  async function toggleCompleted() {
    if (completedLessons.includes(currentLesson)) {
      completedLessons = completedLessons.filter((item) => item !== currentLesson);
    } else {
      completedLessons.push(currentLesson);
    }
    await persistProgress();
    renderLesson();
  }

  async function checkAnswer() {
    const answer = $("#lesson-answer").value.trim();
    if (!answer) {
      $("#answer-status").textContent = "Schreibe zuerst eine Antwort oder Erklärung.";
      $("#answer-status").className = "error-text";
      return;
    }
    const button = $("#check-answer");
    button.disabled = true;
    $("#answer-status").textContent = "Tutor prüft deine Antwort …";
    try {
      const result = await api("/api/learning/check", {
        method: "POST",
        body: JSON.stringify({ topic: content.topic, lesson_index: currentLesson, answer }),
      });
      answers[String(currentLesson)] = answer;
      feedback[String(currentLesson)] = result.feedback;
      $("#answer-feedback").textContent = result.feedback;
      $("#answer-feedback").classList.remove("hidden");
      $("#answer-status").textContent = "Antwort und Rückmeldung lokal gespeichert.";
      $("#answer-status").className = "success-text";
      await persistProgress();
    } catch (error) {
      $("#answer-status").textContent = error.message;
      $("#answer-status").className = "error-text";
    } finally {
      button.disabled = false;
    }
  }

  async function finishSession(event) {
    event.preventDefault();
    if (event.submitter && event.submitter.value === "cancel") {
      dialog.close();
      return;
    }
    const choice = $("#end-session-choice").value;
    if (choice === "save") await persistProgress();
    try {
      await api("/api/session/close", {
        method: "POST",
        body: JSON.stringify({ save_progress: choice === "save" }),
      });
      dialog.close();
      if (window.opener) {
        window.close();
      } else {
        showSetup("Sitzung beendet. Du kannst den lokalen Server jetzt mit Ctrl+C stoppen.");
      }
    } catch (error) {
      setupStatus.textContent = error.message;
      setupStatus.className = "error-text";
      dialog.close();
    }
  }

  $("#start-config-form").addEventListener("submit", generateAndOpen);
  $("#save-settings").addEventListener("click", async () => {
    try {
      await saveSettings();
      await loadSettings();
    } catch (error) {
      setupStatus.textContent = error.message;
      setupStatus.className = "error-text";
    }
  });
  $("#go-start").addEventListener("click", async () => {
    if (content) await persistProgress();
    showSetup();
  });
  $("#go-learning").addEventListener("click", () => {
    if (!content) return;
    setupView.classList.add("hidden");
    explorerView.classList.add("hidden");
    learningView.classList.remove("hidden");
  });
  $("#go-explorer").addEventListener("click", async () => {
    if (content) await persistProgress();
    setupView.classList.add("hidden");
    learningView.classList.add("hidden");
    explorerView.classList.remove("hidden");
  });
  $("#end-session").addEventListener("click", () => dialog.showModal());
  dialog.querySelector("form").addEventListener("submit", finishSession);
  $("#lesson-answer").addEventListener("input", queueProgressSave);
  $("#lesson-finish").addEventListener("click", toggleCompleted);
  $("#check-answer").addEventListener("click", checkAnswer);
  $("#check-knowledge-test").addEventListener("click", checkKnowledgeTest);
  $("#submit-lesson").addEventListener("click", submitLesson);
  $("#previous-lesson").addEventListener("click", () => selectLesson(currentLesson - 1));
  $("#next-lesson").addEventListener("click", () => {
    if (currentLesson < content.lessons.length - 1) selectLesson(currentLesson + 1);
    else toggleCompleted();
  });
  $("#toggle-animation").addEventListener("click", (event) => {
    animationPlaying = !animationPlaying;
    event.currentTarget.textContent = animationPlaying ? "Animation pausieren" : "Animation abspielen";
  });
  window.addEventListener("learning-topic-selected", () => {
    $("#go-learning").disabled = false;
  });
  window.addEventListener("pagehide", () => {
    if (!content) return;
    const body = JSON.stringify({
      topic: content.topic,
      current_lesson: currentLesson,
      completed_lessons: completedLessons,
      answer: $("#lesson-answer").value,
    });
    navigator.sendBeacon("/api/learning/progress", new Blob([body], { type: "application/json" }));
  });

  loadSettings().then(() => {
    if (queryTopic) openTopic(queryTopic);
    else showSetup();
  });
})();
