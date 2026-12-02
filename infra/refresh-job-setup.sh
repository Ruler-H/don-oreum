#!/usr/bin/env bash
# 데이터 정기 갱신 준비 (한 번 실행, 다시 실행해도 안전).
#   외부 OpenAPI(온통청년·금감원) → BigQuery 갱신을 Cloud Run Job 으로 돌리고 Cloud Scheduler 로 깨운다.
#   1. 인증키 비밀값 확인 (youth-api-key, fss-api-key)
#   2. Cloud Run Job don-oreum-refresh (서비스와 같은 이미지·설정, 명령만 refresh_data)
#      전용 서비스 계정 don-oreum-refresh 에만 데이터셋 쓰기 권한 (웹 서비스는 읽기만)
#   3. Cloud Scheduler: 정책 매주 월 04:00, 적금 매월 5일 04:30 (서울 시간)
# 이미지는 main 배포 때 cloudbuild.yaml 이 Job 도 함께 바꾼다.
# 시연 중에는 bash infra/demo-day.sh up 이 정기 실행을 멈추고, down 이 다시 켠다.
#
# 사용: bash infra/refresh-job-setup.sh
# 바로 한 번 돌려 보기: gcloud run jobs execute don-oreum-refresh --region=asia-northeast3 --wait
set -euo pipefail

PROJECT=iceu-546
REGION=asia-northeast3
SERVICE=don-oreum
JOB=don-oreum-refresh
DATASET=don_oreum
SA=don-oreum-refresh@${PROJECT}.iam.gserviceaccount.com
DEPLOYER=don-oreum-deployer@${PROJECT}.iam.gserviceaccount.com
TIMEZONE=Asia/Seoul
POLICY_SCHEDULE="0 4 * * 1"   # 매주 월요일 04:00 (청년정책)
SAVINGS_SCHEDULE="30 4 5 * *" # 매월 5일 04:30 (금감원 적금 공시는 월 단위)

gcloud config set project "$PROJECT" >/dev/null
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com \
  secretmanager.googleapis.com --quiet

echo "1) 인증키 비밀값"
missing=0
for secret in youth-api-key fss-api-key; do
  if ! gcloud secrets describe "$secret" >/dev/null 2>&1; then
    echo "   없음: $secret"
    missing=1
  fi
done
if [ "$missing" = 1 ]; then
  cat <<'EOF'
   인증키를 비밀값으로 만들고 다시 실행하세요 (값은 화면에 나오지 않게 입력):
     read -rs KEY && printf %s "$KEY" | gcloud secrets create youth-api-key --data-file=-   # 온통청년
     read -rs KEY && printf %s "$KEY" | gcloud secrets create fss-api-key --data-file=-     # 금감원
EOF
  exit 1
fi

# 서비스와 같은 이미지·환경 변수를 쓴다 (BigQuery·Vertex AI 설정)
IMAGE=$(gcloud run services describe "$SERVICE" --region="$REGION" \
  --format='value(spec.template.spec.containers[0].image)')
# 값이 쉼표를 담을 수 있어 구분자를 @ 로 바꿔 넘긴다 (gcloud 의 ^구분자^ 문법)
ENV_VARS=$(gcloud run services describe "$SERVICE" --region="$REGION" --format=json |
  python3 -c '
import json, sys
env = json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0].get("env", [])
pairs = [e["name"] + "=" + e["value"] for e in env if "value" in e]
print("^@^" + "@".join(pairs) if pairs else "")
')
ENV_FLAG=()
if [ -n "$ENV_VARS" ]; then ENV_FLAG=(--set-env-vars="$ENV_VARS"); fi
echo "   이미지 $IMAGE"

# 갱신 전용 서비스 계정: 웹 서비스(don-oreum-run)는 데이터셋 읽기만, 쓰기는 이 계정만
echo "   서비스 계정 $SA"
if ! gcloud iam service-accounts describe "$SA" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SA%%@*}" \
    --display-name="돈오름 데이터 갱신 (refresh_data)" --quiet
fi
for role in roles/bigquery.jobUser roles/aiplatform.user; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:${SA}" --role="$role" --condition=None --quiet >/dev/null
done
# 데이터셋 쓰기(WRITER = dataEditor): 데이터셋 접근 목록에 없을 때만 더한다
ACCESS=$(mktemp)
bq show --format=prettyjson "${PROJECT}:${DATASET}" | SA="$SA" python3 -c '
import json, os, sys
d = json.load(sys.stdin)
entry = {"role": "WRITER", "userByEmail": os.environ["SA"]}
if entry not in d["access"]:
    d["access"].append(entry)
json.dump({"access": d["access"]}, sys.stdout)
' >"$ACCESS"
bq update --source "$ACCESS" "${PROJECT}:${DATASET}" >/dev/null
rm -f "$ACCESS"
# main 배포(cloudbuild.yaml)가 Job 이미지를 바꿀 때 이 계정으로 실행되는 Job 을 고칠 수 있게
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --member="serviceAccount:${DEPLOYER}" --role=roles/iam.serviceAccountUser --quiet >/dev/null

for secret in youth-api-key fss-api-key django-secret-key; do
  gcloud secrets add-iam-policy-binding "$secret" \
    --member="serviceAccount:${SA}" --role=roles/secretmanager.secretAccessor \
    --condition=None --quiet >/dev/null
done

echo "2) Cloud Run Job $JOB"
gcloud run jobs deploy "$JOB" \
  --region="$REGION" \
  --image="$IMAGE" \
  --service-account="$SA" \
  --command=python \
  --args=manage.py,refresh_data \
  "${ENV_FLAG[@]}" \
  --set-secrets="DJANGO_SECRET_KEY=django-secret-key:latest,YOUTH_API_KEY=youth-api-key:latest,FSS_API_KEY=fss-api-key:latest" \
  --memory=1Gi \
  --task-timeout=30m \
  --max-retries=0 \
  --quiet

# Scheduler 가 인수(--only)를 바꿔 Job 을 실행할 수 있게
gcloud run jobs add-iam-policy-binding "$JOB" --region="$REGION" \
  --member="serviceAccount:${SA}" --role=roles/run.jobsExecutorWithOverrides \
  --condition=None --quiet >/dev/null

echo "3) Cloud Scheduler"
RUN_URL="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/${JOB}:run"
schedule() { # 이름 스케줄 --only 값
  local name=$1 cron=$2 only=$3
  local body="{\"overrides\":{\"containerOverrides\":[{\"args\":[\"manage.py\",\"refresh_data\",\"--only\",\"${only}\"]}]}}"
  local verb=create
  if gcloud scheduler jobs describe "$name" --location="$REGION" >/dev/null 2>&1; then
    verb=update
  fi
  gcloud scheduler jobs "$verb" http "$name" \
    --location="$REGION" \
    --schedule="$cron" \
    --time-zone="$TIMEZONE" \
    --uri="$RUN_URL" \
    --http-method=POST \
    --message-body="$body" \
    --oauth-service-account-email="$SA" \
    --quiet >/dev/null
  echo "   $name: $cron ($TIMEZONE) → refresh_data --only $only"
}
schedule don-oreum-refresh-policies "$POLICY_SCHEDULE" policies
schedule don-oreum-refresh-savings "$SAVINGS_SCHEDULE" savings

echo "완료."
echo "  바로 한 번: gcloud run jobs execute $JOB --region=$REGION --wait"
echo "  기록 보기: gcloud run jobs executions list --job=$JOB --region=$REGION"
