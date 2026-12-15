[English](install.md) · **한국어** · [README](../README.ko.md)

# 설치와 연결

MCP Panel 설치, 에이전트 연결과 제거 방법입니다. 앱의 일상적인 사용법은 [사용 가이드](usage.ko.md)를 참고하세요.

## Windows ZIP

1. [Windows x64 ZIP](https://github.com/eerraa/mcp-panel/releases/download/v0.0.3/mcp-panel-0.0.3-windows-x64.zip)을 내려받습니다. SHA-256은 [릴리스 페이지](https://github.com/eerraa/mcp-panel/releases/tag/v0.0.3)에 있습니다.
2. ZIP 전체를 계속 사용할 폴더에 풉니다. **MCP Panel.exe**, **mcp-panel-gateway.exe**와 `oauth` 폴더를 함께 두세요.
3. **MCP Panel.exe**를 엽니다.

에이전트를 연결하면 게이트웨이 경로가 에이전트 설정에 저장됩니다. 나중에 폴더를 옮겼다면 에이전트를 다시 연결하세요.

ZIP에 공유 OAuth용 Node.js와 `mcp-remote`가 포함되어 있어 Python, Node.js, npm을 따로 설치할 필요가 없습니다. 등록하는 서버는 `uvx`, `npx`, Docker 같은 자체 런타임이 필요할 수 있습니다.

### AppSandbox 어댑터 사용하기

로컬 AppSandbox 서비스를 사용하려면 MCP Panel에 stdio 서버를 추가하세요. 실행 명령에 ZIP에 포함된 `mcp-panel-gateway.exe`의 절대 경로를 넣고 인수에 `["--appsandbox"]`를 입력합니다. 에이전트의 기존 `--profile` 등록은 유지하세요. 어댑터가 요청할 때마다 서비스의 최신 연결 정보를 읽습니다. AppSandbox 서비스가 필요하며 별도로 Python을 설치할 필요는 없습니다.

## 에이전트 연결

1. 창 위쪽의 **에이전트 연결**을 누릅니다.
2. Claude Code, Codex, Pi, Antigravity 중 사용할 에이전트의 **연결**을 누릅니다.
3. 등록할 내용과 설정 파일 위치를 확인하고 **연결하기**를 누릅니다.
4. 에이전트에서 MCP를 다시 연결하거나 새 세션을 시작합니다.

연결하면 에이전트 설정에 `mcp-panel` 항목 하나만 추가하고 다른 서버는 그대로 둡니다. 프로필이 없으면 빈 프로필을 만들고, 이미 있으면 그 프로필의 서버와 권한을 사용합니다. 한 에이전트만 연결해도 됩니다.

에이전트 세션이 이전 MCP 이름을 기억하고 있다면 새 세션을 시작하거나 MCP를 다시 연결하세요. T3, Paseo, Orca 같은 호스트가 에이전트에 서버를 직접 주입하는 경우 같은 서버를 중복 주입하지 마세요. 호스트와 클라이언트의 내장 도구는 MCP Panel과 별개입니다.

## 도구 노출 방식 선택

에이전트는 두 방식 중 하나로 도구를 봅니다. Codex와 Antigravity의 방식은 **에이전트 연결**에서 선택해 저장한 뒤 해당 에이전트의 MCP를 다시 연결하세요.

| 클라이언트 | 권장 방식 | 작동 방식 |
|---|---|---|
| Codex | 개별 검색 | 허용된 도구를 Codex 자체 검색 색인에 전달합니다. `omit_tools_from = ["direct"]`로 등록해 처음부터 노출하지 않습니다. |
| Antigravity | 개별 검색 | 도구 이름을 표시하고 각 스키마를 디스크에 캐시합니다. CLI 시험에서 과제별 토큰 차이가 컸습니다. |
| Claude Code, Pi, 기타 | 공통 도구 | 도구 세 개로 검색·상세 조회·호출을 처리합니다. Pi에서는 이 세 개만 direct로 등록합니다. |

Codex 환경이 도구 검색을 지원하지 않거나 Antigravity가 스키마 캐시를 쓰지 못하면 **공통 도구**를 사용하세요. 결과 필터, 이어 읽기, Context7 복합 조회는 공통 도구에서만 제공합니다. 개별 검색에서는 도구 이름이 `서버__도구`로 바뀌므로 에이전트의 기존 승인 규칙과 스킬을 확인하세요. 방식별로 에이전트에게 보이는 내용은 [에이전트용 안내](agents.ko.md), 비용 차이는 [도구 노출과 토큰](tokens.ko.md)을 참고하세요.

## 다른 클라이언트

**에이전트 연결 → 다른 클라이언트용 설정**에서 Cursor, Windsurf, VS Code, VS Code Insiders, Claude Desktop, Gemini CLI의 기본 사용자 설정 파일이 있는지 확인하고, 기존 프로필을 연결하는 설정 예시를 볼 수 있습니다. 파일이 감지되어도 실제 설치나 호환성이 검증된 것은 아닙니다. MCP Panel은 이 파일을 수정하지 않습니다. 해당 클라이언트와 프로필을 공유하려는 경우에만 예시를 직접 병합하세요.

### 게이트웨이 직접 등록

[예제 프로필](../profile.example.json)을 저장소 밖에 복사해 편집합니다. 클라이언트에서 `mcp-panel`이라는 stdio 서버를 만드세요.

- **ZIP** · 명령은 `mcp-panel-gateway.exe`의 절대 경로, 인수는 `--profile`과 프로필 절대 경로입니다.
- **소스 설치** · 명령은 `python.exe`의 절대 경로이고, 인수를 한 줄에 하나씩 지정합니다.

~~~text
-I
-B
-u
<설치 폴더의 절대 경로>\gateway.py
--profile
<프로필 JSON의 절대 경로>
~~~

개별 검색을 쓰려면 `--client codex` 또는 `--client antigravity`를 추가합니다. Codex는 서버 항목에 `omit_tools_from = ["direct"]`도 지정합니다. `--client`를 생략하면 공통 도구를 사용합니다.

### 프로필 형식

프로필은 `mcpServers` 객체를 가진, 사용자가 신뢰하는 실행 설정입니다.

- **stdio** · `command`, `args`와 선택적 `env`, `env_vars`, `env_from`, `cwd`.
- **HTTP** · `url`. 외부 주소는 HTTPS만, 루프백 주소는 HTTP도 허용합니다. `env_http_headers`에 헤더 이름과 환경 변수 이름을 연결하거나 `bearer_token_env_var`를 사용합니다. 비밀 값은 프로필에 넣지 마세요.
- **공통 항목** · `enabled`, `description`, `startup_timeout_sec`, `tool_timeout_sec`, `enabled_tools`, `disabled_tools`, `confirm_tools`, `read_tools`, `pinned_tools`. 각 의미는 [사용 가이드](usage.ko.md#권한과-승인)에 있습니다.

게이트웨이는 요청별 JSON 응답과 Streamable HTTP의 SSE 응답을 지원합니다. SSE 전용 HTTPS 서버는 **서버 추가 → OAuth 로그인 서버 → SSE**에서 번들 어댑터로 연결합니다. 리소스, 프롬프트, 서버 주도 샘플링은 중계하지 않습니다.

## 소스 설치와 업데이트

Python 3.11 이상과 Tk가 필요합니다. 소스 설치에서 OAuth를 쓰려면 Node.js와 npm도 필요합니다. 저장소 루트에서 실행합니다.

~~~powershell
python -I -B install.py          # 설치 또는 업데이트
python -I -B install.py --check  # 설치 파일 해시 비교
~~~

새 설치와 업데이트는 같은 방식으로 처리합니다. 설치 관리자는 `~\.agents\bin\mcp-panel`의 실행 코드와 문서를 교체하고 사용자 프로필은 유지합니다. 설치 파일을 직접 수정했다면 충돌 검사 결과를 먼저 확인하세요. 현재 npm 모듈을 유지하려면 `--offline`을 사용합니다.

명령줄에서 연결 상태를 확인하거나 노출 방식을 바꿀 수 있습니다. `--client`를 생략하면 연결된 모든 에이전트에 적용합니다. `--dry-run`은 저장하지 않고 예상 변경 수만 보여 줍니다.

~~~powershell
$panel = Join-Path $HOME '.agents\bin\mcp-panel'
python -I -B "$panel\manage.py" check
python -I -B "$panel\manage.py" optimize --client codex --dry-run
python -I -B "$panel\manage.py" common --client antigravity --dry-run
~~~

ZIP을 직접 빌드하려면 [빌드와 검증](development.ko.md)을 참고하세요.

## 연결 해제와 제거

**에이전트 연결 → 연결 해제**는 해당 에이전트의 `mcp-panel` 항목만 제거합니다. 프로필, 도구 목록, OAuth 로그인은 유지됩니다. 에이전트에서 MCP를 다시 연결해 반영하세요. 직접 수정한 Codex TOML 블록의 형식이 다르면 자동 변경을 중단하므로 원본 파일에서 직접 정리하세요.

소스 설치는 이를 사용하는 에이전트를 모두 연결 해제한 뒤 `python -I -B install.py --remove`를 실행합니다. 변경되지 않은 설치 파일만 제거하며 프로필, 인증 자료, npm 모듈과 바로 가기는 유지합니다. ZIP은 압축을 푼 폴더를 삭제하면 됩니다.

## 사용자 폴더의 파일

| 사용자 홈 아래 경로 | 내용 |
|---|---|
| `.agents/bin/mcp-panel` | 소스 설치 코드와 선택형 OAuth 모듈 |
| `.agents/mcp-panel/profiles/<client>.json` | claude, codex, pi, antigravity 프로필 |
| `.agents/mcp-panel/profiles/.panel-cache` | 프로필 경로와 서버 설정별 도구 목록, 사용 통계. 요청 인수와 결과는 저장하지 않음 |
| `.agents/mcp-panel/auth/<server>` | 해당 서버의 OAuth 로그인 자료 |
| `.agents/mcp-panel/language.txt` | 화면 언어 선택 (시스템 설정, 영어, 한국어) |
| `.agents/mcp-panel/local-ports.json` | 사용자가 지정한 STDIO 포트 표시 설정 |

`auth` 폴더는 현재 Windows 사용자 전용으로 취급하고 공유·동기화·Git 추적에서 제외하세요.
