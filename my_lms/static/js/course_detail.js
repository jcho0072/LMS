(function () {
  const header = document.querySelector("[data-course-id]");
  if (!header) return;

  const courseId = header.getAttribute("data-course-id");

  const els = {
    bar: document.getElementById("progress-bar"),
    text: document.getElementById("progress-text"),
    list: document.getElementById("lesson-list"),
    grade: document.getElementById("grade-badge"),
    status: document.getElementById("completion-badge"),
    alert: document.getElementById("course-alert"),
  };

  const setAlert = (msg, type = "info") => {
    els.alert.className = `alert alert-${type}`;
    els.alert.textContent = msg;
    els.alert.classList.remove("d-none");
  };

  const render = (course) => {
    const total = course.lessons.length || 1;
    const done = course.lessons.filter(l => l.completed).length;
    const pct = Math.round((done / total) * 100);

    // progress bar
    els.bar.style.width = pct + "%";
    els.text.textContent = `${done}/${total} lessons completed (${pct}%)`;

    // grade
    els.grade.textContent = `Grade: ${course.grade == null ? "—" : `${course.grade}%`}`;

    // status
    const isComplete = (done === total) && (course.grade != null && course.grade >= 50);
    els.status.textContent = `Status: ${isComplete ? "Completed" : "In Progress"}`;
    els.status.className = `badge rounded-pill ${isComplete ? "bg-success" : "bg-warning text-dark"}`;

    // lesson list
    els.list.innerHTML = "";
    course.lessons.forEach(l => {
      const li = document.createElement("li");
      li.className = "list-group-item d-flex justify-content-between align-items-center";
      li.innerHTML = `<span>${l.title}</span>
                      <span class="badge ${l.completed ? "bg-success" : "bg-secondary"}">
                        ${l.completed ? "Completed" : "Not completed"}
                      </span>`;
      els.list.appendChild(li);
    });

    if (!isComplete && course.grade != null && course.grade < 50) {
      setAlert("You need at least 50% to complete this course.", "warning");
    }
  };

  const load = async () => {
    try {
      const res = await window.api.get(`/api/courses/${courseId}/progress`);
      if (!res.ok) throw new Error("Failed request");
      const course = await res.json();
      render(course);
    } catch (e) {
      setAlert("Failed to load course progress. Please refresh.", "danger");
    }
  };

  load();
})();
