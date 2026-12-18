const $ = (selector) => document.querySelector(selector);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function safeUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.href : "#";
  } catch {
    return "#";
  }
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ko-KR", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(value));
}

function formatNumber(value) {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ko-KR").format(value);
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 4000);
}

async function readResponsePayload(response) {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text.slice(0, 300) };
  }
}

function emptyState(title, description) {
  return `<div class="empty-state youtube-empty"><span class="empty-icon">＋</span><strong>${escapeHtml(title)}</strong><p>${escapeHtml(description)}</p></div>`;
}

const sentimentLabels = {
  positive: "긍정",
  neutral: "중립",
  negative: "부정",
  unclassified: "미분류",
};

const categoryLabels = {
  music: "음악",
  vocal: "보컬·음색",
  video: "영상·연출",
  appearance: "외형·스타일",
  support: "응원",
  question: "질문",
  criticism: "비판",
  issue: "이슈",
  spam: "스팸",
  other: "기타",
  unclassified: "미분류",
};

const abuseTypeLabels = {
  harassment: "괴롭힘",
  insult: "모욕",
  threat: "위협",
  spam: "스팸",
  privacy: "개인정보 침해",
  misinformation_suspected: "허위정보 의심",
};

const riskLevelLabels = {
  high: "높음",
  medium: "보통",
  low: "낮음",
};

function renderReactionEvidence(comments) {
  if (!comments?.length) return '<p class="youtube-comment-empty">표시할 댓글이 없습니다.</p>';
  return `<div class="youtube-comment-list">${comments.slice(0, 10).map((comment) => `
    <article class="youtube-comment-item">
      <div class="comment-meta"><strong>${escapeHtml(comment.author_display_name)}</strong><span>${escapeHtml(formatDate(comment.published_at))}</span></div>
      <p>${escapeHtml(comment.text)}</p>
    </article>`).join("")}</div>`;
}

function renderDistribution(sentiments, categories, reactionComments = {}) {
  const rows = [
    ...Object.entries(sentiments || {}).map(([key, count]) => ({
      label: sentimentLabels[key] || key,
      count,
      type: key,
      field: "sentiment",
      key,
    })),
    ...Object.entries(categories || {})
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4)
      .map(([key, count]) => ({ label: categoryLabels[key] || key, count, type: "category", field: "category", key })),
  ];
  const total = Object.values(sentiments || {}).reduce((sum, count) => sum + count, 0);
  if (!rows.length || !total) {
    $("#reactionDistribution").innerHTML = emptyState("분석된 댓글이 없습니다", "현재 영상 댓글을 수집하면 반응 분포가 표시됩니다.");
    return;
  }
  const distribution = $("#reactionDistribution");
  distribution.innerHTML = rows
    .map((row) => {
      const percent = Math.round((row.count / total) * 100);
      return `<div class="reaction-row reaction-evidence-trigger" role="button" tabindex="0" data-reaction-field="${escapeHtml(row.field)}" data-reaction-key="${escapeHtml(row.key)}" data-reaction-label="${escapeHtml(row.label)}">
        <div><span>${escapeHtml(row.label)}</span><strong>${row.count}건</strong></div>
        <div class="reaction-track"><span class="reaction-fill ${escapeHtml(row.type)}" style="width:${Math.min(percent, 100)}%"></span></div>
      </div>`;
    })
    .join("") + '<div id="reactionEvidence" class="reaction-evidence-panel" hidden></div>';

  const evidencePanel = $("#reactionEvidence");
  const showEvidence = (trigger) => {
    const { reactionField, reactionKey, reactionLabel } = trigger.dataset;
    if (evidencePanel.dataset.reactionField === reactionField && evidencePanel.dataset.reactionKey === reactionKey) {
      evidencePanel.hidden = !evidencePanel.hidden;
      return;
    }
    evidencePanel.dataset.reactionField = reactionField;
    evidencePanel.dataset.reactionKey = reactionKey;
    evidencePanel.hidden = false;
    evidencePanel.innerHTML = `<strong>${escapeHtml(reactionLabel)} 댓글 · 최대 10개</strong>${renderReactionEvidence(reactionComments[reactionField]?.[reactionKey])}`;
  };
  distribution.querySelectorAll(".reaction-evidence-trigger").forEach((trigger) => {
    trigger.addEventListener("click", () => showEvidence(trigger));
    trigger.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showEvidence(trigger);
      }
    });
  });
}

function renderKeywords(keywords) {
  if (!keywords?.length) {
    $("#keywordCloud").innerHTML = emptyState("아직 키워드가 없습니다", "분석된 댓글의 실제 핵심 단어가 여기에 집계됩니다.");
    return;
  }
  $("#keywordCloud").innerHTML = keywords
    .map((item, index) => `<span class="keyword-chip rank-${Math.min(index + 1, 5)}">
      <strong>${escapeHtml(item.keyword)}</strong><small>${item.comment_count}개 댓글</small>
    </span>`)
    .join("");
}

function renderComments(comments) {
  if (!comments?.length) {
    $("#recentComments").innerHTML = emptyState("저장된 댓글이 없습니다", "수집 후 실제 댓글과 분석 근거가 표시됩니다.");
    return;
  }
  $("#recentComments").innerHTML = comments
    .map((comment) => `<article class="youtube-comment-item">
      <div class="comment-meta"><strong>${escapeHtml(comment.author_display_name)}</strong><span>${escapeHtml(formatDate(comment.published_at))}</span></div>
      <p>${escapeHtml(comment.text)}</p>
      <div class="comment-tags">
        <span>${escapeHtml(sentimentLabels[comment.sentiment] || "미분류")}</span>
        <span>${escapeHtml(categoryLabels[comment.category] || "미분류")}</span>
        ${comment.risk_level && comment.risk_level !== "none" ? `<span class="risk-tag">검토 ${escapeHtml(comment.risk_level)}</span>` : ""}
      </div>
    </article>`)
    .join("");
}

// 과거 영상은 348개까지 쌓인다. 한 번에 그리면 화면이 끝없이 길어진다.
const HISTORICAL_PAGE_SIZE = 6;

// 쪽이 34개면 번호를 다 찍을 수 없다. 현재 쪽 둘레와 처음·끝만 남긴다.
function pageWindow(page, lastPage) {
  const shown = new Set([0, lastPage]);
  for (let i = page - 2; i <= page + 2; i += 1) {
    if (i >= 0 && i <= lastPage) shown.add(i);
  }
  return [...shown].sort((a, b) => a - b);
}

function renderPager(container, total, page, pageSize) {
  const lastPage = Math.ceil(total / pageSize) - 1;
  if (lastPage <= 0) {
    container.innerHTML = "";
    return;
  }
  const numbers = pageWindow(page, lastPage);
  const buttons = numbers.map((number, index) => {
    const gap = index > 0 && number - numbers[index - 1] > 1 ? "<span>…</span>" : "";
    const current = number === page ? ' aria-current="page"' : "";
    return `${gap}<button type="button" data-page="${number}"${current}>${number + 1}</button>`;
  }).join("");
  const first = page * pageSize + 1;
  const last = Math.min(total, (page + 1) * pageSize);
  container.innerHTML = `<button type="button" data-page="${page - 1}"${page === 0 ? " disabled" : ""}>이전</button>`
    + buttons
    + `<button type="button" data-page="${page + 1}"${page === lastPage ? " disabled" : ""}>다음</button>`
    + `<span class="pager-info">${formatNumber(total)}개 중 ${first}–${last}</span>`;
}

function renderHistorical(videos) {
  $("#historicalBadge").textContent = `${videos.length}개 영상`;
  const pager = $("#historicalPager");
  if (!videos.length) {
    $("#historicalVideos").innerHTML = emptyState("과거 영상 활동이 없습니다", "과거 영상 확인을 실행하면 최신 댓글이 별도로 표시됩니다.");
    pager.innerHTML = "";
    return;
  }
  const signalLabels = { insufficient_data: "기준 수집 중", normal: "일반 활동", watch: "관찰", rising: "활동 증가" };
  const formatLabels = { video: "일반 영상", shorts: "Shorts 추정", unknown: "유형 미분류" };
  const renderCards = (items) => items.map((video) => `<article class="historical-video-card">
      ${video.thumbnail_url ? `<img src="${escapeHtml(safeUrl(video.thumbnail_url))}" alt="" />` : ""}
      <div class="historical-card-body">
        <span class="activity-signal normal">${escapeHtml(formatLabels[video.video_format] || "유형 미분류")}</span>
        <span class="activity-signal ${escapeHtml(video.activity_signal)}">${escapeHtml(signalLabels[video.activity_signal] || "기준 수집 중")}</span>
        <h3><a href="${escapeHtml(safeUrl(video.url))}" target="_blank" rel="noreferrer">${escapeHtml(video.title)}</a></h3>
        <dl>
          <div><dt>새 댓글</dt><dd>${video.new_comment_count}건</dd></div>
          <div><dt>공개 조회수</dt><dd>${formatNumber(video.view_count)}</dd></div>
          <div><dt>조회수 변화</dt><dd>${video.view_delta === null ? "기준 부족" : `${video.view_delta >= 0 ? "+" : ""}${formatNumber(video.view_delta)}`}</dd></div>
          <div><dt>댓글 수 변화</dt><dd>${video.comment_delta === null ? "기준 부족" : `${video.comment_delta >= 0 ? "+" : ""}${formatNumber(video.comment_delta)}`}</dd></div>
          <div><dt>최근 댓글</dt><dd>${escapeHtml(formatDate(video.latest_comment_at))}</dd></div>
        </dl>
        <div class="compact-keywords">${(video.keywords || []).map((item) => `<span>${escapeHtml(item.keyword)}</span>`).join("")}</div>
      </div>
    </article>`).join("");

  // 들어오는 목록은 이미 탭에서 고른 유형 하나다. 유형 제목을 또 달면
  // 그 제목이 그리드 칸 하나를 차지해 카드 배치가 밀린다.
  let page = 0;
  const draw = () => {
    const start = page * HISTORICAL_PAGE_SIZE;
    $("#historicalVideos").innerHTML = renderCards(videos.slice(start, start + HISTORICAL_PAGE_SIZE));
    renderPager(pager, videos.length, page, HISTORICAL_PAGE_SIZE);
  };
  pager.onclick = (event) => {
    const button = event.target.closest("button[data-page]");
    if (!button || button.disabled) return;
    page = Number(button.dataset.page);
    draw();
    $("#historicalVideos").scrollIntoView({ block: "start" });
  };
  draw();
}

function renderTopCommenters(authors) {
  const container = $("#topCommenters");
  if (!authors?.length) {
    container.innerHTML = emptyState("반복 작성자가 없습니다", "댓글을 2개 이상 작성한 공개 계정이 표시됩니다.");
    return;
  }
  container.innerHTML = authors.map((author, index) => `
    <article class="author-review-item">
      <div class="author-review-header">
        <div>
          <span class="review-status normal">TOP ${index + 1}</span>
          <h3>${escapeHtml(author.display_name)}</h3>
          <button class="author-comments-toggle" type="button" data-author-comments="${escapeHtml(author.author_channel_id)}">공개 댓글 ${author.total_comment_count}건</button>
          <span class="author-meta-secondary">· 최근 ${escapeHtml(formatDate(author.last_seen_at))}</span>
        </div>
        ${author.channel_url ? `<a href="${escapeHtml(safeUrl(author.channel_url))}" target="_blank" rel="noreferrer">공개 채널 확인 ↗</a>` : ""}
      </div>
      <div class="author-comments-panel" data-author-comments-panel="${escapeHtml(author.author_channel_id)}" hidden>${renderAuthorComments(author.comments)}</div>
    </article>`).join("");
}

function renderAuthorComments(comments) {
  if (!comments?.length) return '<p class="author-evidence-empty">저장된 공개 댓글이 없습니다.</p>';
  return `<div class="youtube-comment-list">${comments.map((comment) => `
    <article class="youtube-comment-item">
      <div class="comment-meta"><strong>${escapeHtml(comment.video_title || "영상 제목 없음")}</strong><span>${escapeHtml(formatDate(comment.published_at))}</span></div>
      <p>${escapeHtml(comment.text)}</p>
      <a href="${escapeHtml(safeUrl(comment.comment_url))}" target="_blank" rel="noreferrer">댓글 원문 보기 ↗</a>
    </article>`).join("")}</div>`;
}

function renderSavedAuthors(authors) {
  const container = $("#savedAuthors");
  if (!authors?.length) {
    container.innerHTML = emptyState("저장된 악성행동 계정이 없습니다", "사람이 악성행동으로 저장한 계정이 여기에 표시됩니다.");
    return;
  }
  container.innerHTML = authors.map((author) => `
    <article class="author-review-item">
      <div class="author-review-header">
        <div><span class="review-status confirmed">저장됨</span><h3>${escapeHtml(author.display_name)}</h3>
          <button class="author-comments-toggle" type="button" data-author-comments="${escapeHtml(author.author_channel_id)}">공개 댓글 ${author.total_comment_count}건</button>
          <span class="author-meta-secondary">· 악성 의심 ${author.suspected_abusive_count}건</span>
        </div>
        ${author.channel_url ? `<a href="${escapeHtml(safeUrl(author.channel_url))}" target="_blank" rel="noreferrer">공개 채널 확인 ↗</a>` : ""}
      </div>
      <div class="author-comments-panel" data-author-comments-panel="${escapeHtml(author.author_channel_id)}" hidden>${renderAuthorComments(author.comments)}</div>
    </article>`).join("");
}

function renderAuthors(authors) {
  $("#flaggedCount").textContent = authors.length;
  if (!authors.length) {
    $("#flaggedAuthors").innerHTML = emptyState("검토가 필요한 계정이 없습니다", "반복성 또는 심각도 기준을 넘은 공개 계정만 표시됩니다.");
    return;
  }
  $("#flaggedAuthors").innerHTML = authors
    .map((author) => {
      const evidence = (author.evidence_comments || [])
        .map((comment) => {
          const confidence = Number.isFinite(Number(comment.confidence))
            ? `${Math.round(Number(comment.confidence) * 100)}%`
            : "—";
          return `<article class="author-evidence-comment">
            <div class="author-evidence-meta">
              <strong>${escapeHtml(comment.video_title || "영상 제목 없음")}</strong>
              <span>${escapeHtml(formatDate(comment.published_at))}</span>
            </div>
            <p>${escapeHtml(comment.text)}</p>
            <div class="comment-tags">
              <span class="risk-tag">${escapeHtml(abuseTypeLabels[comment.abuse_type] || comment.abuse_type || "유형 미분류")}</span>
              <span>위험도 ${escapeHtml(riskLevelLabels[comment.risk_level] || comment.risk_level || "미분류")}</span>
              <span>신뢰도 ${escapeHtml(confidence)}</span>
            </div>
            <a href="${escapeHtml(safeUrl(comment.comment_url))}" target="_blank" rel="noreferrer">댓글 원문 보기 ↗</a>
          </article>`;
        })
        .join("");
      return `<article class="author-review-item">
      <div class="author-review-header">
        <div>
          <span class="review-status ${escapeHtml(author.review_status)}">${author.review_status === "review_required" ? "검토 필요" : "관찰"}</span>
          <h3>${escapeHtml(author.display_name)}</h3>
          <p>전체 ${author.total_comment_count}건 · 악성 의심 ${author.suspected_abusive_count}건 · 최근 ${escapeHtml(formatDate(author.last_seen_at))}</p>
        </div>
        ${author.channel_url ? `<a href="${escapeHtml(safeUrl(author.channel_url))}" target="_blank" rel="noreferrer">공개 채널 확인 ↗</a>` : ""}
      </div>
      <div class="author-evidence-section">
        <strong class="author-evidence-title">악성 의심 댓글 근거</strong>
        ${evidence || '<p class="author-evidence-empty">저장된 근거 댓글을 찾을 수 없습니다.</p>'}
      </div>
      ${author.review_task_id ? `<div class="review-actions author-review-actions" data-admin-only><button type="button" data-review-id="${author.review_task_id}" data-status="excluded">악성 의심 아님</button><button type="button" data-review-id="${author.review_task_id}" data-status="confirmed">악성 의심으로 저장</button></div>` : ""}
    </article>`;
    })
    .join("");
}

async function decideAuthorReview(reviewId, status) {
  const response = await adminFetch(`/operations/reviews/${reviewId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  const result = await readResponsePayload(response);
  if (!response.ok) throw new Error(result.detail || "검토 결과 저장에 실패했습니다.");
  showToast(status === "excluded" ? "악성 의심에서 제외했습니다." : "악성 의심으로 저장했습니다.");
  await loadOverview();
}

function renderActiveVideoCard(video) {
  return `<article class="active-video-card">
    ${video.thumbnail_url ? `<img src="${escapeHtml(safeUrl(video.thumbnail_url))}" alt="" />` : ""}
    <div><span class="active-pill">${video.is_active ? "ACTIVE" : "대표 영상"} · ${escapeHtml(video.format_label || "유형 미분류")}</span><h3>${escapeHtml(video.title)}</h3><p>게시 ${escapeHtml(formatDate(video.published_at))}</p><a href="${escapeHtml(safeUrl(video.url))}" target="_blank" rel="noreferrer">YouTube에서 보기 ↗</a></div>
  </article>`;
}

function renderFormatDashboard(overview) {
  if (!overview) {
    $("#activeStatus").textContent = "수집 전";
    $("#activeDescription").textContent = "이 유형의 영상을 수집해 주세요.";
    $("#activeCommentCount").textContent = "0";
    $("#positiveRate").textContent = "—";
    $("#positiveUnit").textContent = "";
    $("#reactionBadge").textContent = "0건";
    $("#activeVideo").innerHTML = emptyState("현재 수집된 영상이 없습니다", "해당 유형의 영상을 수집하면 분석 결과가 표시됩니다.");
    renderDistribution({}, {});
    renderKeywords([]);
    renderComments([]);
    return;
  }
  const sentiments = overview.sentiments || {};
  const analyzed = Object.values(sentiments).reduce((sum, count) => sum + count, 0);
  const positiveRate = analyzed ? Math.round(((sentiments.positive || 0) / analyzed) * 100) : null;
  $("#activeStatus").textContent = `${overview.format_label} 분석 완료`;
  $("#activeDescription").textContent =
    `${formatDate(overview.last_collected_at)} 기준 · 오늘 댓글 ${overview.today_comment_count}건`;
  $("#activeCommentCount").textContent = overview.comment_count;
  $("#positiveRate").textContent = positiveRate === null ? "—" : positiveRate;
  $("#positiveUnit").textContent = positiveRate === null ? "" : "%";
  $("#reactionBadge").textContent = `${overview.comment_count}건`;
  $("#activeVideo").innerHTML = renderActiveVideoCard(overview.video);
  renderDistribution(sentiments, overview.categories || {}, overview.reaction_comments || {});
  renderKeywords(overview.keywords || []);
  renderComments(overview.recent_comments || []);
}

function renderVideoTabs(formatOverviews, selectedFormat, onSelect) {
  document.querySelectorAll("[data-video-format]").forEach((button) => {
    button.setAttribute("aria-selected", String(button.dataset.videoFormat === selectedFormat));
    button.onclick = () => onSelect(button.dataset.videoFormat);
  });
}

function renderOverview(data) {
  const active = data.active_video;
  const formatOverviews = data.format_overviews || {};
  let selectedFormat = active?.video_format === "shorts" ? "shorts" : "video";
  if (!formatOverviews[selectedFormat]) selectedFormat = Object.keys(formatOverviews)[0] || selectedFormat;
  $("#systemStatus").textContent = "API 정상";
  $("#configBadge").textContent = data.configured ? "설정 완료" : "API 설정 필요";
  $("#configBadge").className = data.configured ? "badge ready" : "badge high";
  const controls = data.collection_control || {};
  document.querySelectorAll("[data-collection-scope]").forEach((button) => {
    button.disabled = button.dataset.collectionBusy === "true"
      || !data.configured
      || controls[button.dataset.collectionScope]?.running;
  });
  const selectFormat = (format) => {
    selectedFormat = format;
    renderVideoTabs(formatOverviews, selectedFormat, selectFormat);
    renderFormatDashboard(formatOverviews[format]);
    renderHistorical((data.historical_videos || []).filter((video) => (video.video_format || "unknown") === format));
  };
  renderVideoTabs(formatOverviews, selectedFormat, selectFormat);
  renderFormatDashboard(formatOverviews[selectedFormat]);
  renderHistorical((data.historical_videos || []).filter((video) => (video.video_format || "unknown") === selectedFormat));
  renderTopCommenters(data.top_commenters || []);
  renderSavedAuthors(data.saved_authors || []);
  renderAuthors(data.flagged_authors || []);
}

function setupYoutubeChat() {
  const drawer = $("#chatDrawer");
  const overlay = $("#chatOverlay");
  const open = () => { drawer.classList.add("open"); drawer.setAttribute("aria-hidden", "false"); overlay.hidden = false; };
  const close = () => { drawer.classList.remove("open"); drawer.setAttribute("aria-hidden", "true"); overlay.hidden = true; };
  const addMessage = (role, text, sources = []) => {
    const node = document.createElement("div");
    node.className = role === "user" ? "user-message" : "assistant-message";
    node.textContent = text;
    $("#chatMessages").appendChild(node);
    if (sources.length) {
      const source = document.createElement("small");
      source.className = "chat-source-note";
      source.textContent = `근거: ${sources.map((item) => item.title || item.video_id || "출처").join(", ")}`;
      $("#chatMessages").appendChild(source);
    }
    $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
  };
  $("#chatOpen").addEventListener("click", open);
  $("#chatClose").addEventListener("click", close);
  overlay.addEventListener("click", close);
  $("#chatMessages").addEventListener("click", (event) => {
    if (event.target.matches(".suggestions button")) {
      $("#chatInput").value = event.target.textContent;
      $("#chatForm").requestSubmit();
    }
  });
  $("#chatForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("#chatInput");
    const message = input.value.trim();
    if (!message) return;
    input.value = "";
    addMessage("user", message);
    try {
      const response = await fetch("/api/agent/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message, context: { page: "youtube" } }) });
      const result = await readResponsePayload(response);
      if (!response.ok) throw new Error(result.detail || "질문 처리에 실패했습니다.");
      addMessage("assistant", result.answer || "답변을 받지 못했습니다.", result.sources || []);
    } catch (error) {
      addMessage("assistant", error.message);
    }
  });
}

async function loadOverview() {
  try {
    const response = await fetch("/youtube/overview");
    const payload = await readResponsePayload(response);
    if (!response.ok) throw new Error(payload.detail || "YouTube 현황을 불러오지 못했습니다.");
    renderOverview(payload);
  } catch (error) {
    $("#systemStatus").textContent = "연결 오류";
    $("#activeStatus").textContent = "불러오기 실패";
    $("#activeDescription").textContent = error.message;
    showToast(error.message);
  }
}

async function runCollection(scope) {
  const button = document.querySelector(`[data-collection-scope="${scope}"]`);
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "등록 중";
  try {
    const response = await adminFetch(`/youtube/run/${scope}`, { method: "POST" });
    const result = await readResponsePayload(response);
    if (!response.ok) throw new Error(result.detail || "YouTube 수집에 실패했습니다.");
    setCollectionButtonsBusy(true);
    showToast(`${result.label} 작업을 등록했습니다. 일반 영상과 Shorts를 순서대로 확인합니다.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.textContent = original;
    await loadOverview();
  }
}

document.querySelectorAll("[data-collection-scope]").forEach((button) => {
  button.addEventListener("click", () => runCollection(button.dataset.collectionScope));
});
document.addEventListener("click", (event) => {
  const commentsButton = event.target.closest("[data-author-comments]");
  if (commentsButton) {
    const panel = commentsButton.closest(".author-review-item")?.querySelector("[data-author-comments-panel]");
    if (panel) panel.hidden = !panel.hidden;
    return;
  }
  const button = event.target.closest("[data-review-id][data-status]");
  if (!button) return;
  decideAuthorReview(button.dataset.reviewId, button.dataset.status).catch((error) => showToast(error.message));
});
setupYoutubeChat();
loadOverview();
