[English](development.md) | **한국어**

[MCP Panel](../README.ko.md) · [시작하기](start.ko.md) · [사용법](usage.ko.md) · [설정](configuration.ko.md) · [문제 해결](troubleshooting.ko.md)

# 소스 설치와 빌드 검증

소스 설치, 코드 수정과 배포 검증을 위한 안내입니다. Windows ZIP을 사용하는 경우 [시작하기](start.ko.md)를 참고하세요.

## 준비

ZIP을 빌드하려면 Windows x64, Python 3.11 이상과 Tk, uv, Node.js, npm이 필요합니다. 빌드에는 PyInstaller 6.22.3을 사용하며 패키지와 Node.js를 내려받기 위해 인터넷 연결이 필요합니다. 모든 명령은 저장소 루트에서 PowerShell로 실행합니다.

설치 없이 소스에서 앱을 실행하려면 `python -I -B panel.pyw`를 사용합니다.

## 소스 설치와 업데이트

Python 3.11 이상과 Tk가 필요합니다. 소스 설치에서 OAuth를 쓰려면 Node.js와 npm도 필요합니다. 저장소 루트에서 실행합니다.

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
.\build.ps1
python -B -m unittest discover -s tests -v
python -I -B panel.pyw --self-test
python -I -B tests/check_portable.py
~~~

- `build.ps1`은 서명되지 않은 PyInstaller 실행 파일과 공유 OAuth 실행 환경을 만들고, 두 실행 파일을 확인한 뒤 `dist`에 ZIP과 `.sha256` 파일을 만듭니다. Node.js 24.18.0과 라이선스는 고정 SHA-256으로 검증합니다. `npm ci`는 잠금 파일에 지정된 런타임 의존성만 설치하며 설치 스크립트를 실행하지 않습니다. 사용자 프로필과 로그인 자료는 포함하지 않습니다.
- **단위·통합 테스트**는 임시 설정으로 클라이언트 연결과 해제, 설정 가져오기, 에이전트별 배정과 선택 적용, 노출 방식, 승인, 검색, 캐시, 취소와 오류 처리를 확인합니다. 런타임을 먼저 빌드해야 번들 SSE 테스트도 실행됩니다.
- `check_portable.py`는 체크섬과 파일 목록을 확인하고, 한글과 공백이 있는 임시 폴더에 ZIP을 풀고, 시스템 Node.js를 `PATH`에서 제외한 채 임시 사용자 홈에서 GUI 자체 검사와 게이트웨이 동작을 확인합니다. `.sha256` 파일을 ZIP과 같은 폴더에 두세요.
- **OAuth 테스트**는 로컬 모의 서버로 네 프로필 간 공유, 만료 후 갱신, 재승인을 검사합니다. 실제 계정은 쓰지 않습니다. 제공자별 브라우저 승인, 사전 등록, 계정 정책은 각 서비스에서 따로 확인해야 합니다.

문서를 추가하거나 이름을 변경할 때는 두 언어판과 `release_files.py`를 함께 수정하고 `python -B -m unittest discover -s tests -p test_docs.py`를 실행합니다. 소스 설치와 ZIP은 같은 파일 목록을 사용합니다. 두 경로 모두 깨끗한 작업 폴더에서 검증합니다.

## 선택 검사

~~~powershell
uv run --no-project --with psutil python -B tests/soak.py --seconds 60
~~~

모의 서버 여덟 개로 동시 요청과 의도적인 통신 중단을 처리합니다. 요청 수, 예상한 실패, 남은 자식 프로세스와 메모리 사용량을 확인합니다.

수동 시험은 별도의 Windows 사용자 계정이나 임시 환경에서 진행하세요.

1. 빈 프로필에 서버를 추가하고, 꺼진 서버가 있어도 게이트웨이가 시작되는지 확인합니다.
2. 서버를 실행하고 도구 목록을 갱신한 뒤 읽기 작업 한 건을 실행합니다.
3. 같은 이름의 서버를 두 프로필에 배정하고 한쪽의 제한 시간만 바꿔 **설정 차이**에 표시되는지 확인합니다.
4. 연결을 해제한 뒤 다른 설정과 사용자 프로필이 유지되는지 확인합니다.

## 토큰 측정

[도구 노출과 토큰](tokens.ko.md#내-프로필-측정)을 참고하세요.
