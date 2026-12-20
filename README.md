# 한국 증시 주도 테마 일일 리포트

평일 10시 / 13시 / 16시(KST)에 GitHub Actions가 자동 실행되어
주도 테마, 상승률 상위 종목, 증시 뉴스를 `docs/index.html`로 만들고 커밋합니다.

## 설정 (5분)
1. GitHub에서 **public** 저장소 생성 (예: `kr-market-daily`)
2. 이 폴더의 파일 전체를 올리기 (`.github/workflows/update.yml` 포함)
3. 저장소 **Settings → Pages → Deploy from a branch → main / docs** 선택
4. **Actions 탭 → update-market-report → Run workflow** 로 첫 실행
5. 접속: `https://<아이디>.github.io/<저장소>/`

## 받아보는 방법
- 웹: 위 Pages 주소 (항상 최신본), `archive/`에 시간대별 보관
- 로컬: `git pull` 하면 최신 HTML 수신
- 알림: 저장소 Watch → Custom → Actions 실패 알림 켜기

## 참고
- 휴장일(공휴일)에는 데이터가 비어 있거나 직전 장 데이터가 나올 수 있습니다.
- 네이버 금융 HTML 구조가 바뀌면 해당 섹션이 비어 보입니다. `generate.py`의 파서를 수정하세요.
- private 저장소는 Pages가 유료 플랜에서만 가능합니다.
