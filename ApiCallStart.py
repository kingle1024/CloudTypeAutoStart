"""CloudType 서비스가 멈춰 있으면 다시 시작한다.

CloudType 정책 변경(2026-11 말~12월)으로
  - 이메일/비밀번호 로그인(/auth)은 웹 콘솔에서만 가능하고
  - API 키로는 /stage/{stage}/stat 같은 콘솔 전용 조회를 할 수 없다.
그래서 콘솔에서 발급한 API 키로, ctype CLI 와 같은 경로만 사용한다.
  - 목록: GET /project/{scope}/{project}/stage/{stage}/deployment  (각 항목의 stat.status)
  - 상태: GET .../deployment/{name}/stat                           (목록에 stat 이 없을 때)
  - 시작: PUT .../deployment/{name}  (`ctype deploy` 와 같은 재배포. /start 는 API 키로 403)
"""
import os
import sys

import requests

API_BASE = "https://api.cloudtype.io"
STAGE = "main"
TIMEOUT = 30

# (scope, project) -> 감시할 서비스 이름
TARGETS = {
    ("teran1024", "db"): ["mariadb", "agent-console-electron"],
    ("backend1024", "server"): ["nklcbdty-service", "nklcbdty-batch"],
    ("kingle1024", "devops"): ["redis", "connect-service"],
}

# 이 상태일 때만 start 를 보낸다. (building/deploying/starting 중에는 건드리지 않음)
STOPPED_STATUSES = {"stopped"}


def get_api_key():
    key = (os.getenv("CLOUDTYPE_API_KEY") or "").strip()
    if not key:
        print("CLOUDTYPE_API_KEY 가 없습니다. CloudType 콘솔에서 API 키를 발급해 GitHub Secrets 에 넣으세요.")
        sys.exit(1)
    return key


def stage_path(scope, project):
    return f"{API_BASE}/project/{scope}/{project}/stage/{STAGE}"


def describe_error(response):
    return f"{response.status_code}, content: {response.text[:300]}"


def list_deployments(session, scope, project):
    response = session.get(f"{stage_path(scope, project)}/deployment", timeout=TIMEOUT)
    if response.status_code != 200:
        print(f"[{scope}/{project}] 목록 조회 실패: {describe_error(response)}")
        return None
    data = response.json()
    # 배열로 오거나 {"deployments": [...]} 처럼 감싸서 올 수 있다.
    if isinstance(data, dict):
        data = data.get("deployments") or data.get("items") or []
    return {d.get("name"): d for d in data if isinstance(d, dict)}


def get_status(session, scope, project, name, deployment):
    stat = (deployment or {}).get("stat") or {}
    if stat.get("status"):
        return stat["status"]
    response = session.get(f"{stage_path(scope, project)}/deployment/{name}/stat", timeout=TIMEOUT)
    if response.status_code != 200:
        print(f"[{scope}/{project}] {name} 상태 조회 실패: {describe_error(response)}")
        return None
    return (response.json() or {}).get("status")


def start_deployment(session, scope, project, name):
    # API 키로는 /start 가 막혀 있어(403) `ctype deploy` 와 같은 재배포로 다시 띄운다.
    response = session.put(f"{stage_path(scope, project)}/deployment/{name}", json={}, timeout=TIMEOUT)
    if response.status_code in (200, 201, 202, 204):
        print(f"[{scope}/{project}] {name} 재배포(시작) 요청 성공")
        return True
    print(f"[{scope}/{project}] {name} 재배포(시작) 실패: {describe_error(response)}")
    return False


def main():
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {get_api_key()}"

    ok = True
    for (scope, project), names in TARGETS.items():
        deployments = list_deployments(session, scope, project)
        if deployments is None:
            ok = False
            continue

        for name in names:
            if name not in deployments:
                print(f"[{scope}/{project}] {name} 이(가) 목록에 없습니다. 이름을 확인하세요.")
                ok = False
                continue

            status = get_status(session, scope, project, name, deployments[name])
            print(f"[{scope}/{project}] {name} | status: {status}")
            if status is None:
                ok = False
            elif status in STOPPED_STATUSES:
                ok = start_deployment(session, scope, project, name) and ok

    # 실패를 Actions 에서 빨간불로 보이게 한다.
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
