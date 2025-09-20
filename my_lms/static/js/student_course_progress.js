(function () {
  const header = document.querySelector("[data-course-id]");
  if (!header) return;

  const courseId = header.getAttribute("data-course-id");
  const bar = document.getElementById("course-progress-bar");

  async function loadProgress() {
    try {
      const res = await fetch(`/api/courses/${courseId}/progress`);
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();

      const total = data.lessons.length || 1;
      const done = data.lessons.filter(l => l.completed).length;
      const pct = Math.round((done / total) * 100);

      bar.style.width = pct + "%";
      bar.setAttribute("aria-valuenow", pct);
      bar.textContent = pct + "%";
    } catch (err) {
      console.error("Failed to load progress:", err);
    }
  }

  loadProgress();
})();
