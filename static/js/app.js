const $ = s => document.querySelector(s);
const dlg = $("#dlg");
const dlgProfile = $("#dlg-profile");

const api = (u, o) => fetch(u, o).then(r => r.json());
const post = (u, b) => api(u, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(b)
});

const cls = s => s.toLowerCase().replace(" ", "-");
const nm = r => /^\d/.test(r.room_no) ? "CR " + r.room_no : r.room_no;

let vacantOnly = false;
let currentStudent = null;
let refreshTimer = null;

/* ---------------- View Navigation ---------------- */
function showView(viewId) {
  ["welcome", "login", "app"].forEach(v => {
    const el = $("#view-" + v);
    if (el) el.style.display = (v === viewId) ? "block" : "none";
  });
  window.scrollTo(0, 0);
}

/* ---------------- Profile & Session Management ---------------- */
function setProfileUI(student) {
  currentStudent = student;
  if (!student) return;
  const profileSection = $("#profile-section");
  const previewLabel = $("#preview-header-label");
  if (profileSection) profileSection.style.display = student.preview ? "none" : "flex";
  if (previewLabel) previewLabel.hidden = !student.preview;
  const nameEl = $("#profile-name");
  const idEl = $("#profile-id");
  const modalName = $("#modal-student-name");
  const modalId = $("#modal-student-id");

  if (nameEl) nameEl.textContent = student.name;
  if (idEl) idEl.textContent = student.identifier;
  if (modalName) modalName.textContent = student.name;
  if (modalId) modalId.textContent = student.identifier;
}

function enterApp() {
  showView("app");
  load();
  if (!refreshTimer) {
    refreshTimer = setInterval(load, 60000);
  }
}

async function checkSession() {
  try {
    // 1. Verify with backend session
    const res = await api("/api/student/me");
    if (res && res.logged_in && res.student) {
      localStorage.setItem("campusspace_student", JSON.stringify(res.student));
      setProfileUI(res.student);
      enterApp();
      return;
    }

    // 2. Fallback to cached localStorage
    const cached = localStorage.getItem("campusspace_student");
    if (cached) {
      try {
        const student = JSON.parse(cached);
        if (student && student.name && student.identifier) {
          const reLog = await post("/api/student/login", student);
          if (reLog && reLog.ok && reLog.student) {
            setProfileUI(reLog.student);
            enterApp();
            return;
          }
        }
      } catch (e) { }
      localStorage.removeItem("campusspace_student");
    }
  } catch (err) {
    console.warn("Session check notice:", err);
  }

  showView("welcome");
}

function showLoginError(msg) {
  const el = $("#login-error");
  if (el) {
    el.textContent = msg;
    el.style.display = "block";
  }
}

async function handleStudentLogin(e) {
  if (e) e.preventDefault();
  const errEl = $("#login-error");
  if (errEl) {
    errEl.style.display = "none";
    errEl.textContent = "";
  }

  const nameInput = $("#student-name");
  const idInput = $("#student-id");
  const name = (nameInput ? nameInput.value : "").trim();
  const identifier = (idInput ? idInput.value : "").trim();

  // Basic client-side validation
  if (!name) {
    showLoginError("Student full name is mandatory.");
    if (nameInput) nameInput.focus();
    return;
  }
  if (!identifier) {
    showLoginError("Please enter either your roll number or email address.");
    if (idInput) idInput.focus();
    return;
  }
  if (identifier.includes("@") && !/^\S+@\S+\.\S+$/.test(identifier)) {
    showLoginError("Please enter a valid email address (e.g. name@college.edu).");
    if (idInput) idInput.focus();
    return;
  }

  const btn = $("#btn-login-submit");
  if (btn) btn.disabled = true;

  try {
    const res = await post("/api/student/login", { name, identifier });
    if (res && res.ok && res.student) {
      localStorage.setItem("campusspace_student", JSON.stringify(res.student));
      setProfileUI(res.student);
      enterApp();
      const returnRoom = Number(sessionStorage.getItem("campusspace_return_room"));
      if (returnRoom) {
        sessionStorage.removeItem("campusspace_return_room");
        openRoom(returnRoom);
      }
    } else {
      showLoginError(res.error || "Login failed. Please check your inputs.");
    }
  } catch (err) {
    showLoginError("Network connection error. Please try again.");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function handleStudentLogout() {
  try {
    await post("/api/student/logout", {});
  } catch (e) { }

  localStorage.removeItem("campusspace_student");
  currentStudent = null;

  if (refreshTimer) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }

  if (dlgProfile && dlgProfile.open) {
    dlgProfile.close();
  }

  const nameInput = $("#student-name");
  const idInput = $("#student-id");
  if (nameInput) nameInput.value = "";
  if (idInput) idInput.value = "";

  const errEl = $("#login-error");
  if (errEl) errEl.style.display = "none";

  showView("welcome");
}

/* ---------------- Existing Classroom Core Logic ---------------- */
async function load() {
  const qEl = $("#q"), deptEl = $("#dept"), capEl = $("#cap"), statusEl = $("#status");
  const p = new URLSearchParams({
    q: qEl ? qEl.value : "",
    dept: deptEl ? deptEl.value : "",
    min_capacity: (capEl ? capEl.value : 0) || 0,
    status: vacantOnly ? "Vacant" : (statusEl ? statusEl.value : "")
  });

  try {
    const [d, overview] = await Promise.all([api("/api/rooms?" + p), api("/api/rooms")]);
    const clockEl = $("#clock");
    if (clockEl) clockEl.textContent = d.time;

    const allRooms = overview.rooms || [];
    const countStatus = status => allRooms.filter(room => room.status === status).length;
    const stats = {
      "#stat-total": allRooms.length,
      "#stat-vacant": countStatus("Vacant"),
      "#stat-classes": countStatus("Class Ongoing"),
      "#stat-occupied": countStatus("Occupied")
    };
    Object.entries(stats).forEach(([selector, value]) => {
      const el = $(selector);
      if (el) el.textContent = value;
    });
    const demoNote = $("#demo-note");
    if (demoNote) demoNote.hidden = !overview.demo;
    const availabilityLabel = $("#availability-label");
    if (availabilityLabel) availabilityLabel.textContent = overview.demo ? "Preview availability" : "Live availability";

    const gridEl = $("#grid");
    if (gridEl) {
      gridEl.innerHTML = d.rooms.length ? d.rooms.map(r => `
        <button class="tile ${cls(r.status)}" onclick="openRoom(${r.id})">
          <b>${r.room_no}</b>
          <span>${r.status}</span>
          <small>${r.count != null ? `${r.count}/${r.capacity} (${r.pct}%)` : `Capacity ${r.capacity}`}</small>
          <small>${r.depts.join(" · ")}</small>
        </button>
      `).join("") : `<p class="empty">No rooms match these filters. Clear a filter to see more.</p>`;
    }
  } catch (e) {
    console.error("Failed to load rooms:", e);
  }
}

async function openRoom(id, announcement = "") {
  try {
    const [r, checkin] = await Promise.all([api("/api/rooms/" + id), api("/api/student/check-in")]);
    if (!dlg) return;
    const canConfirmEmpty = checkin.logged_in && r.status !== "Class Ongoing" &&
      !(checkin.active && checkin.active.room_id === id);
    let attendance;
    if (!checkin.logged_in) {
      attendance = `<div class="attendance-copy"><strong>Make this room yours</strong><p>Sign in to check in and add yourself to the live headcount.</p></div>
        <button class="attendance-primary" onclick="studentSignIn(${id})">Sign in to check in</button>`;
    } else if (checkin.active && checkin.active.room_id === id) {
      attendance = `<div class="attendance-copy"><strong><span class="attendance-pulse"></span>You’re checked in here</strong><p>Your check-in is included in this room’s headcount.</p></div>
        <button class="attendance-secondary" onclick="checkOut(${id},${id})">Check out</button>`;
    } else if (checkin.active) {
      const activeRoom = checkin.active.room_no;
      attendance = `<div class="attendance-copy"><strong>Currently checked into CR ${activeRoom}</strong><p>Check out before choosing another room. Your current check-in stays active until then.</p></div>
        <button class="attendance-secondary" onclick="checkOut(${checkin.active.room_id},${id})">Check out of CR ${activeRoom}</button>`;
    } else if (r.status === "Class Ongoing") {
      attendance = `<div class="attendance-copy"><strong>Check-in is paused</strong><p>A scheduled class is in session. You can check in when the room is available.</p></div>
        <button class="attendance-primary" disabled>Unavailable during class</button>`;
    } else if (r.count != null && r.count >= r.capacity) {
      attendance = `<div class="attendance-copy"><strong>Room at capacity</strong><p>There are no seats available for another check-in right now.</p></div>
        <button class="attendance-primary" disabled>At capacity</button>`;
    } else {
      attendance = `<div class="attendance-copy"><strong>Are you using this room?</strong><p>Check in to add one person to the headcount. Remember to check out when you leave.</p></div>
        <button class="attendance-primary" onclick="checkIn(${id})">Check in here <span aria-hidden="true">→</span></button>`;
    }
    dlg.innerHTML = `
      <div class="sheet ${cls(r.status)}">
        <button class="x" onclick="document.querySelector('#dlg').close()" aria-label="Close">×</button>
        <h2>${nm(r)}</h2>
        <span class="badge">${r.status}</span>
        <p>${r.detail}</p>
        <div class="bar"><i style="width:${r.pct || 0}%"></i></div>
        <small>${r.count != null ? `${r.count} of ${r.capacity} seats (${r.pct}%) · includes check-ins` : `Capacity ${r.capacity}`}</small>
        <h3>Today's lectures</h3>
        <ul>${r.schedule.map(s => `<li>${s.time} ${s.subject} (${s.dept})${s.faculty ? " – " + s.faculty : ""}</li>`).join("") || "<li>None scheduled</li>"}</ul>
        <section class="attendance-panel" aria-label="Room check in and check out">
          <div class="attendance-topline"><span class="attendance-icon">↗</span><span>YOUR VISIT</span></div>
          ${attendance}
          <p class="attendance-feedback" id="attendance-feedback" role="status"></p>
        </section>
        <button class="link" onclick="report(${id})">Report incorrect status</button>
        ${canConfirmEmpty ? `<section class="confirm-empty-action" aria-label="Update room availability"><div><strong>Room status update</strong><small>Let other students know this room is empty.</small></div><button class="confirm-empty-button" onclick="confirmEmpty(${id})">Confirm room is empty</button></section>` : ""}
      </div>
    `;
    const feedback = $("#attendance-feedback");
    if (feedback && announcement) feedback.textContent = announcement;
    if (!dlg.open) dlg.showModal();
  } catch (e) {
    console.error("Failed to open room:", e);
  }
}

function studentSignIn(roomId) {
  sessionStorage.setItem("campusspace_return_room", String(roomId));
  showView("login");
}

async function checkIn(roomId) {
  const result = await post(`/api/rooms/${roomId}/check-in`, {});
  if (!result.ok) {
    const feedback = $("#attendance-feedback");
    if (feedback) feedback.textContent = result.error || "Could not check in. Please try again.";
    return;
  }
  await load();
  await openRoom(roomId);
}

async function checkOut(activeRoomId, returnRoomId) {
  const result = await post(`/api/rooms/${activeRoomId}/check-out`, {});
  if (!result.ok) {
    const feedback = $("#attendance-feedback");
    if (feedback) feedback.textContent = result.error || "Could not check out. Please try again.";
    return;
  }
  await load();
  await openRoom(returnRoomId);
}

async function confirmEmpty(roomId) {
  const result = await post(`/api/rooms/${roomId}/empty`, {});
  if (!result.ok) {
    const feedback = $("#attendance-feedback");
    if (feedback) feedback.textContent = result.error || "Could not update this room. Please try again.";
    return;
  }
  await load();
  await openRoom(roomId, result.message);
}

async function report(id) {
  const note = prompt("What is wrong with this status? (optional)");
  if (note === null) return;
  const r = await post(`/api/rooms/${id}/report`, { note });
  const msgEl = $("#msg");
  if (msgEl) msgEl.textContent = r.error || "Report sent to the admin.";
}

/* ---------------- Application Initialization ---------------- */
(async () => {
  // 1. Setup departments dropdown
  try {
    const depts = await api("/api/departments");
    const deptSelect = $("#dept");
    if (deptSelect) {
      depts.forEach(d => {
        deptSelect.insertAdjacentHTML("beforeend", `<option value="${d.code}">${d.code} – ${d.name}</option>`);
      });
    }
  } catch (e) {
    console.warn("Failed to load departments:", e);
  }

  // 2. Setup filter input listeners
  ["q", "dept", "status", "cap"].forEach(i => {
    const el = $("#" + i);
    if (el) el.addEventListener("input", load);
  });

  const vacBtn = $("#vac");
  if (vacBtn) {
    vacBtn.onclick = e => {
      vacantOnly = !vacantOnly;
      e.target.setAttribute("aria-pressed", vacantOnly);
      load();
    };
  }

  // 3. Navigation and event listeners
  const getStartedBtn = $("#btn-get-started");
  if (getStartedBtn) {
    getStartedBtn.addEventListener("click", () => {
      showView("login");
      const errEl = $("#login-error");
      if (errEl) errEl.style.display = "none";
      const nameInput = $("#student-name");
      if (nameInput) nameInput.focus();
    });
  }

  const previewBtn = $("#btn-preview");
  if (previewBtn) {
    previewBtn.addEventListener("click", async () => {
      try {
        const result = await api("/api/rooms");
        if (result.demo) {
          setProfileUI({ name: "Campus visitor", identifier: "Sample data", preview: true });
          enterApp();
        } else {
          showView("login");
        }
      } catch (e) {
        showView("login");
      }
    });
  }

  const loginBackBtn = $("#btn-login-back");
  if (loginBackBtn) {
    loginBackBtn.addEventListener("click", () => {
      showView("welcome");
    });
  }

  const loginForm = $("#student-login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", handleStudentLogin);
  }

  // Profile modal and logout buttons
  const profilePillBtn = $("#profile-pill-btn");
  if (profilePillBtn) {
    profilePillBtn.addEventListener("click", () => {
      if (dlgProfile) dlgProfile.showModal();
    });
  }

  const headerLogoutBtn = $("#btn-header-logout");
  if (headerLogoutBtn) {
    headerLogoutBtn.addEventListener("click", handleStudentLogout);
  }

  const modalLogoutBtn = $("#btn-modal-logout");
  if (modalLogoutBtn) {
    modalLogoutBtn.addEventListener("click", handleStudentLogout);
  }

  // 4. Check initial session and show appropriate view
  checkSession();

  // 5. PWA Service Worker
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(e => console.warn("SW registration:", e));
  }
})();
