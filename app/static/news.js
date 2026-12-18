const $ = (selector) => document.querySelector(selector);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value, withTime = true) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ko-KR", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    ...(withTime ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } : {}),
  }).format(new Date(value));
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 3500);
}

function renderClusters(clusters) {
  const container = $("#newsArticles");
  const totalArticles = clusters.reduce((total, cluster) => total + cluster.article_count, 0);
  $("#articleBadge").textContent = `${clusters.length}개 이슈 · ${totalArticles}건`;
  if (!clusters.length) {
    container.innerHTML = `
      <div class="empty-state news-empty">
        <span class="empty-icon">＋</span>
        <strong>저장된 뉴스가 없습니다</strong>
        <p>자동 실행을 기다리거나 지금 수집을 실행하세요.</p>
      </div>`;
    return;
  }

  container.innerHTML = clusters
    .map((cluster, index) => {
      const representative = cluster.representative;
      const relatedArticles = cluster.articles.filter(
        (article) => article.id !== representative.id,
      );
      const relatedList = relatedArticles.length
        ? `
          <details class="related-news-list">
            <summary>관련 기사 ${relatedArticles.length}건 보기</summary>
            <ol>
              ${relatedArticles
                .map(
                  (article) => `
                    <li>
                      <time>${escapeHtml(formatDate(article.published_at))}</time>
                      <a href="${escapeHtml(article.original_link || article.link)}" target="_blank" rel="noreferrer">${escapeHtml(article.title)} ↗</a>
                    </li>`,
                )
                .join("")}
            </ol>
          </details>`
        : "";
      return `
        <article class="news-cluster">
          <div class="news-cluster-heading">
            <span>연관 뉴스 ${index + 1}</span>
            <strong>${cluster.article_count}건</strong>
          </div>
          <div class="news-item news-representative">
            <div class="news-item-number">${String(index + 1).padStart(2, "0")}</div>
            <div class="news-item-body">
              <div class="news-item-meta">대표 기사 · ${escapeHtml(formatDate(representative.published_at))}</div>
              <h3>${escapeHtml(representative.title)}</h3>
              <p>${escapeHtml(representative.summary || representative.description || "요약되지 않은 기사입니다.")}</p>
              <a href="${escapeHtml(representative.original_link || representative.link)}" target="_blank" rel="noreferrer">대표 원문 보기 ↗</a>
            </div>
          </div>
          ${relatedList}
        </article>`;
    })
    .join("");
}

async function loadNewsOverview() {
  try {
    const response = await fetch("/news/overview");
    if (!response.ok) throw new Error("뉴스 현황을 불러오지 못했습니다.");
    const data = await response.json();
    const statusMap = {
      never_run: ["실행 대기", "아직 수집 이력이 없습니다."],
      running: ["수집 중", "뉴스를 수집하고 요약하고 있습니다."],
      completed: ["수집 완료", "선택한 기간의 처리가 완료됐습니다."],
      failed: ["실행 실패", data.error_message || "수집 중 오류가 발생했습니다."],
    };
    let [title, description] = statusMap[data.status] || statusMap.never_run;
    // 새벽에 잘린 실행이 계속 "수집 중"으로 보이면 반만 찬 숫자를 정상으로 오해한다.
    if (data.status === "running" && data.started_at) {
      const stalledMinutes = (Date.now() - new Date(data.started_at)) / 60000;
      if (stalledMinutes > 180) {
        title = "중단됨";
        description = `${Math.floor(stalledMinutes / 60)}시간 전에 시작한 뒤 끝나지 않았습니다. 아래 숫자는 중간까지의 결과입니다.`;
      }
    }
    $("#systemStatus").textContent = "API 정상";
    $("#runStatus").textContent = title;
    $("#runDescription").textContent = description;
    $("#foundCount").textContent = data.found_count;
    $("#savedCount").textContent = data.saved_count;
    $("#summarizedCount").textContent = data.summarized_count;
    $("#lastCompleted").textContent = data.completed_at
      ? `완료 ${formatDate(data.completed_at)}`
      : "아직 실행되지 않음";
    $("#newsKeyword").textContent = data.keyword;
    $("#windowStart").textContent = formatDate(data.window_start);
    $("#windowEnd").textContent = formatDate(data.window_end);
    $("#newsSchedule").textContent = data.schedule;
    $("#configBadge").textContent = data.configured ? "설정 완료" : "API 설정 필요";
    $("#configBadge").className = data.configured ? "badge ready" : "badge high";
    const control = data.collection_control || {};
    const canCollect = data.configured && !control.running;
    $("#runNewsButton").disabled = $("#runNewsButton").dataset.collectionBusy === "true" || !canCollect;
    $("#runNewsButton").title = control.running
      ? "수집 중입니다"
      : control.cooldown
        ? "관리자 인증 후 재수집할 수 있습니다"
        : "뉴스 수집";
    renderClusters(data.clusters || []);
  } catch (error) {
    $("#systemStatus").textContent = "연결 오류";
    $("#runStatus").textContent = "불러오기 실패";
    $("#runDescription").textContent = error.message;
    renderClusters([]);
  }
}

function renderNewsRagArticles(container, articles) {
  if (!articles.length) {
    container.innerHTML = '<p class="news-rag-empty">표시할 기사가 없습니다.</p>';
    return;
  }
  container.innerHTML = articles
    .map(
      (article) => `
        <article class="news-rag-article">
          <time>${escapeHtml(formatDate(article.pub_date))}</time>
          <h4>${escapeHtml(article.title)}</h4>
          <p>${escapeHtml(article.summary || "핵심 내용이 없습니다.")}</p>
          <a href="${escapeHtml(article.link)}" target="_blank" rel="noreferrer">원문 보기 ↗</a>
        </article>`,
    )
    .join("");
}

function renderNewsRagResult(result) {
  $("#newsRagResult").hidden = false;
  $("#newsRagAnswer").innerHTML = escapeHtml(result.answer).replaceAll("\n", "<br>");
  renderNewsRagArticles($("#newsRagArticles"), result.articles || []);
  const groupSection = $("#newsRagGroupSection");
  groupSection.hidden = !(result.group_articles || []).length;
  renderNewsRagArticles($("#newsRagGroupArticles"), result.group_articles || []);
}

$("#newsRagForm")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("#newsRagQuestion").value.trim();
  const button = $("#newsRagSubmit");
  const status = $("#newsRagStatus");
  if (!question) return;

  button.disabled = true;
  status.textContent = "저장된 뉴스와 관련 기사를 검색하고 있어.";
  $("#newsRagResult").hidden = true;
  try {
    const response = await fetch("/api/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: question,
        context: { page: "news" },
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "뉴스 검색에 실패했습니다.");
    renderNewsRagResult(result);
    status.textContent = result.articles.length
      ? `${result.articles.length}개 기사를 근거로 답변했어.`
      : "저장된 뉴스에서 관련 기사를 찾지 못했어.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

function setNewsChat(open) {
  $("#newsChatDrawer").classList.toggle("open", open);
  $("#newsChatDrawer").setAttribute("aria-hidden", String(!open));
  $("#newsChatOverlay").hidden = !open;
}

function renderNewsChatSources(label, articles) {
  if (!articles.length) return "";
  return `<div class="chat-sources"><strong>${escapeHtml(label)}</strong>${articles
    .slice(0, 3)
    .map(
      (article) => `<article>
        <b>${escapeHtml(article.title)}</b>
        <small>${escapeHtml(formatDate(article.pub_date))}</small>
        <a href="${escapeHtml(article.link)}" target="_blank" rel="noreferrer">원문 보기 ↗</a>
      </article>`,
    )
    .join("")}</div>`;
}

function appendNewsChatMessage(role, content, articles = [], groupArticles = []) {
  const container = $("#newsChatMessages");
  const message = document.createElement("div");
  message.className = role === "user" ? "user-message" : "assistant-message";
  message.innerHTML = `<p>${escapeHtml(content).replaceAll("\n", "<br>")}</p>${renderNewsChatSources("검색 기사", articles)}${renderNewsChatSources("같은 뉴스 그룹", groupArticles)}`;
  container.appendChild(message);
  container.scrollTop = container.scrollHeight;
  return message;
}

// 멀티턴은 서버가 conversation_id 로 직전 대화를 찾는다. 안 보내면 매번 첫 질문이다.
let newsConversationId = window.sessionStorage.getItem("newsConversationId");

async function sendNewsChatMessage(text) {
  const input = $("#newsChatInput");
  const submit = $("#newsChatSubmit");
  appendNewsChatMessage("user", text);
  input.disabled = true;
  submit.disabled = true;
  const loading = appendNewsChatMessage("assistant", "저장된 뉴스를 검색하고 있습니다…");
  try {
    const response = await fetch("/api/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, conversation_id: newsConversationId, context: { page: "news" } }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "뉴스 답변을 만들지 못했습니다.");
    newsConversationId = result.conversation_id;
    window.sessionStorage.setItem("newsConversationId", newsConversationId);
    loading.remove();
    appendNewsChatMessage(
      "assistant",
      result.answer,
      result.articles || [],
      result.group_articles || [],
    );
  } catch (error) {
    loading.remove();
    appendNewsChatMessage("assistant", error.message);
  } finally {
    input.disabled = false;
    submit.disabled = false;
    input.focus();
  }
}

$("#newsChatOpen").addEventListener("click", () => setNewsChat(true));
$("#newsChatClose").addEventListener("click", () => setNewsChat(false));
$("#newsChatOverlay").addEventListener("click", () => setNewsChat(false));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") setNewsChat(false);
});
$("#newsChatForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("#newsChatInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  await sendNewsChatMessage(text);
});
document.querySelectorAll("#newsChatMessages .suggestions button").forEach((button) => {
  button.addEventListener("click", () => sendNewsChatMessage(button.textContent.trim()));
});

$("#runNewsButton").addEventListener("click", async () => {
  const button = $("#runNewsButton");
  button.disabled = true;
  button.querySelector("span").textContent = "등록 중";
  try {
    const response = await adminFetch("/news/run", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "뉴스 수집에 실패했습니다.");
    setCollectionButtonsBusy(true);
    showToast(`${result.label} 작업을 등록했습니다.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.querySelector("span").textContent = "지금 수집";
    await loadNewsOverview();
  }
});

loadNewsOverview();
