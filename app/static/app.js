const $ = (selector) => document.querySelector(selector);
const overviewUrl = "/wiki/overview/1";

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ko-KR", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 3000);
}

function renderDocumentTree(tree) {
  const container = $("#documentTree");
  if (!tree) {
    container.innerHTML = `
      <div class="empty-state">
        <span class="empty-icon">＋</span>
        <strong>기준 문서가 아직 없습니다</strong>
        <p>문서를 처음 수집하면 제목 구조가 표시됩니다.</p>
      </div>`;
    return;
  }

  const renderSections = (sections) =>
    sections.length
      ? `<ul class="tree-sections">${sections
          .map((section) => `<li>${escapeHtml(section)}</li>`)
          .join("")}</ul>`
      : `<p class="tree-empty">저장된 문단이 없습니다.</p>`;

  const renderNode = (node, child = false) => `
    <details class="tree-document ${child ? "tree-child" : "tree-root"}">
      <summary>
        <span class="tree-document-name">${escapeHtml(node.name)}</span>
        <small>${node.sections.length}개 문단</small>
        <a href="${escapeHtml(node.url)}" target="_blank" rel="noreferrer" aria-label="${escapeHtml(node.name)} 원문 보기">↗</a>
      </summary>
      ${renderSections(node.sections)}
    </details>`;

  const children = (tree.children || [])
    .map((child) => renderNode(child, true))
    .join("");
  container.innerHTML = `
    ${renderNode(tree)}
    ${children ? `<div class="tree-children">${children}</div>` : ""}`;
}

function renderLatestChange(change) {
  const container = $("#latestChange");
  if (!change) {
    container.className = "empty-state";
    container.innerHTML = `
      <span class="empty-icon">✓</span>
      <strong>아직 변경사항이 없습니다</strong>
      <p>첫 스냅샷은 비교 기준으로 저장됩니다.</p>`;
    return;
  }
  container.className = "change-detail";
  const items = (change.review_items || [])
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join("");
  container.innerHTML = `
    <span class="change-document">${escapeHtml(change.document_name || "문서")}</span>
    <strong>${escapeHtml(change.summary)}</strong>
    <p>${formatDate(change.detected_at)} · 중요도 ${escapeHtml(change.importance)}</p>
    ${items ? `<h3>확인할 정보</h3><ul class="review-list">${items}</ul>` : ""}`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

async function loadOverview() {
  try {
    const response = await fetch(overviewUrl);
    if (!response.ok) throw new Error("대시보드 데이터를 불러올 수 없습니다.");
    const data = await response.json();

    $("#systemStatus").textContent = "API 정상";
    $("#changeCount").textContent = data.change_count;
    $("#importantCount").textContent = data.important_change_count;
    $("#lastChecked").innerHTML = [
      `현재 자료 <b>${escapeHtml(formatDate(data.last_checked_at || data.current_snapshot_at))}</b>`,
      `이전 자료 <b>${escapeHtml(formatDate(data.previous_snapshot_at))}</b>`,
    ].join("<br>");


    const statusMap = {
      baseline_required: ["기준 문서 필요", "첫 스냅샷을 입력해 주세요."],
      monitoring: ["변경 없음", "기준 문서를 모니터링 중입니다."],
      review_required: ["확인 필요", "중요 변경사항이 있습니다."],
    };
    const [title, description] = statusMap[data.status] || statusMap.baseline_required;
    $("#monitoringStatus").textContent = title;
    $("#statusDescription").textContent = description;
    $("#changeBadge").textContent = `${data.change_count}건`;
    $("#changeBadge").className =
      data.important_change_count > 0 ? "badge high" : "badge neutral";

    const control = data.collection_control || {};
    $("#checkButton").disabled = $("#checkButton").dataset.collectionBusy === "true" || control.running;
    $("#checkButton").title = control.running
      ? "수집 중입니다"
      : control.cooldown
        ? "관리자 인증 후 다시 확인할 수 있습니다"
        : "문서 확인";

    renderDocumentTree(data.document_tree);
    renderLatestChange(data.latest_change);
  } catch (error) {
    $("#systemStatus").textContent = "연결 오류";
    $("#monitoringStatus").textContent = "불러오기 실패";
    $("#statusDescription").textContent = error.message;
    renderDocumentTree(null);
  }
}

$("#checkButton").addEventListener("click", async () => {
  const button = $("#checkButton");
  button.disabled = true;
  button.querySelector("span").textContent = "등록 중";
  try {
    const response = await adminFetch("/wiki/check/1", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "확인에 실패했습니다.");
    setCollectionButtonsBusy(true);
    showToast(`${result.label} 작업을 등록했습니다.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.querySelector("span").textContent = "지금 확인";
    await loadOverview();
  }
});

function setChat(open) {
  $("#chatDrawer").classList.toggle("open", open);
  $("#chatDrawer").setAttribute("aria-hidden", String(!open));
  $("#chatOverlay").hidden = !open;
}

$("#chatOpen").addEventListener("click", () => setChat(true));
$("#chatClose").addEventListener("click", () => setChat(false));
$("#chatOverlay").addEventListener("click", () => setChat(false));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") setChat(false);
});

let conversationId = window.sessionStorage.getItem("wikiConversationId");

function appendChatMessage(role, content, sources = []) {
  const container = $("#chatMessages");
  const message = document.createElement("div");
  message.className = role === "user" ? "user-message" : "assistant-message";
  const sourceHtml = sources.length
    ? `<div class="chat-sources"><strong>근거</strong>${sources.map((source) => {
        if (source.type === "youtube") {
          return `<article><span class="source-document">YouTube 영상</span><b>${escapeHtml(source.title || "제목 없음")}</b><small>영상 ID ${escapeHtml(source.video_id || "—")}</small></article>`;
        }
        if (source.type === "news") {
          return `<article><span class="source-document">뉴스</span><b>${escapeHtml(source.title || "제목 없음")}</b><small>${escapeHtml(source.pub_date || "발행일 없음")}</small></article>`;
        }
        return `<article><span class="source-document">${escapeHtml(source.document_name || "문서")}</span><b>${escapeHtml(source.section || "문단 없음")}</b><p>${escapeHtml(source.content || "내용 없음")}</p><small>스냅샷 ${escapeHtml(formatDate(source.collected_at))}</small></article>`;
      }).join("")}</div>`
    : "";
  message.innerHTML = `<p>${escapeHtml(content)}</p>${sourceHtml}`;
  container.appendChild(message);
  container.scrollTop = container.scrollHeight;
  return message;
}

async function sendChatMessage(text) {
  const input = $("#chatInput");
  const submit = $("#chatSubmit");
  appendChatMessage("user", text);
  input.disabled = true;
  submit.disabled = true;
  const loading = appendChatMessage("assistant", "관련 데이터를 확인하고 있습니다…");
  try {
    const response = await fetch("/api/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: conversationId,
        message: text,
        context: {
          page: "wiki",
          document_id: 1,
          document_name: "A아티스트",
        },
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "답변을 만들지 못했습니다.");
    conversationId = result.conversation_id;
    window.sessionStorage.setItem("wikiConversationId", conversationId);
    loading.remove();
    appendChatMessage("assistant", result.answer, result.sources || []);
  } catch (error) {
    loading.remove();
    appendChatMessage("assistant", error.message);
  } finally {
    input.disabled = false;
    submit.disabled = false;
    input.focus();
  }
}

$("#chatForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("#chatInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  await sendChatMessage(text);
});

document.querySelectorAll(".suggestions button").forEach((button) => {
  button.addEventListener("click", () => {
    setChat(true);
    sendChatMessage(button.textContent.trim());
  });
});

loadOverview();
