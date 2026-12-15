# 도구 노출과 토큰 측정

게이트웨이가 백엔드에 연결하는 시점과 클라이언트가 모델에 도구 스키마를 보내는 시점은 서로 독립적입니다. 게이트웨이는 두 모드 모두 시작할 때 로컬 캐시를 읽습니다. 각 에이전트에서 등록한 서버가 하나여도 모델에 전달되는 도구 수는 다를 수 있습니다.

## 노출 방식 선택

| 방식 | 게이트웨이가 반환하는 도구 목록 | 고려할 비용 |
|---|---|---|
| 개별 검색 | 허용된 도구를 `서버__도구` 이름으로 반환합니다. 캐시가 없으면 목록을 생성할 도구를 제공합니다. | 클라이언트가 검색과 스키마 로드를 지연할 수 있어야 유리합니다. 이름 목록 자체도 토큰을 쓸 수 있습니다. |
| 공통 도구 | `search_tools`, `describe_tool`, `call_tool`과 사용자가 명시적으로 고정한 읽기 도구만 반환합니다. | 서버와 도구 이름을 모르면 검색 왕복이 늘어납니다. 공통 실행 승인이 여러 도구에 적용되므로 프로필별 권한을 검토하세요. |

Codex와 Antigravity에서는 개별 검색을 기본으로 사용합니다. Codex 등록에 `omit_tools_from = ["direct"]`를 지정합니다. Claude Code와 Pi의 기본 경로는 공통 도구입니다. 클라이언트 버전, 모델과 도구 검색 지원에 따라 같은 작업도 비용이 달라질 수 있습니다.

## 한 번의 작업에서 줄일 수 있는 비용

- **탐색** · 도구와 인수를 이미 알면 바로 호출합니다. 공통 검색은 정확한 도구명, 동의어와 BM25 점수로 후보를 좁힙니다. 세부 조건이 필요한 경우에만 전체 스키마를 조회합니다.
- **결과** · 읽기 도구에 `select`, `find`, `page_size`를 지정해 모델에 보낼 분량을 제한합니다. 이어 읽기는 같은 프로세스의 메모리에 있는 결과를 재사용합니다. 오류나 안전하게 축약할 수 없는 응답은 원본으로 반환합니다.
- **권한** · 두 모드 모두 허용 및 차단 정책을 적용합니다. 도구 목록을 줄이는 것만으로 실행 권한을 제한할 수는 없습니다. 개별 검색에서 스키마가 달라진 경우 목록을 갱신하고 클라이언트를 다시 연결합니다.

## 측정 방법

캐시가 채워진 프로필 경로를 지정합니다. `measure.py`는 캐시에서만 읽습니다. 첫 실행 시 uv가 의존성과 토크나이저를 내려받을 수 있습니다.

~~~powershell
uv run --no-project --with tiktoken python -B measure.py --by-server --query list_directory "$HOME\.agents\mcp-panel\profiles\codex.json"
~~~

`full_lists`는 저장된 도구 목록의 JSON 크기를 합한 값입니다. `gateway_list`는 공통 모드에서 반환할 목록의 크기입니다. `instructions`, `search_result`, `description`은 각각 초기 지침, 검색 결과 한 건, 해당 도구 상세 응답입니다. 단위는 o200k_base 토큰입니다. 캐시가 없는 서버는 전체 목록 합계에서 빠집니다.

실제 청구량을 비교할 때는 같은 모델과 과제, 동일한 권한과 목록으로 새 세션을 시작합니다. 도구 없이 끝나는 과제와 여러 도구가 필요한 과제를 나누고, 완료 여부와 호출 수, 입력·캐시·출력 토큰을 함께 기록하세요. JSON 크기 차이만으로 호스트의 지연 검색 대비 절감률을 계산할 수 없습니다.

## 참고 자료


- [Codex 설정](https://developers.openai.com/codex/config-reference/) · [OpenAI Tool Search](https://developers.openai.com/api/docs/guides/tools-tool-search/) · [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching/) — 호스트의 노출 면과 API 차원의 지연 선언은 구분한다. 모델 제공자별로 캐시 정책이 다를 수 있다.
- [Claude Code MCP](https://code.claude.com/docs/en/mcp#configure-tool-search) · [Pi MCP](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/mcp.md#control-tool-exposure) · [Antigravity MCP](https://antigravity.google/docs/mcp/) — 클라이언트별 기본 검색과 예외 제어를 확인했다.
- [FastMCP Tool Search](https://gofastmcp.com/servers/transforms/tool-search) — 도구 탐색과 실행 분리, BM25 검색. 검색 결과에 보이지 않는다는 이유로 접근이 차단된다고 판단하지 않는다.
- [Cloudflare Code Mode](https://blog.cloudflare.com/code-mode-mcp/) · [Anthropic Code Execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp) · [Advanced Tool Use](https://www.anthropic.com/research/advanced-tool-use) — 중간 결과와 반복 호출을 모델 밖으로 옮기는 원칙을 채택한다.
- [Context Mode](https://github.com/mksglu/context-mode) — 큰 응답을 로컬에서 검색하는 구현 사례다. MCP Panel의 이어 읽기 결과는 프로세스 메모리에만 보관한다.
- [MCP 도구 명세](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) — 구조화 결과와 텍스트 호환성, 도구 주석의 신뢰 범위를 확인했다.
