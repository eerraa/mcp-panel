[English](start.md) | **한국어**

[MCP Panel](../README.ko.md) · **시작하기** · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 첫 MCP 서버 연결하기

에이전트 하나에 Time 서버를 연결해 서울 시각을 조회합니다. 다른 에이전트에서도 같은 서버를 쓰려면 마지막 단계에서 사용 대상을 추가합니다.

## Windows에 설치하기

1. [Windows x64 ZIP](https://github.com/eerraa/mcp-panel/releases/download/v0.0.4/mcp-panel-0.0.4-windows-x64.zip)과 [SHA-256 파일](https://github.com/eerraa/mcp-panel/releases/download/v0.0.4/mcp-panel-0.0.4-windows-x64.zip.sha256)을 내려받습니다. 실행 파일에는 코드 서명이 없습니다. 다운로드 폴더에서 PowerShell을 열고 다음 명령을 실행합니다. 결과의 해시가 SHA-256 파일의 첫 번째 값과 다르면 설치를 중단하세요.

   ~~~powershell
   Get-FileHash .\mcp-panel-0.0.4-windows-x64.zip -Algorithm SHA256
   ~~~

2. 에이전트 설정에 게이트웨이 경로가 저장되므로 설치할 폴더를 먼저 정합니다. 이 폴더에 ZIP 전체를 풀고 **MCP Panel.exe**, **mcp-panel-gateway.exe**, `oauth` 폴더를 함께 둡니다.
3. **MCP Panel.exe**를 실행합니다. Windows 표시 언어가 한국어이면 한국어로, 그 외에는 영어로 열립니다. **보기 → 언어**에서 변경한 뒤 앱을 다시 시작하면 적용됩니다.

배포본에는 MCP Panel 실행에 필요한 Python과 공유 OAuth용 Node.js가 포함됩니다. 등록하는 서버에 따라 별도 프로그램이 필요할 수 있습니다. 현재 Windows 계정의 권한으로 명령이 실행되므로 연결 전에 패키지와 인수를 확인하세요.

## 에이전트 연결하기

**에이전트 연결**을 열고 Claude Code, Codex, Pi, Antigravity 중 사용할 에이전트 옆의 **연결**을 누릅니다. 변경할 설정과 파일 위치를 확인한 뒤 **연결하기**를 누릅니다. 이 실습에서는 도구 노출 방식을 기본값으로 둡니다.

에이전트의 사용자 설정에 `mcp-panel` 항목 하나가 추가됩니다. 기존 프로필이 있으면 그대로 사용하고, 없으면 빈 프로필을 만듭니다. 에이전트에 직접 등록한 서버는 유지됩니다. T3, Paseo, Orca 같은 호스트의 MCP 주입 기능으로 같은 서버를 중복 등록하지 마세요.

## Time 서버로 서울 시각 조회하기

실습에는 [uv](https://github.com/astral-sh/uv)와 [Time MCP 서버](https://github.com/modelcontextprotocol/servers/tree/main/src/time)를 사용합니다. PowerShell에서 `uvx --version`이 실행되는지 확인하세요. 패널이나 에이전트를 열어 둔 상태에서 uv를 설치했다면 새 PATH가 적용되도록 두 앱을 다시 시작합니다. 첫 실행 시 패키지를 내려받습니다.

1. **서버 추가 → 명령 · URL 직접 입력**에서 사용할 에이전트를 지정하고 연결 방식에서 **로컬 실행 (STDIO)** 항목을 선택합니다.
2. 아래 값을 입력하고 **저장**을 누릅니다. `time`이 이미 등록되어 있다면 다른 이름을 사용합니다.

   | 입력란 | 값 |
   | --- | --- |
   | 이름 | `time` |
   | 실행 명령 | `uvx` |
   | 실행 인수 | `["mcp-server-time"]` |

3. 목록에서 `time`을 선택하고 에이전트 카드의 **관리 → 연결 및 갱신**을 누릅니다. 저장된 도구 목록에 `get_current_time`이 있는지 확인합니다.
4. 에이전트에서 MCP를 다시 연결하거나 새 세션을 시작합니다. 이제 패널을 닫아도 됩니다.

> time 서버로 지금 서울이 몇 시인지 알려줘.

조회 시각은 실행할 때마다 달라집니다. 도구 호출에서 시간대가 `Asia/Seoul`인지 확인합니다. 기본 설정에서 Codex와 Antigravity는 `time__get_current_time`을 검색합니다. Claude Code와 Pi는 `call_tool`에 서버 이름 `time`과 도구 이름 `get_current_time`을 전달합니다.

## 다른 에이전트에 배정하거나 실습 서버 제거하기

다른 에이전트를 연결한 뒤 `time` 행에서 **에이전트 배정 변경**을 누릅니다. 기존 에이전트는 선택한 상태로 두고 새 에이전트를 추가합니다. 복사할 설정을 확인하고 저장한 뒤 새 에이전트의 도구 목록을 갱신합니다. 해당 에이전트에서 MCP를 다시 연결하고 같은 질문을 해 보세요. 권한과 도구 목록은 프로필별로 관리됩니다.

실습을 마치면 각 에이전트에서 **편집 → 프로필에서 삭제**를 선택합니다. 등록을 유지하고 잠시 사용을 중단하려면 **끄기**를 선택합니다.

[에이전트별 설정 비교](usage.ko.md) · [다른 클라이언트와 연결 방식](configuration.ko.md) · [실습이 안 될 때](troubleshooting.ko.md)
