[English](agents.md) | **한국어**

[MCP Panel](../README.ko.md) · [시작하기](start.ko.md) · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 에이전트의 도구 호출 방법

에이전트와 스킬 작성자를 위한 호출 지침입니다. `initialize`에 나오는 서버 이름과 사용 가능한 도구를 확인해 호출 방식을 선택합니다. [프로필 권한](configuration.ko.md#권한과-승인)은 사용자가 관리합니다.

- **공통 도구 모드** · `search_tools`, `describe_tool`, `call_tool`과 사용자가 바로 노출하도록 지정한 `server__tool`이 표시됩니다.
- **개별 검색 모드** · 하위 도구마다 `server__tool` 이름의 도구가 하나씩 보입니다(Codex, Antigravity).

## 공통 도구 모드

### 찾기, 확인, 호출

1. 서버, 도구 이름, 인수를 이미 알면 바로 `call_tool`을 호출합니다. 검색을 건너뛰세요.
2. 모르면 `query`로 `search_tools`를 호출하고, 서버를 알면 `server`도 지정합니다.
3. 결과에 `needsDetail`이 있으면 호출 전에 `describe_tool`로 전체 스키마를 확인합니다. 결과의 예시는 자동으로 실행되지 않습니다.
4. `server`, `name`, `arguments`로 `call_tool`을 호출합니다.

아래 예시는 Filesystem 서버를 `files`로 등록하고 `C:/Work`를 허용한 경우입니다.

| 도구 | 입력 | 결과 |
|---|---|---|
| `search_tools` | `{}` | 프로필의 서버 목록과 색인된 도구 수 |
| `search_tools` | `{"query":"list_directory","limit":1}` | 저장된 목록에서 정확한 이름 우선 검색 |
| `search_tools` | `{"server":"files","refresh":true}` | 해당 서버에만 연결해 목록 갱신 |
| `describe_tool` | `{"server":"files","name":"list_directory"}` | 한 도구의 설명과 입력 스키마 |
| `call_tool` | `{"server":"files","name":"list_directory","arguments":{"path":"C:/Work"}}` | 서버가 허용한 폴더의 항목 |

### `search_tools` 동작

- `server` 없이 검색하면 저장된 목록만 읽고 서버에 연결하지 않습니다. 색인된 적 없는 서버는 `indexed: null`이며, 그 서버를 `server`로 지정해 검색하면 첫 연결을 시작합니다.
- 질의 검색은 기본 3개를 반환합니다. 정확한 이름은 동명 후보부터 보여 주고, 서버 목록 조회는 8개씩 반환합니다. `limit`은 최대 25입니다. 다음 페이지는 `nextOffset`을 `offset`으로 전달합니다.
- 정확한 이름, 한·영 동의어와 로컬 BM25로 순위를 매깁니다. 설명 요약은 120자로 자릅니다.
- `indexesOlderThan7Days`는 저장 목록이 오래된 서버입니다. 검색은 자동으로 갱신하지 않으므로 필요하면 서버 하나에 `refresh: true`를 지정하세요.
- `mcp__files__list_directory` 같은 스킬 이름은 `query`로, 또는 `server`와 함께 `name`으로 사용할 수 있습니다. 예전 서버 이름을 호스트에 따로 등록하지 마세요. 예전 이름을 직접 호출하도록 고정된 클라이언트는 `call_tool`로 바꿔야 합니다.

### 필요한 결과만 읽기

아래는 `server`, `name`, `arguments`와 같은 수준의 `call_tool` 최상위 인수입니다. 지정하지 않으면 원본 MCP 응답을 그대로 반환합니다. 검토된 읽기 도구와 사용자가 `read_tools`에 지정한 도구에서만 동작하며, 그 외에는 요청을 보내지 않고 거절합니다.

~~~json
{"server":"appsandbox","name":"api_version","select":["/version","/apiVersion"]}
~~~

- `select`: JSON Pointer 1~32개. `/items/0/name`은 첫 항목의 이름입니다.
- `find`: 문자열을 포함하는 줄만 남깁니다(대소문자 무시). `select`와 함께 쓰면 필드 선택이 먼저입니다.
- `page_size`: 256~16,384자. 길면 `more`, `totalChars`, `cursor`가 반환됩니다.
- `cursor`: 같은 `server`, `name`에 `cursor`만 추가하고 `arguments` 없이 다시 호출합니다. `find`나 `select`를 함께 주면 원본 서버를 다시 호출하지 않고 캐시된 결과를 다시 필터링합니다.

결과는 게이트웨이 프로세스 메모리에 최대 5분, 원문 UTF-8 기준 총 32 MiB 또는 64건까지 보관하며 오래된 것부터 지웁니다. 설정 변경, 재연결, 만료 시 커서는 끝납니다. 같은 게이트웨이를 공유하는 곳에서 커서를 재사용할 수 있으므로 다른 대화로 전달하지 마세요.

필터는 접근 제한 수단이 아닙니다. 오류, 이미지, 메타데이터, 불일치하는 구조화 결과, 필드 누락이나 처리 한도 초과 응답은 원본으로 반환합니다. 텍스트 필터는 일치하지 않는 줄을 버리므로 경고, 정밀 수치, 출처가 중요하면 원본을 사용하세요.

### Context7 복합 조회

Context7 `resolve-library-id`에 `then_docs: true`를 지정하고 `arguments`에 `libraryName`과 `query`를 넣습니다. 검토된 두 도구가 모두 허용되고 제목이 정확히 일치하는 후보가 하나뿐이면 `query-docs`로 이어지고, 아니면 첫 결과에서 멈춥니다. 두 단계 각각 승인이 적용됩니다. 문서 결과를 이어 읽을 때 도구 이름은 `query-docs`입니다.

### 바로 노출 도구

사용자가 자주 쓰는 읽기 도구를 바로 노출할 수 있습니다. `appsandbox__api_version`처럼 `server__tool` 이름으로 보이며 일반 도구처럼 호출합니다. 세션 동안 고정되며, 바뀌었다는 오류가 나오면 사용자에게 MCP 재연결을 요청하세요.

## 개별 검색 모드

허용된 도구가 `files__list_directory`처럼 `server__tool` 이름으로 보입니다. 너무 길거나 구분자와 충돌하거나 지원하지 않는 문자가 있는 이름은 `___`와 해시가 붙은 짧은 이름으로 바뀝니다. 클라이언트 자체의 도구 검색으로 찾으세요.

- 공통 `search_tools`, `describe_tool`, `call_tool`과 결과 필터, 이어 읽기, `then_docs`는 사용할 수 없습니다.
- 저장된 목록이 없는 서버는 이름에 `index_tools`가 들어간 도구 하나로 보입니다. 인수 없이 호출해 색인한 뒤, 사용자에게 MCP 재연결을 요청해 도구를 불러오세요.
- 목록 저장 후 도구 스키마가 바뀌었으면 호출을 중단합니다. 사용자에게 갱신과 재연결을 요청하세요.

## 권한과 승인

사용할 수 있는 범위는 사용자의 프로필이 정합니다. 두 모드 모두 검색·상세 조회·호출에 같은 규칙이 적용됩니다.

- 허용 목록 밖이거나 차단 목록에 있는 도구는 검색되지 않고 호출할 수 없습니다.
- 일부 도구는 사용자가 로컬 창에서 매번 승인해야 합니다. 거절하거나 90초가 지나면 도구 호출을 보내지 않습니다. 거절된 호출을 스스로 재시도하지 마세요.
- 공통 도구 모드에서 호스트의 승인은 하위 도구별이 아니라 `call_tool` 전체에 적용됩니다.
- 도구 목록이 짧아졌다고 해서 권한이 생기거나 사라지지는 않습니다.

## 오류와 복구

| 메시지 (시작 부분) | 대응 |
|---|---|
| `Unknown tool. No call sent.` | 해당 서버를 다시 검색합니다. 후보가 함께 올 수 있습니다. |
| `Tool is not allowed in this profile.` | 멈춥니다. 권한은 사용자만 바꿀 수 있습니다. |
| `Tool definition changed.` / `Catalog changed.` / `Profile changed.` | 사용자에게 목록 갱신과 MCP 재연결을 요청합니다. |
| `Result views require a reviewed read tool.` | `select`, `find`, `page_size`, `cursor` 없이 다시 호출합니다. |
| `Server refused the connection.` | 서비스 실행 여부를 확인합니다. 공통 도구 모드에서는 해당 서버를 `refresh: true`로 검색하고 개별 검색 모드에서는 사용자에게 목록 갱신을 요청합니다. |
| `MCP initialization failed.` / `Server unavailable…` | 앱, 로그인, 프로필 확인을 사용자에게 요청합니다. |

MCP Panel은 도구 호출을 자동으로 재전송하지 않습니다. 변경 작업 중 응답이 끊겼다면 다시 호출하기 전에 결과를 확인하세요. 하위 서버와 OAuth 어댑터는 자체 재시도 정책을 가질 수 있습니다.

요청을 취소하면 대기 중인 작업을 건너뛰거나 진행 중인 통신을 중단합니다. 하위 앱에서 이미 시작된 작업의 취소나 되돌리기는 보장하지 않습니다. 서로 다른 서버는 최대 8개까지 병렬로 처리하고, 같은 서버의 요청은 순서대로 처리합니다.

사용자가 직접 확인할 사항은 [문제 해결](troubleshooting.ko.md)을 참고하세요.
