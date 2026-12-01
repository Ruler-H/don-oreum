#!/usr/bin/env bash
# 시연 당일 콜드 스타트 방지: 최소 인스턴스를 1로 올렸다가 끝나면 0으로 내린다.
#   bash infra/demo-day.sh up      # 시연 시작 전 (최소 1, 바로 데워 둠)
#   bash infra/demo-day.sh down    # 시연 끝나고 (최소 0, 비용 0)
#   bash infra/demo-day.sh status
# 최소 인스턴스 1은 요청이 없어도 인스턴스 1개 비용이 계속 든다. 끝나면 꼭 down.
# Cloud Build 배포(gcloud run deploy)는 이 설정을 이어받으므로, 시연 중에 배포해도 1이 유지된다.
set -euo pipefail

PROJECT=iceu-546
REGION=asia-northeast3
SERVICE=don-oreum
URL=https://don-oreum-1027844336031.asia-northeast3.run.app

current() {
  gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" \
    --format='value(spec.template.metadata.annotations["autoscaling.knative.dev/minScale"])'
}

case "${1:-status}" in
  up)
    gcloud run services update "$SERVICE" --project="$PROJECT" --region="$REGION" --min-instances=1 --quiet
    # 데워 두기: 화면, 페르소나 스냅샷, 계획(캐시) 한 번씩
    for path in / /api/health /api/users/u001/plan/snapshot; do
      curl -s -o /dev/null -w "  $path %{http_code} %{time_total}s\n" "$URL$path"
    done
    for user in u001 u002 u003; do
      curl -s -o /dev/null -w "  plan $user %{http_code} %{time_total}s\n" -X POST "$URL/api/users/$user/plan"
    done
    ;;
  down)
    gcloud run services update "$SERVICE" --project="$PROJECT" --region="$REGION" --min-instances=0 --quiet
    ;;
  status) ;;
  *)
    echo "사용: $0 up|down|status" >&2
    exit 2
    ;;
esac
echo "최소 인스턴스: $(current || true) (비어 있으면 0)"
