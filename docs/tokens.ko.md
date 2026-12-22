[English](tokens.md) | **한국어**

[MCP Panel](../README.ko.md) · [시작하기](start.ko.md) · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 도구 노출과 토큰 비용

게이트웨이가 서버에 연결하는 시점과 클라이언트가 모델에 도구 스키마를 보내는 시점은 서로 독립적입니다. 두 모드 모두 게이트웨이는 시작할 때 로컬 캐시만 읽습니다. 같은 `mcp-panel` 항목 하나를 등록한 두 에이전트도 모델에 보내는 도구 수는 크게 다를 수 있습니다.

## 노출 방식과 비용

| 방식 | 게이트웨이가 반환하는 도구 목록 | 고려할 비용 |
|---|---|---|
| 개별 검색 | 허용된 도구를 `server__tool` 이름으로 반환합니다. 저장 목록이 없는 서버는 색인용 도구 하나를 반환합니다. | 클라이언트가 검색과 스키마 로드를 지연할 수 있어야 유리합니다. 이름 목록 자체도 토큰을 씁니다. |
| 공통 도구 | `search_tools`, `describe_tool`, `call_tool`과 사용자가 명시적으로 바로 노출한 읽기 도구 | 서버와 도구 이름을 모르면 검색 왕복이 늘어납니다. 승인 하나가 여러 도구에 적용되므로 프로필별 권한을 검토하세요. |

Codex와 Antigravity는 개별 검색이 기본이며, Codex에는 `omit_tools_from = ["direct"]`로 등록합니다. Claude Code와 Pi는 공통 도구가 기본입니다. 클라이언트 버전, 모델, 도구 검색 지원에 따라 같은 작업도 비용이 달라집니다. 설정 절차는 [도구 노출 방식 선택](configuration.ko.md#도구-노출-방식-선택)을 참고하세요.

## 작업 한 번에서 줄일 수 있는 비용

- **탐색.** 도구와 인수를 알면 바로 호출합니다. 공통 검색은 정확한 이름, 동의어, BM25로 후보를 좁힙니다. 세부 조건이 필요할 때만 전체 스키마를 조회합니다.
- **결과.** 읽기 도구에 `select`, `find`, `page_size`를 지정해 모델에 보낼 분량을 줄입니다. 이어 읽기는 같은 프로세스 메모리의 결과를 재사용합니다. 오류나 안전하게 줄일 수 없는 응답은 원본으로 반환합니다.
- **권한.** 두 모드 모두 허용·차단 목록을 적용합니다. 도구 목록을 줄이는 것만으로 실행이 제한되지는 않습니다. 개별 검색에서 스키마가 바뀌면 목록을 갱신하고 클라이언트를 다시 연결합니다.

에이전트가 이 기능을 쓰는 방법은 [에이전트용 안내](agents.ko.md)에 있습니다. 바로 노출은 초기 목록이 커지는 대신 왕복이 줄어듭니다. [바로 노출](usage.ko.md#바로-노출)을 참고하세요.

## 내 프로필 측정

캐시가 채워진 프로필을 `measure.py`에 지정합니다. 캐시만 읽으며 도구를 실행하거나 모델에 전송하지 않습니다. 첫 실행 시 uv가 의존성과 토크나이저를 내려받을 수 있습니다.

Rust 버전은 `--gateway`에 본인이 신뢰하는 설치본의 실행 파일을 지정합니다. 게이트웨이는 저장된 목록만 읽어 토크나이저에 전달합니다. Python 버전은 이 옵션을 빼고 `~/.agents/mcp-panel/profiles/` 아래의 기존 프로필을 지정하세요.

~~~powershell
$panel = Read-Host 'MCP Panel folder'
uv run --no-project --with tiktoken python -B measure.py --gateway "$panel\mcp-panel-gateway.exe" --by-server --query list_directory "$panel\data\profiles\codex.json"
~~~

모든 값은 JSON의 o200k_base 토큰 수입니다.

| 항목 | 의미 |
|---|---|
| `full_lists` | 저장된 도구 목록 전체의 합. 캐시가 없는 서버는 빠집니다. |
| `gateway_list` | 공통 도구 모드에서 반환하는 목록 |
| `instructions` | 초기 지침 |
| `search_result` | `--query`의 검색 결과 한 건 |
| `description` | 그 결과의 `describe_tool` 응답 |

`--save-pin-costs`를 추가하면 바로 노출 추천 화면에 표시할 식별자와 선언 크기를 Rust 버전에서는 `data/usage/`에, Python 버전에서는 프로필 옆 `.panel-cache`에 저장합니다. 빼면 결과만 출력합니다.

이 수치에는 클라이언트 자체의 지연 로드, 대화 내역, 도구 결과, 청구 내역이 포함되지 않습니다. 실제 사용량을 비교하려면 같은 모델, 과제, 권한, 목록으로 새 세션을 시작하세요. 도구 없이 끝나는 과제와 여러 도구가 필요한 과제를 나누고, 완료 여부, 호출 수, 입력·캐시·출력 토큰을 함께 기록하세요. JSON 크기만으로 호스트 자체 지연 검색 대비 절감률을 계산할 수는 없습니다.

## 참고 자료

- [Codex 설정](https://learn.chatgpt.com/docs/config-file/config-reference) · [OpenAI Tool Search](https://developers.openai.com/api/docs/guides/tools-tool-search/) · [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching/) — 클라이언트가 표시하는 도구와 API가 모델에 보내는 도구 정의의 차이를 설명합니다. 캐시 정책은 모델 제공자마다 다를 수 있습니다.
- [Claude Code MCP](https://code.claude.com/docs/en/mcp#configure-tool-search) · [Pi MCP](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/mcp.md#control-tool-exposure) · [Antigravity MCP](https://antigravity.google/docs/mcp/) — 클라이언트별 기본 검색과 예외 제어.
- [FastMCP Tool Search](https://gofastmcp.com/docs/servers/transforms/tool-search) — 탐색과 실행의 분리, BM25 검색. 검색 결과에 보이지 않는다고 접근이 차단된 것은 아닙니다.
- [Cloudflare Code Mode](https://blog.cloudflare.com/code-mode-mcp/) · [Anthropic Code Execution with MCP](https://www.anthropic.com/research/code-execution-with-mcp) · [Advanced Tool Use](https://www.anthropic.com/research/advanced-tool-use) — 중간 결과와 반복 호출을 모델 밖으로 옮기는 원칙.
- [Context Mode](https://github.com/mksglu/context-mode) — 큰 응답을 로컬에서 검색하는 구현 사례. MCP Panel은 이어 읽기 결과를 프로세스 메모리에만 보관합니다.
- [MCP 도구 명세](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) — 구조화 결과와 텍스트 호환성, 도구 주석의 신뢰 범위.
