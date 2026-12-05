#!/usr/bin/env bash
# 시연 당일 콜드 스타트·재계산 방지: 최소 인스턴스를 1로 올리고, 세 사람 계획을 캐시에 미리 넣는다.
#   - 인스턴스 1개로 고정(최대 1): 캐시가 인스턴스 메모리라 여러 개면 서로 공유하지 못한다
#   - 캐시 시간 12시간(PLAN_CACHE_SECONDS): 세 사람 기본 계획은 평소에도 12시간 고정이지만
#     (PERSONA_PLAN_CACHE_SECONDS), 목표를 바꿔 본 계획·직접 입력도 시연 중에 만료되지 않게 늘린다
#   - 데워 두기는 캐시에 들어갈 때까지(source=cache) 사람마다 최대 3번 다시 시도한다.
#     Gemini 문장이 늦어 템플릿으로 대체된 결과는 캐시하지 않기 때문
#   시연 중에 배포하면 새 리비전이라 캐시가 비니, 배포 뒤에는 up 을 다시 실행한다.
#   bash infra/demo-day.sh up      # 시연 시작 전 (최소 1, 바로 데워 둠)
#   bash infra/demo-day.sh down    # 시연 끝나고 (최소 0, 비용 0)
#   bash infra/demo-day.sh status
# 최소 인스턴스 1은 요청이 없어도 인스턴스 1개 비용이 계속 든다. 끝나면 꼭 down.
# Cloud Build 배포(gcloud run deploy)는 이 설정을 이어받으므로, 시연 중에 배포해도 1이 유지된다.
# 시연 중에는 데이터 정기 갱신(infra/refresh-job-setup.sh)도 멈춘다: 데이터가 바뀌면 시연용
# 스냅샷·화면 설명과 어긋날 수 있다. down 이 다시 켠다.
set -euo pipefail

PROJECT=iceu-546
REGION=asia-northeast3
SERVICE=don-oreum
URL=https://don-oreum-1027844336031.asia-northeast3.run.app

REFRESH_SCHEDULES=(don-oreum-refresh-policies don-oreum-refresh-savings)

refresh_schedules() { # pause | resume (정기 갱신을 아직 만들지 않았으면 건너뜀)
  for name in "${REFRESH_SCHEDULES[@]}"; do
    if gcloud scheduler jobs describe "$name" --project="$PROJECT" --location="$REGION" >/dev/null 2>&1; then
      gcloud scheduler jobs "$1" "$name" --project="$PROJECT" --location="$REGION" --quiet >/dev/null
      echo "  데이터 정기 갱신 $name: $1"
    fi
  done
}

source_of() { # 계획 API 를 불러 응답의 source(live|cache|snapshot)를 출력
  curl -s -X POST --max-time 90 "$URL/api/users/$1/plan" |
    python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("source", "?"))
except Exception: print("오류")'
}

warm() { # 한 사람의 계획이 캐시에 들어갈 때까지 (최대 3번)
  local user=$1 source
  for attempt in 1 2 3; do
    source_of "$user" >/dev/null
    source=$(source_of "$user")
    if [ "$source" = "cache" ]; then
      echo "  plan $user: 캐시됨 (시도 $attempt)"
      return
    fi
  done
  echo "  plan $user: 캐시 안 됨 (마지막 source=$source). 시연은 ?demo=1 (저장한 결과 재생)을 쓰세요" >&2
}

current() {
  gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" \
    --format='value(spec.template.metadata.annotations["autoscaling.knative.dev/minScale"])'
}

case "${1:-status}" in
  up)
    gcloud run services update "$SERVICE" --project="$PROJECT" --region="$REGION" \
      --min-instances=1 --max-instances=1 --update-env-vars=PLAN_CACHE_SECONDS=43200 --quiet
    refresh_schedules pause
    # 데워 두기: 화면, 페르소나 스냅샷, 그리고 세 사람 계획이 캐시에 들어갈 때까지
    for path in / /api/health /api/users/u001/plan/snapshot; do
      curl -s -o /dev/null -w "  $path %{http_code} %{time_total}s\n" "$URL$path"
    done
    for user in u001 u002 u003; do
      warm "$user"
    done
    ;;
  down)
    gcloud run services update "$SERVICE" --project="$PROJECT" --region="$REGION" \
      --min-instances=0 --max-instances=default --remove-env-vars=PLAN_CACHE_SECONDS --quiet
    refresh_schedules resume
    ;;
  status) ;;
  *)
    echo "사용: $0 up|down|status" >&2
    exit 2
    ;;
esac
echo "최소 인스턴스: $(current || true) (비어 있으면 0)"
echo "캐시 시간: $(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" \
  --format='value(spec.template.spec.containers[0].env)' | grep -o "PLAN_CACHE_SECONDS[^;]*" || echo '기본 600초')"
