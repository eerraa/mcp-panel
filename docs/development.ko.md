[English](development.md) | **한국어**

[MCP Panel](../README.ko.md) · [시작하기](start.ko.md) · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 소스 설치와 빌드 검증

소스 설치, 코드 수정과 배포 검증을 위한 안내입니다. Windows ZIP을 사용하는 경우 [시작하기](start.ko.md)를 참고하세요.

## 준비

Windows x64에서 안정 버전 Rust(MSVC 도구 체인, Rust 1.91 이상), Visual Studio C++ 빌드 도구, Windows SDK, Python 3.11 이상, Node.js와 npm을 준비합니다. `rustup component add rustfmt clippy`로 검사 도구를 추가하세요. 모든 명령은 저장소 루트에서 PowerShell로 실행합니다. 첫 빌드에서 잠금 파일에 고정된 의존성을 내려받습니다.

두 Windows 실행 파일은 Rust로 빌드합니다. Python은 패키징, 비교 검사와 선택적인 토큰 측정에 사용합니다. Rust ZIP에는 OAuth 어댑터가 포함되며 TLS, 승인 창, 트레이는 Windows 기능을 이용합니다. Python 복구용 빌드에는 Tk와 uv도 필요합니다.

## 소스 설치와 업데이트

이 절은 이전 Python 구현에 해당합니다. 설치 없이 실행하려면 `python -I -B panel.pyw`를 사용하세요. Python 3.11 이상과 Tk가 필요합니다. 소스 설치에서 OAuth를 쓰려면 Node.js와 npm도 필요합니다. 저장소 루트에서 실행합니다.

~~~powershell
python -I -B install.py          # 설치 또는 업데이트
python -I -B install.py --check  # 설치 파일 해시 비교
~~~

새 설치와 업데이트는 같은 방식으로 처리합니다. 설치 관리자는 `~\.agents\bin\mcp-panel`의 실행 코드와 문서를 교체하고 사용자 프로필은 유지합니다. 설치 파일을 직접 수정했다면 충돌 검사 결과를 먼저 확인하세요. npm 설치를 건너뛰고 기존 모듈을 유지하려면 `--offline`을 사용합니다.

명령줄에서 연결 상태를 확인하거나 노출 방식을 바꿀 수 있습니다. `--client`를 생략하면 `optimize`와 `common`은 연결된 Codex와 Antigravity에 적용됩니다. `--dry-run`은 저장하지 않고 예상 변경 수만 보여 줍니다.

~~~powershell
$panel = Join-Path $HOME '.agents\bin\mcp-panel'
python -I -B "$panel\manage.py" check
python -I -B "$panel\manage.py" optimize --client codex --dry-run
python -I -B "$panel\manage.py" common --client antigravity --dry-run
~~~

[소스 설치판 연결 해제와 제거](configuration.ko.md#연결-해제와-제거)를 참고하세요.

## 빌드와 테스트

~~~powershell
npm ci --prefix oauth --ignore-scripts --no-audit --no-fund
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
.\build.ps1
$env:MCP_PANEL_TEST_BUNDLE = (Resolve-Path '.\dist\rust').Path
python -I -B tests/check_native.py
python -I -B tests/check_portable.py
python -B -m unittest discover -s tests -v
python -I -B panel.pyw --self-test
~~~

- **Rust 워크스페이스** — `native/core`는 설정, 도구 목록 저장, 통계와 검색을 담당합니다. `native/gateway`는 stdio, HTTP, 취소, 요청 순서와 결과 페이지를 관리합니다. `native/panel`은 `web/`의 파일을 내장하고 로컬 API, Windows UI, 등록과 이전을 처리합니다. 디버그 버전은 `cargo build --workspace --locked`로 만든 뒤 `MCP_PANEL_TEST_BUNDLE` 환경 변수를 지정하지 않고 검사합니다.
- **Windows 배포본** — `build.ps1`이 `Cargo.lock`에 맞춰 릴리스 버전을 빌드하고 버전 리소스, 원본 파일명, 패널의 `--self-test`와 게이트웨이의 `--help`를 검사합니다. ZIP 루트의 파일명은 `MCP Panel.exe`와 `mcp-panel-gateway.exe`입니다. C 런타임은 정적 링크하므로 별도 재배포 패키지가 필요 없습니다. 게이트웨이는 로컬 승인이 필요할 때만 패널을 호출합니다.
- **무결성과 개인 자료** — `package_windows.py`는 명시한 파일만 수집합니다. 빈 폴더에서 설치 스크립트를 끈 `npm ci`를 실행하고 Node.js 24.18.0과 라이선스를 검증합니다. ZIP 경로, 이름 중복, CRC와 파일별 SHA-256을 확인한 뒤 `dist/rust/`에 압축을 푼 앱과 ZIP, 체크섬을 만듭니다. Cargo 의존성 고지는 `RUST-LICENSES.txt`에 포함됩니다. 실사용 폴더를 직접 압축하지 마세요. 배포본은 `data/`, 프로필, 인증 자료와 캐시를 제외합니다.
- **검사** — `check_native.py`는 별도 사용자 홈, 가짜 서버와 격리된 Windows 데스크톱으로 등록, 이전 복구, WebUI API, 승인 거부, 취소와 프로세스 트리 종료를 확인합니다. `check_portable.py`는 한글과 공백이 있는 경로에 ZIP을 풀고 PATH에는 Windows 시스템 도구만 남깁니다. 표준 입력 종료 3회와 `TerminateProcess` 강제 종료 3회 동안 별도 TEMP에 디렉터리가 잠깐이라도 생성되면 실패합니다. 실제 계정 없이 로컬 모의 발급자로 OAuth 공유, 만료와 재승인을 확인합니다. ZIP 옆에 해당 `.sha256` 파일을 유지하세요.

게이트웨이의 종료 처리를 수정할 때는 `check_native.py NativeRuntime`으로 프로필 변경과 종료가 겹치는 경우를 검사합니다. 비활성화된 서버의 EOF, 삭제한 HTTP 세션의 종료 요청, 늦게 도착한 응답의 이력 분리, 강제 종료 후 자손 프로세스의 생존 여부를 확인합니다.

### Python 복구용 빌드

~~~powershell
.\build.ps1 -Runtime Onedir
python -I -B tests/check_portable.py .\dist\mcp-panel-0.0.6-onedir-windows-x64.zip
~~~

PyInstaller 6.22.3과 `mcp-panel.spec`의 단일 `COLLECT`로 `build/portable/`에 onedir 번들을 만듭니다. 루트의 두 EXE가 `_internal/`에 있는 Python, 웹 화면과 승인 팝업용 Tcl/Tk를 공유합니다. 이 복구용 앱과 ZIP은 `dist/`에 생성됩니다. 두 버전 모두 `%TEMP%\_MEI*`에 압축을 풀지 않습니다. Python 버전은 기존 사용자 홈의 데이터를 읽으므로 EXE 교체 전에 [기존 등록을 복원](configuration.ko.md#windows-배포본-업데이트)해야 합니다.

문서를 추가하거나 이름을 변경할 때는 두 언어판과 `release_files.py`를 함께 수정하고 `python -B -m unittest discover -s tests -p test_docs.py`를 실행합니다. 소스 설치와 ZIP은 같은 파일 목록을 사용합니다. 두 경로 모두 깨끗한 작업 폴더에서 검증합니다.

## 선택 검사

Microsoft Edge가 설치된 환경에서 브라우저 창을 띄우지 않고 내장 UI를 검사합니다. 격리된 설치본에서 미리보기 응답 순서, 편집 충돌, 활성 상태와 승인 표시를 확인합니다. Chrome을 사용하려면 환경 변수 `MCP_PANEL_BROWSER`를 `chrome`으로 지정하세요.

~~~powershell
uv run --no-project --with playwright python -B tests/check_webui.py
~~~

~~~powershell
uv run --no-project --with psutil python -B tests/soak.py --gateway .\dist\rust\mcp-panel-gateway.exe --interrupt-startup 30 --seconds 120
~~~

첫 자식 프로세스가 시작되는 순간 게이트웨이를 강제 종료하는 시험을 30회 반복합니다. 이어서 모의 서버 여덟 개에 2분 동안 동시 요청을 보내고 일부 연결을 의도적으로 끊습니다. 요청 수, 예상한 실패, 남은 자식 프로세스와 메모리 사용량을 확인합니다.

수동 시험은 별도의 Windows 사용자 계정이나 임시 환경에서 진행하세요.

1. 빈 프로필에 서버를 추가하고, 꺼진 서버가 있어도 게이트웨이가 시작되는지 확인합니다.
2. 서버를 실행하고 도구 목록을 갱신한 뒤 읽기 작업 한 건을 실행합니다.
3. 같은 이름의 서버를 두 프로필에 배정하고 한쪽의 제한 시간만 바꿔 **설정 차이**에 표시되는지 확인합니다.
4. 연결을 해제한 뒤 다른 설정과 사용자 프로필이 유지되는지 확인합니다.

## 토큰 측정

[도구 노출과 토큰](tokens.ko.md#내-프로필-측정)을 참고하세요.
