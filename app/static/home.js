const $ = (selector) => document.querySelector(selector);

function formatNumber(value) {
  return new Intl.NumberFormat("ko-KR").format(value ?? 0);
}

function formatDate(value, withTime = false) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ko-KR", withTime ? { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Seoul" } : { dateStyle: "short", timeZone: "Asia/Seoul" }).format(new Date(value));
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"}[char]));
}

function setBadge(id, text, high = false) {
  const badge = $(id);
  badge.textContent = text;
  badge.className = high ? "badge high" : "badge neutral";
}

async function loadOverview(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("현황을 불러오지 못했습니다.");
  return response.json();
}

function renderNews(data) {
  $("#newsCollectionPeriod").textContent = data.window_start && data.window_end ? `${formatDate(data.window_start)} ~ ${formatDate(data.window_end)}` : "—";
  $("#newsFoundCount").textContent = `${formatNumber(data.found_count)}건`;
  $("#newsSummarizedCount").textContent = `${formatNumber(data.summarized_count)}건`;
  $("#newsClassifiedCount").textContent = `${formatNumber(data.classified_count)}건`;
  setBadge("#newsHomeBadge", data.status === "completed" ? "완료" : "확인 필요", data.status !== "completed");
}

function renderYouTube(data) {
  const formats = data.active_formats || {};
  const video = formats.video;
  const shorts = formats.shorts;
  if (!video && !shorts) {
    setBadge("#youtubeHomeBadge", "수집 전", true);
  }
  $("#youtubeVideoName").textContent = video?.title || "없음";
  $("#youtubeVideoCommentCount").textContent = video ? `${formatNumber(video.comment_count)}건` : "—";
  $("#youtubeShortsName").textContent = shorts?.title || "없음";
  $("#youtubeShortsCommentCount").textContent = shorts ? `${formatNumber(shorts.comment_count)}건` : "—";
  $("#youtubeHistoricalCount").textContent = `${formatNumber(data.historical_new_comment_video_count)}개`;
  $("#youtubeHistoricalCountAt").textContent = `집계 시각(KST) ${formatDate(data.historical_new_comment_video_count_at, true)}`;
  if (video || shorts) setBadge("#youtubeHomeBadge", "모니터링 중");
}

function renderWiki(data) {
  $("#wikiChangeCount").textContent = `${formatNumber(data.change_count)}건`;
  $("#wikiLatestChange").textContent = data.latest_change?.summary || "변경 없음";
  $("#wikiPreviousDate").textContent = formatDate(data.previous_snapshot_at);
  $("#wikiCurrentDate").textContent = formatDate(data.last_checked_at || data.current_snapshot_at);
  setBadge("#wikiHomeBadge", data.status === "review_required" ? "확인 필요" : "모니터링", data.status === "review_required");
}

async function loadHome() {
  const [news, youtube, wiki] = await Promise.allSettled([
    loadOverview("/news/overview"),
    loadOverview("/youtube/overview"),
    loadOverview("/wiki/overview/1"),
  ]);
  const agents = [
    [news, renderNews, "#newsHomeBadge"],
    [youtube, renderYouTube, "#youtubeHomeBadge"],
    [wiki, renderWiki, "#wikiHomeBadge"],
  ];
  agents.forEach(([result, render, badgeId]) => {
    if (result.status === "fulfilled") render(result.value);
    else {
      setBadge(badgeId, "연결 오류", true);
    }
  });
  $("#homeStatus").textContent = agents.every(([result]) => result.status === "fulfilled") ? "API 정상" : "일부 연결 오류";
}

loadHome();

function setHomeChat(open) {
  $("#homeChatDrawer").classList.toggle("open", open);
  $("#homeChatDrawer").setAttribute("aria-hidden", String(!open));
  $("#homeChatOverlay").hidden = !open;
}

function appendHomeChatMessage(role, content, articles = [], sources = []) {
  const message = document.createElement("div");
  message.className = role === "user" ? "user-message" : "assistant-message";
  const articleSources = articles.length ? `<div class="chat-sources"><strong>검색 기사</strong>${articles.slice(0, 3).map((article) => `<article><b>${escapeHtml(article.title)}</b><small>${escapeHtml(article.pub_date)}</small><a href="${escapeHtml(article.link)}" target="_blank" rel="noreferrer">원문 보기 ↗</a></article>`).join("")}</div>` : "";
  const dataSources = !articles.length && sources.length ? `<div class="chat-sources"><strong>사용한 데이터</strong>${sources.slice(0, 3).map((source) => `<article><b>${escapeHtml(source.title || source.document_name || source.type || "데이터")}</b><small>${escapeHtml(source.video_id || source.section || "")}</small></article>`).join("")}</div>` : "";
  message.innerHTML = `<p>${escapeHtml(content).replaceAll("\n", "<br>")}</p>${articleSources || dataSources}`;
  $("#homeChatMessages").appendChild(message);
  $("#homeChatMessages").scrollTop = $("#homeChatMessages").scrollHeight;
  return message;
}

// 멀티턴은 서버가 conversation_id 로 직전 대화를 찾는다. 안 보내면 매번 첫 질문이다.
let homeConversationId = window.sessionStorage.getItem("homeConversationId");

async function sendHomeChatMessage(text) {
  appendHomeChatMessage("user", text);
  const input = $("#homeChatInput");
  const submit = $("#homeChatSubmit");
  input.disabled = true;
  submit.disabled = true;
  const loading = appendHomeChatMessage("assistant", "관련 데이터를 확인하고 있어…");
  try {
    const response = await fetch("/api/agent/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: text, conversation_id: homeConversationId, context: { page: "home" } }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "뉴스 답변을 만들지 못했습니다.");
    homeConversationId = result.conversation_id;
    window.sessionStorage.setItem("homeConversationId", homeConversationId);
    loading.remove();
    appendHomeChatMessage("assistant", result.answer, result.articles || [], result.sources || []);
  } catch (error) {
    loading.remove();
    appendHomeChatMessage("assistant", error.message);
  } finally {
    input.disabled = false;
    submit.disabled = false;
    input.focus();
  }
}

$("#homeChatOpen").addEventListener("click", () => setHomeChat(true));
$("#homeChatClose").addEventListener("click", () => setHomeChat(false));
$("#homeChatOverlay").addEventListener("click", () => setHomeChat(false));
$("#homeChatForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("#homeChatInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  sendHomeChatMessage(text);
});
document.querySelectorAll("#homeChatMessages .suggestions button").forEach((button) => button.addEventListener("click", () => sendHomeChatMessage(button.textContent.trim())));
