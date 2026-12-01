#!/usr/bin/env bash
# Cloud Build 트리거 준비 (한 번만 실행, 다시 실행해도 안전).
#   1. 배포 서비스 계정에 Cloud Build 로그 쓰기 권한
#   2. GitHub 연결 (처음이면 브라우저에서 Cloud Build GitHub 앱 승인 필요)
#   3. 저장소 연결과 main push 트리거
# 사용: bash infra/cloudbuild-setup.sh
set -euo pipefail

PROJECT=iceu-546
REGION=asia-northeast3
CONNECTION=don-oreum-github
REPO_NAME=don-oreum
REPO_URI=https://github.com/Ruler-H/don-oreum.git
TRIGGER=don-oreum-deploy
DEPLOYER=don-oreum-deployer@${PROJECT}.iam.gserviceaccount.com

gcloud config set project "$PROJECT" >/dev/null

echo "1) 배포 서비스 계정 권한 (빌드 로그)"
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${DEPLOYER}" --role=roles/logging.logWriter \
  --condition=None --quiet >/dev/null

echo "2) GitHub 연결"
# 연결을 만들 때 Cloud Build 서비스 에이전트가 GitHub 토큰을 Secret Manager 에 저장한다
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-cloudbuild.iam.gserviceaccount.com" \
  --role=roles/secretmanager.admin --condition=None --quiet >/dev/null
if ! gcloud builds connections describe "$CONNECTION" --region="$REGION" >/dev/null 2>&1; then
  gcloud builds connections create github "$CONNECTION" --region="$REGION"
fi
stage=$(gcloud builds connections describe "$CONNECTION" --region="$REGION" \
  --format='value(installationState.stage)')
if [ "$stage" != "COMPLETE" ]; then
  echo "   브라우저에서 아래 주소를 열어 GitHub 앱을 승인·설치하고(저장소 Ruler-H/don-oreum 선택),"
  echo "   이 스크립트를 다시 실행하세요."
  gcloud builds connections describe "$CONNECTION" --region="$REGION" \
    --format='value(installationState.actionUri)'
  exit 1
fi

echo "3) 저장소 연결"
if ! gcloud builds repositories describe "$REPO_NAME" --connection="$CONNECTION" --region="$REGION" >/dev/null 2>&1; then
  gcloud builds repositories create "$REPO_NAME" \
    --remote-uri="$REPO_URI" --connection="$CONNECTION" --region="$REGION"
fi

echo "4) main push 트리거"
if ! gcloud builds triggers describe "$TRIGGER" --region="$REGION" >/dev/null 2>&1; then
  gcloud builds triggers create github \
    --name="$TRIGGER" --region="$REGION" \
    --repository="projects/${PROJECT}/locations/${REGION}/connections/${CONNECTION}/repositories/${REPO_NAME}" \
    --branch-pattern='^main$' \
    --build-config=cloudbuild.yaml \
    --included-files='backend/**,frontend/**,Dockerfile,.dockerignore,cloudbuild.yaml' \
    --service-account="projects/${PROJECT}/serviceAccounts/${DEPLOYER}" \
    --description='main push → 검사·빌드·Cloud Run 배포'
fi

echo "완료. 트리거 확인: gcloud builds triggers list --region=${REGION}"
echo "지금 한 번 돌려 보기: gcloud builds triggers run ${TRIGGER} --region=${REGION} --branch=main"
