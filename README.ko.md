# agent-usage

[English](README.md)

AI 코딩 에이전트(Codex, Claude, Antigravity)의 사용량을 바탕화면에 띄워 두는 리눅스·macOS 위젯. 각 에이전트의 로컬 로그인 정보를 직접 읽으며 프록시가 필요 없다.

![agent-usage](docs/banner.jpg)

## 기능

### 캐릭터

- [Clawd on Desk](https://github.com/rullerzhou-afk/clawd-on-desk) 테마 zip, Codex Pet zip 가져오기. 설정의 *zip 가져오기* 버튼 또는 끌어 놓기.
- 사용량에 따른 모습 변화: 평상시, 새로고침 중, 한도 임박, 한도 소진, 로그인 필요, 오류. 여러 계정 중 가장 나쁜 상태 기준.
- 크기 48–200pt, 투명도 30–100%, 항상 위 표시 설정.
- 기본값은 오브. 팩 형식은 [docs/characters.md](docs/characters.md).

![바탕화면의 캐릭터와 펼친 부채꼴](docs/screenshots/ko/hero.png)

<sub>그림의 캐릭터는 Clawd Alive 테마(Allan Oliveira Miraballes, CC BY-NC-SA 4.0). Clawd 캐릭터의 권리는 Anthropic에 있다.</sub>

### 부채꼴과 사용량 패널

- 캐릭터 클릭 시 에이전트 아이콘이 부채꼴로 펼쳐지고, 각 아이콘 위에 사용률과 초기화까지 남은 시간 표시.
- 가장 짧은 한도(보통 5시간) 우선 표시. 그 한도나 주간 한도가 소진되면 주간 한도로 전환.
- 아이콘 클릭 시 상세 패널: 모든 한도와 요금제.

| 에이전트 | 표시 항목 |
|---|---|
| Codex | 5시간·주간 한도, 모델별 추가 한도, 이미지 생성 24시간 한도, 리셋권(남은 장수·만료일·사용) |
| Claude | 5시간·주간 한도, 모델별 주간 한도 |
| Antigravity | 모델 그룹별 5시간·주간 한도 |

리셋권 *사용*은 실제로 리셋권을 소모한다. 확인 창의 기본 선택은 취소.

![Codex를 펼친 사용량 패널](docs/screenshots/ko/panel.png)

### 설정 창

캐릭터 오른쪽 클릭 → *설정*, 또는 패널의 톱니바퀴.

| 탭 | 항목 |
|---|---|
| 일반 | 언어, 로그인 시 자동 실행, 상단바 아이콘, 갱신 주기 |
| 캐릭터 | 상태별 미리보기, 캐릭터 카드(선택·삭제), zip 가져오기·끌어 놓기, 폴더 열기, 크기, 투명도, 항상 위 |
| 사용량·알림 | 사용한 양/남은 양 표시, 모든 계정 표시, 알림, 기준선(한도 임박 기준 겸용) |
| 에이전트와 계정 | 에이전트 켜기·끄기, 계정 추가·다시 로그인·삭제, 이름 변경(Linux) |

계정 추가는 인증이 끝나야 저장됩니다. macOS에서는 예전에 남은 미인증 항목도 설정에서 다시 인증하거나 삭제할 수 있습니다. 이 항목은 등록 계정 수와 부채꼴에서 제외됩니다. 시스템 계정을 삭제해도 터미널의 CLI 로그인은 유지됩니다.

![설정 창의 캐릭터 탭](docs/screenshots/ko/settings-character.png)

| 일반 | 사용량·알림 | 에이전트와 계정 |
|---|---|---|
| ![일반 탭](docs/screenshots/ko/settings-general.png) | ![사용량·알림 탭](docs/screenshots/ko/settings-usage.png) | ![에이전트와 계정 탭](docs/screenshots/ko/settings-agents.png) |

### 그 밖

- 에이전트마다 여러 계정 등록. *모든 계정 표시*를 켜면 계정마다 아이콘 하나.
- 기본 5분 주기 갱신. 마지막 값을 저장해 재실행 직후에도 표시. 사용량 API가 429를 돌려주면 5분에서 30분까지 대기.
- 데스크톱 알림(기본 꺼짐): 기준선 초과, 한도 소진, 한도 초기화. 같은 알림은 초기화 전까지 한 번.
- 상단바 사용률 표시(리눅스).

## 설치

### 리눅스

Ubuntu 24.04 GNOME X11에서 확인.

```bash
curl -fsSL https://raw.githubusercontent.com/Changroro/agent-usage/main/install.sh | bash
```

필요한 시스템 패키지 설치(sudo 비밀번호 요청 가능), `~/.local/share/agent-usage`에 설치, `agent-usage` 명령과 앱 메뉴 항목 생성. 같은 명령으로 업데이트, `bash -s -- --uninstall`로 삭제.

사용할 에이전트에 각 CLI로 로그인(`codex login`, `claude`, `agy`)한 뒤 `agent-usage` 실행. 계속 켜 두려면 설정의 *로그인 시 자동 실행*.

### macOS

Apple Silicon, macOS 14 이상(macOS 27에서 확인). 화면은 Swift 앱, 사용량 조회는 리눅스와 같은 Python 코어를 [uv](https://docs.astral.sh/uv/)로 실행.

1. `brew install uv`
2. [최신 릴리스](https://github.com/Changroro/agent-usage/releases/latest)의 `agent-usage-macos-arm64.zip`을 풀어 `Agent Usage.app`을 응용 프로그램 폴더로 이동.
3. 공증되지 않은 앱이라 첫 실행이 차단됨. *시스템 설정 → 개인정보 보호 및 보안 → 그래도 열기*, 또는 `xattr -dr com.apple.quarantine "/Applications/Agent Usage.app"` 후 실행.
4. 사용할 에이전트에 로그인(`codex login`, Claude Code, `agy`). Claude 자격 증명은 키체인 항목 `Claude Code-credentials`를 먼저 읽고, 없을 때만 `~/.claude/.credentials.json`을 읽음.

소스 빌드에는 Xcode(또는 Command Line Tools)와 uv가 필요하다.

```bash
macos/build.sh                       # macos/build/Agent Usage.app 생성(ad-hoc 서명)
open "macos/build/Agent Usage.app"   # --args --open: 부채꼴과 패널을 연 채로 시작
```

macOS에서 지원하지 않는 기능:

- 데스크톱 알림
- 상단바 아이콘
- 오른쪽 클릭 메뉴의 *전체 보기*
- Antigravity 계정 추가(맥 키체인을 계정별로 분리할 수 없음)
- `claude` CLI가 없을 때의 Claude 계정 추가·다시 로그인

## 사용법

| 조작 | 결과 |
|---|---|
| 캐릭터 클릭 | 부채꼴 펼침·접기 |
| 캐릭터 끌기 | 위치 이동. 부채꼴과 열린 패널이 함께 이동하고 위치 저장 |
| 에이전트 아이콘 클릭 | 해당 에이전트 상세 패널 |
| 캐릭터 오른쪽 클릭 | 전체 보기, 설정, 새로고침, 종료 |

`agent-usage --open`으로 실행하면 패널을 연 채로 시작한다. 언어는 시스템 언어를 따르며 `AGENT_USAGE_LANGUAGE=ko` 또는 `en`으로 지정할 수 있다.

## 데이터 출처

| 에이전트 | 계정 | 사용량 |
|---|---|---|
| Codex | `~/.codex`, 위젯에서 추가한 계정(`CODEX_HOME`) | `wham/usage`, 리셋권 API, 이미지 한도 헤더 |
| Claude | `~/.claude`(macOS는 키체인), 위젯에서 추가한 계정(`CLAUDE_CONFIG_DIR`) | `api/oauth/usage` |
| Antigravity | 시스템 키링 계정, 위젯에서 추가한 계정(별도 `HOME`, 파일 토큰 저장) | `agy -p /usage` |

- 토큰은 각 에이전트의 공식 API로만 전송. 토큰 갱신은 각 CLI가 담당.
- 계정, 설정, 캐릭터는 `~/.config/agent-usage/`에 저장.
- 이미지 한도는 빈 프롬프트 이미지 요청의 거절 응답 헤더로 확인. 서버가 거절하므로 이미지는 생성되지 않음.

## 개발

```bash
python3 -m unittest discover -s tests
for l in ko en; do AGENT_USAGE_LANGUAGE=$l ./scripts/screenshots.py; done   # README 스크린샷을 예시 데이터로 다시 생성
```

## 라이선스

MIT
