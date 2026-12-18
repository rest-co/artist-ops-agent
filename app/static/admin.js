function requestAdminPassword() {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "admin-dialog";
    dialog.innerHTML = `
      <form method="dialog">
        <h2>관리자 모드</h2>
        <p class="admin-dialog-copy">수집과 문서 확인 기능을 사용하려면 관리자 인증이 필요합니다.</p>
        <label for="adminPassword">관리자 비밀번호</label>
        <input id="adminPassword" type="password" autocomplete="current-password" required />
        <menu>
          <button id="adminCancel" class="secondary-button" type="button">취소</button>
          <button class="primary-button" value="login" type="submit">인증 <span aria-hidden="true">↗</span></button>
        </menu>
      </form>`;
    const form = dialog.querySelector("form");
    const input = dialog.querySelector("#adminPassword");
    dialog.querySelector("#adminCancel").addEventListener("click", () => dialog.close());
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (input.value) dialog.close(input.value);
    });
    dialog.addEventListener("close", () => {
      const password = dialog.returnValue;
      dialog.remove();
      resolve(password || null);
    }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
    input.focus();
  });
}

async function adminFetch(url, options = {}) {
  const request = { credentials: "same-origin", ...options };
  let response = await fetch(url, request);
  if (response.status !== 401) return response;

  const password = await requestAdminPassword();
  if (!password) return response;
  const login = await fetch("/operations/admin/login", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (!login.ok) return login;
  return fetch(url, request);
}

async function readAdminPayload(response) {
  const text = await response.text();
  try {
    return text ? JSON.parse(text) : {};
  } catch {
    return { detail: text.slice(0, 300) };
  }
}

function setAdminMode(authenticated) {
  const button = document.querySelector("#adminModeButton");
  if (!button) return;
  button.classList.toggle("active", authenticated);
  button.textContent = authenticated ? "관리자 모드 종료" : "관리자 모드";
  // 나중에 그려지는 요소(검토 버튼 등)까지 덮으려면 CSS가 body 상태를 봐야 한다.
  document.body.dataset.admin = authenticated ? "true" : "false";
  document.querySelectorAll("[data-admin-only], [data-collection-scope]").forEach((item) => {
    item.hidden = !authenticated;
  });
}

async function loadAdminStatus() {
  try {
    const response = await fetch("/operations/admin/status", { credentials: "same-origin" });
    const payload = await readAdminPayload(response);
    setAdminMode(Boolean(payload.authenticated));
  } catch {
    setAdminMode(false);
  }
}

async function toggleAdminMode() {
  const button = document.querySelector("#adminModeButton");
  if (!button) return;
  if (button.classList.contains("active")) {
    await fetch("/operations/admin/logout", { method: "POST", credentials: "same-origin" });
    setAdminMode(false);
    return;
  }
  const password = await requestAdminPassword();
  if (!password) return;
  const response = await fetch("/operations/admin/login", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  const payload = await readAdminPayload(response);
  if (!response.ok) {
    const toast = document.querySelector("#toast");
    if (toast) {
      toast.textContent = payload.detail || "관리자 인증에 실패했습니다.";
      toast.classList.add("show");
    }
    return;
  }
  setAdminMode(true);
}

const adminModeButton = document.querySelector("#adminModeButton");
if (adminModeButton) {
  adminModeButton.addEventListener("click", toggleAdminMode);
  setAdminMode(false);
  loadAdminStatus();
}

function renderCollectionQueue(jobs) {
  let panel = document.querySelector("#collectionQueuePanel");
  if (!panel) {
    panel = document.createElement("aside");
    panel.id = "collectionQueuePanel";
    panel.className = "collection-queue-panel";
    panel.setAttribute("aria-live", "polite");
    document.body.append(panel);
  }
  const active = jobs.filter((job) => ["queued", "running"].includes(job.status));
  setCollectionButtonsBusy(Boolean(active.length));
  const status = { queued: "대기 중", running: "실행 중" };
  panel.hidden = !active.length;
  panel.innerHTML = active.length
    ? `<strong>수집 작업 순서</strong>${active.map((job) =>
        `<div><span>${status[job.status]}</span> ${job.label}</div>`
      ).join("")}`
    : "";
}

function setCollectionButtonsBusy(busy) {
  document.querySelectorAll("#runNewsButton, #checkButton, [data-collection-scope]").forEach((button) => {
    if (busy) {
      button.dataset.collectionBusy = "true";
      button.disabled = true;
      button.title = "다른 작업이 수행 중입니다. 완료 후 다시 눌러주세요.";
    } else if (button.dataset.collectionBusy === "true") {
      delete button.dataset.collectionBusy;
      button.disabled = false;
      button.removeAttribute("title");
    }
  });
}

async function refreshCollectionQueue() {
  try {
    const response = await fetch("/operations/collection-queue", { credentials: "same-origin" });
    if (response.ok) renderCollectionQueue((await response.json()).jobs || []);
  } catch {
    // Page-specific overview handles connection errors.
  }
}

refreshCollectionQueue();
window.setInterval(refreshCollectionQueue, 1000);
