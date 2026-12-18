# 요구사항–코드–테스트 추적표

| 요구사항 | 구현 위치 | 검증 위치 |
|---|---|---|
| REQ-DOC-002 문단 파싱 | `wiki_scraper.parse_wiki_html` | `test_parse_wiki_html_builds_section_snapshot` |
| REQ-DOC-004 상세 링크 필터 | `wiki_scraper.parse_wiki_html` | `test_parse_wiki_html_collects_only_explicit_detail_links` |
| REQ-DOC-002 사이트 footer 제거 | `wiki_content.strip_site_boilerplate`, `wiki_scraper.parse_wiki_html` | `test_parse_wiki_html_stops_before_site_footer` |
| REQ-DOC-005 깊이 1 | `wiki_service.check_document` | `test_check_document_fetches_new_detail_document_without_following_grandchildren` |
| REQ-DOC-006 최대 5개·중복 방지 | `wiki_service.sync_detail_links` | `test_sync_detail_links_registers_only_five_depth_one_children_without_duplicates` |
| REQ-CHG-001 기준선 | `wiki_service.save_and_compare` | API·service 테스트 |
| REQ-CHG-002 동일 해시 | `wiki_service.save_and_compare` | 수집 회귀 테스트 |
| REQ-CHG-003 문단 diff | `wiki_diff.compare_sections` | `test_compare_sections_detects_added_modified_deleted` |
| REQ-CHG-004 출처 문서명 | `routers.wiki.get_document_overview`, `list_changes` | `test_overview_returns_document_tree_and_change_source_document` |
| REQ-RAG-001 청킹 | `wiki_rag.build_chunks` | `test_build_chunks_preserves_section_and_splits_paragraphs` |
| REQ-RAG-003 하이브리드 검색 | `wiki_rag.hybrid_search` | `test_hybrid_search_combines_keyword_and_vector_scores` |
| REQ-RAG-003 실제 본문 보존·footer 제외 | `wiki_content.strip_site_boilerplate`, `wiki_rag.hybrid_search` | `test_hybrid_search_preserves_content_before_site_boilerplate` |
| REQ-RAG-004 가족 검색 | `wiki_rag.search_document` | `test_search_parent_document_includes_linked_child_and_document_name` |
| REQ-RAG-006 근거 전용 답변 | `wiki_chat.generate_grounded_answer` | `test_grounded_answer_keeps_only_cited_source_indexes` |
| REQ-RAG-007 근거 없음 | `wiki_chat.NOT_FOUND_ANSWER` | `test_grounded_answer_returns_not_found_without_sources` |
| REQ-RAG-008 timeout 구분 | `wiki_chat.generate_grounded_answer` | `test_grounded_answer_does_not_report_timeout_as_missing_evidence` |
| REQ-RAG-008 직접 질문 502 | `routers.wiki.ask_wiki` | `test_wiki_ask_returns_502_when_ollama_chat_times_out` |
| REQ-AGT-002 규칙 라우팅 | `wiki_agent._route_explicit_intent` | `test_select_tool_routes_*_without_llm` |
| REQ-AGT-003 Function Calling | `wiki_agent.select_tool` | `test_select_tool_uses_ollama_function_call_and_page_document_id` |
| REQ-AGT-004 화면 ID 강제 | `wiki_agent.select_tool` | 같은 Function Calling 테스트 |
| REQ-AGT-006 채팅 저장 | `routers.chat.chat`, `chat_history` | `test_chat_saves_messages_and_history` |
| REQ-UI-001 문서 트리 | `routers.wiki`, `static/app.js` | `test_dashboard_renders_document_tree_and_change_document_name` |
| REQ-UI-003 근거 표시 | `static/app.js` | `test_chat_ui_is_enabled_and_sends_page_context` |

## 사용법

기능을 변경할 때 다음 순서로 이 표를 갱신한다.

1. 요구사항 ID를 추가하거나 수정한다.
2. 실패 테스트를 먼저 작성한다.
3. 구현 위치를 연결한다.
4. 테스트가 의미를 실제로 증명하는지 검토한다.
5. CHANGELOG와 필요 시 ADR을 갱신한다.
