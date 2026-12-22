[English](start.md) | **한국어**

[MCP Panel](../README.ko.md) · **시작하기** · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 첫 MCP 서버 연결하기

에이전트 하나에 Time 서버를 연결해 서울 시각을 조회합니다. 다른 에이전트에서도 같은 서버를 쓰려면 마지막 단계에서 사용 대상을 추가합니다.

## Windows에 설치하기

[Windows x64용 v0.0.6 ZIP](https://github.com/eerraa/mcp-panel/releases/download/v0.0.6/mcp-panel-0.0.6-windows-x64.zip)과 [해당 SHA-256 파일](https://github.com/eerraa/mcp-panel/releases/download/v0.0.6/mcp-panel-0.0.6-windows-x64.zip.sha256)을 같은 폴더에 내려받습니다.

1. Windows 실행 파일에는 코드 서명이 없습니다. 새 ZIP과 그에 딸린 `.sha256` 파일이 있는 폴더에서 PowerShell을 열고 다음 명령을 실행합니다. 결과의 해시가 해당 파일의 첫 번째 값과 다르면 설치를 중단하세요.

   ~~~powershell
   Get-FileHash .\mcp-panel-0.0.6-windows-x64.zip -Algorithm SHA256
   ~~~

2. 본인 계정이 관리하며 쓰기 가능한 고정 폴더에 ZIP 전체를 풀고 **MCP Panel.exe**, **mcp-panel-gateway.exe**, **oauth/**를 함께 둡니다. 기존 설치본이 있으면 에이전트 연결 전에 [이전·업데이트 절차](configuration.ko.md#windows-배포본-업데이트)를 따릅니다. 기존 `data/`는 그대로 유지하세요.
3. **MCP Panel.exe**를 실행하면 브라우저에 로컬 페이지가 열립니다. 기본 주소는 `http://127.0.0.1:22234/`입니다. 사이드바에서 언어를 바꿀 수 있습니다. **패널 종료**를 눌러 로컬 앱을 꺼도 에이전트는 별도로 게이트웨이를 실행할 수 있습니다.

네이티브 버전은 패널에 웹 화면이 내장되어 있으며 Python, Tk, 시스템 Node.js 설치가 필요 없습니다. `-Runtime Onedir`로 빌드한 Python 복구용 버전에서는 공유 런타임인 `_internal/`도 함께 두세요. 두 버전 모두 시작할 때 `%TEMP%\_MEI*`에 압축을 풀지 않습니다.

네이티브 앱은 실행 파일 옆 **data/**에 프로필, 로그인 자료, 캐시, 사용 통계와 설정을 저장합니다. 이 폴더는 개인용으로 백업하고 공유하지 마세요. 에이전트별 설정 파일은 각 프로그램의 기존 위치에 남습니다. Windows, 브라우저, 외부 MCP 서버는 파일을 각자 관리합니다. 서버를 연결하기 전에 현재 Windows 계정의 권한으로 실행할 명령과 인수를 확인하세요.

## 에이전트 연결하기

**에이전트**에서 Claude Code, Codex, Pi 또는 Antigravity 옆의 **연결…**을 누릅니다. 바뀔 내용과 파일 경로를 확인한 뒤 **연결**을 누르세요. 실습에서는 기본 도구 노출 방식을 유지합니다.

에이전트의 사용자 설정에 `mcp-panel` 항목 하나가 추가됩니다. 기존 프로필이 있으면 그대로 사용하고, 없으면 빈 프로필을 만듭니다. 에이전트에 직접 등록한 서버는 유지됩니다. T3, Paseo, Orca 같은 호스트의 MCP 주입 기능으로 같은 서버를 중복 등록하지 마세요.

## Time 서버로 서울 시각 조회하기

실습에는 [uv](https://github.com/astral-sh/uv)와 [Time MCP 서버](https://github.com/modelcontextprotocol/servers/tree/main/src/time)를 사용합니다. PowerShell에서 `uvx --version`이 실행되는지 확인하세요. 패널이나 에이전트를 열어 둔 상태에서 uv를 설치했다면 새 PATH가 적용되도록 두 앱을 다시 시작합니다. 첫 실행 시 패키지를 내려받습니다.

1. **서버**에서 **서버 추가 → 로컬 실행 (STDIO)**을 선택하고 연결한 에이전트를 지정합니다.
2. 아래 값을 입력하고 **저장만 하기**를 누릅니다. `time`이 이미 등록되어 있다면 다른 이름을 사용합니다.

   | 입력란 | 값 |
   | --- | --- |
   | 이름 | `time` |
   | 실행 명령 | `uvx` |
   | 실행 인수 | 한 줄에 `mcp-server-time`을 입력하거나 **JSON 배열로 편집**에서 `["mcp-server-time"]`을 입력합니다. |

3. 목록에서 `time`을 선택하고 **전체 도구 갱신**을 누릅니다. 저장된 도구 목록에 `get_current_time`이 있는지 확인합니다.
4. 에이전트에서 MCP를 다시 연결하거나 새 세션을 시작합니다. 이제 패널을 닫아도 됩니다.

> time 서버로 지금 서울이 몇 시인지 알려줘.

조회 시각은 실행할 때마다 달라집니다. 도구 호출에서 시간대가 `Asia/Seoul`인지 확인합니다. 기본 설정에서 Codex와 Antigravity는 `time__get_current_time`을 검색합니다. Claude Code와 Pi는 `call_tool`에 서버 이름 `time`과 도구 이름 `get_current_time`을 전달합니다.

## 다른 에이전트에 배정하거나 실습 서버 제거하기

다른 에이전트를 연결한 뒤 `time` 행을 선택합니다. **적용 에이전트**에서 기존 에이전트는 선택한 상태로 두고 새 에이전트를 추가합니다. **배정 적용** 후 **전체 도구 갱신**을 누릅니다. 새 에이전트에서 MCP를 다시 연결하고 같은 질문을 해 보세요. 권한과 도구 목록은 프로필별로 관리됩니다.

실습을 마치면 **… → 서버 삭제…**에서 제거할 프로필을 선택합니다. 잠시 사용을 중단하려면 **전체 도구 갱신** 옆의 스위치를 끕니다.

[에이전트별 설정 비교](usage.ko.md) · [다른 클라이언트와 연결 방식](configuration.ko.md) · [실습이 안 될 때](troubleshooting.ko.md)
