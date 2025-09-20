// Flip to false when your backend endpoints are live.
const USE_MOCK = false;

const mock = {
  getCourse: async (courseId) => ({
    id: courseId,
    title: "Sample Course",
    grade: 62, // null or 0–100
    lessons: [
      { id: 101, title: "Intro", completed: true },
      { id: 102, title: "Topic A", completed: false },
      { id: 103, title: "Quiz 1", completed: false },
    ],
    completed: false
  }),
};

window.api = {
  async get(path) {
    if (!USE_MOCK) {
      const res = await fetch(path, { credentials: "include" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    }
    // Mock routes
    if (path.startsWith("/api/courses/")) {
      const id = path.split("/").pop();
      return mock.getCourse(id);
    }
    throw new Error("Unknown mock path: " + path);
  }
};
