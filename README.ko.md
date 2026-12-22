[English](README.md) | **한국어**

# MCP Panel

**Claude Code, Codex, Pi, Antigravity의 MCP 서버를 한 화면에서 관리하는 Windows 앱입니다.**

서버를 한 번 등록하고 사용할 에이전트를 선택합니다. 문서 검색 계정은 네 에이전트가 공유하고, 파일 수정 도구는 한 에이전트에만 허용할 수 있습니다. 에이전트별 설정은 한 화면에서 비교하고 필요한 항목만 변경합니다.

**[Windows x64 다운로드 · v0.0.6](https://github.com/eerraa/mcp-panel/releases/download/v0.0.6/mcp-panel-0.0.6-windows-x64.zip)** · [시작하기](docs/start.ko.md) · [사용법](docs/usage.ko.md) · [릴리스 노트와 SHA-256](https://github.com/eerraa/mcp-panel/releases/tag/v0.0.6)

**기존 Python ZIP을 사용 중이라면** 에이전트를 연결하기 전에 [프로필과 로그인 자료를 이전](docs/configuration.ko.md#windows-배포본-업데이트)하세요. 새 Rust 실행 파일은 설치 폴더에서 직접 실행하므로 게이트웨이를 강제 종료해도 `_MEI` 폴더가 남지 않습니다. 개인 자료가 담긴 `data/` 폴더는 공유하지 마세요.

## 같은 파일 작업인데 왜 에이전트마다 결과가 다를까요?

Claude Code에서는 끝까지 실행되는 작업이 Codex에서는 1분 만에 시간 초과로 중단됩니다. 이럴 때 **설정 차이**에서 `filesystem` 행을 선택하면 두 에이전트의 설정을 비교할 수 있습니다.

![filesystem 서버의 호출 제한 시간 비교. Claude Code와 Pi는 120초, Codex와 Antigravity는 60초입니다.](panel-example.ko.png)

위 예시에서 Claude Code와 Pi는 **구성 A**(120초), Codex와 Antigravity는 **구성 B**(60초)를 사용합니다.

**공통 설정 편집**에서 Codex와 Antigravity를 선택하고 [호출 제한 시간만 변경](docs/usage.ko.md#설정-차이)합니다. 각 에이전트의 실행 명령과 환경 변수, 권한은 그대로 유지됩니다.

## 에이전트마다 게이트웨이 하나로 연결합니다

각 에이전트가 전용 프로필로 `mcp-panel` 게이트웨이를 실행하므로 관리 창은 닫아도 됩니다. 게이트웨이는 시작할 때 저장된 도구 목록을 읽고 필요한 서버에만 연결합니다. 문서를 검색하는 동안에는 CAD 앱을 켜 둘 필요가 없습니다.

- **[로그인 공유](docs/configuration.ko.md#공유-oauth)** — OAuth 계정을 함께 사용할 에이전트를 선택하고 브라우저에서 한 번 승인합니다.
- **[포트가 바뀌는 앱에 다시 연결하기](docs/configuration.ko.md#로컬-json-연결)** — 앱이 생성하는 JSON 파일에서 현재 포트나 URL을 읽습니다. 토큰이 바뀌어도 같은 파일에서 새 값을 읽을 수 있습니다.
- **[쓰기 작업 승인](docs/configuration.ko.md#권한과-승인)** — 읽기는 허용하고 파일을 수정할 때만 확인을 요청합니다. 거절하면 해당 도구 호출은 전송되지 않습니다.
- **[도구 설명에 쓰는 토큰 관리](docs/tokens.ko.md)** — 기본적으로 Codex와 Antigravity는 개별 도구를 검색합니다. Claude Code와 Pi는 검색·상세 조회·호출을 맡는 공통 도구 세 개로 시작합니다.
- **[사용 통계](docs/usage.ko.md#사용-통계)** — 에이전트와 서버별로 오류와 응답 시간을 확인합니다. 공통 도구 모드에서는 자주 쓰는 읽기 도구를 바로 노출하도록 추천합니다.

## 연결 전 확인 사항

ZIP 전체를 계속 사용할 폴더에 풉니다. 게이트웨이와 공유 OAuth 실행 환경은 ZIP에 포함되어 있습니다. Windows 실행 파일에는 코드 서명이 없습니다. 서버에 따라 `uvx`, `npx`, Docker 등이 필요합니다. 등록한 명령은 현재 Windows 계정의 권한으로 실행되므로 내용을 먼저 확인하세요.

에이전트의 기존 MCP 등록은 유지됩니다. 같은 서버를 패널과 호스트에 중복 등록하지 마세요. 다른 stdio 클라이언트에는 [게이트웨이 프로필을 직접 등록](docs/configuration.ko.md#다른-클라이언트)할 수 있습니다.

처음 사용하는 경우 [Time 서버를 연결](docs/start.ko.md#time-서버로-서울-시각-조회하기)하고 에이전트에 현재 서울 시각을 물어보세요.

## 문서

[서버 설정](docs/configuration.ko.md) · [문제 해결](docs/troubleshooting.ko.md) · [에이전트용 안내](docs/agents.ko.md) · [빌드와 검증](docs/development.ko.md)

## 라이선스

MCP Panel은 [Apache License 2.0](LICENSE)에 따라 배포됩니다. Node.js와 `mcp-remote` 등 외부 구성 요소에는 각 프로젝트의 라이선스가 적용됩니다. 자세한 내용은 [NOTICE](NOTICE)를 참고하세요.
