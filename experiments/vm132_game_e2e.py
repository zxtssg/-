"""Exercise the deployed three-player game without printing room bearer tokens."""
import argparse
import json
import time
import urllib.error
import urllib.request


def call(base, method, path, token=None, data=None, expected=200):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status = response.status
            value = json.load(response)
    except urllib.error.HTTPError as error:
        status = error.code
        value = json.load(error)
    assert status == expected, (method, path, status, expected, value)
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default="http://10.43.36.183:8000")
    args = parser.parse_args()
    base = args.api_url.rstrip("/")
    room = call(base, "POST", "/api/rooms", data={"name": "VM132 E2E Listener"})
    code = room["code"]
    tokens = {"listener": room["token"]}
    for role in ("staff", "reporter"):
        joined = call(base, "POST", "/api/rooms/join", data={"name": "VM132 E2E " + role, "code": code})
        tokens[role] = joined["token"]
    for role, token in tokens.items():
        assert call(base, "POST", f"/api/rooms/{code}/role", token, {"role": role})["role"] == role
    room_state = call(base, "GET", f"/api/rooms/{code}", tokens["listener"])
    assert len(room_state["members"]) == 3
    clues = {role: call(base, "GET", f"/api/rooms/{code}/clues", token) for role, token in tokens.items()}
    assert all(items and all(item["role"] == role for item in items) for role, items in clues.items())
    call(base, "GET", f"/api/rooms/{code}/clues/E1", tokens["listener"], expected=404)
    for role, clue_id in (("listener", "L1"), ("staff", "E1"), ("reporter", "R1"),
                          ("staff", "E2"), ("reporter", "R3")):
        call(base, "POST", f"/api/rooms/{code}/share", tokens[role], {"clue_id": clue_id})
    assert call(base, "GET", f"/api/rooms/{code}/clues/E1", tokens["listener"])["id"] == "E1"
    assert call(base, "GET", f"/api/rooms/{code}/questions", tokens["listener"])["unlocked"]

    submitted = call(base, "POST", f"/api/rooms/{code}/analysis", tokens["listener"],
                     {"start": 0, "end": 8, "method": "difference"})
    task_id = submitted["id"]
    deadline = time.monotonic() + 120
    while True:
        task = call(base, "GET", f"/api/rooms/{code}/analysis/{task_id}", tokens["listener"])
        if task["status"] in ("succeeded", "failed"):
            break
        if time.monotonic() > deadline:
            raise TimeoutError("STFT task exceeded 120 seconds")
        time.sleep(0.5)
    assert task["status"] == "succeeded", task.get("error")
    call(base, "PUT", f"/api/rooms/{code}/analysis/{task_id}/note", tokens["listener"],
         {"body": "VM132 three-role game E2E"})
    call(base, "POST", f"/api/rooms/{code}/analysis/{task_id}/publish", tokens["listener"])
    board = call(base, "GET", f"/api/rooms/{code}/board", tokens["staff"])
    assert any(card["id"] == f"F{task_id}" for card in board["cards"])
    answers = [
        {"question_id": "source", "option_id": "digital", "clue_id": f"F{task_id}"},
        {"question_id": "cause", "option_id": "scheduled", "clue_id": "E2"},
        {"question_id": "departure", "option_id": "protect", "clue_id": "R3"},
    ]
    conclusion = call(base, "POST", f"/api/rooms/{code}/submissions", tokens["reporter"],
                      {"answers": answers})
    assert conclusion["score"] == 3 and conclusion["can_reveal"], conclusion
    assert call(base, "POST", f"/api/rooms/{code}/reveal/{conclusion['id']}",
                tokens["reporter"])["revealed"]
    result = call(base, "GET", f"/api/rooms/{code}/result", tokens["staff"])
    assert result["truth"] and result["timeline"]
    assert call(base, "GET", f"/api/rooms/{code}", tokens["listener"])["status"] == "revealed"
    print(json.dumps({"status": "passed", "room": code, "roles": list(tokens),
                      "private_access_denied_before_share": True,
                      "shared_evidence_visible": True, "stft_task_id": task_id,
                      "stft_worker_seconds": task["duration_seconds"],
                      "published_report_visible_to_other_role": True,
                      "conclusion_score": conclusion["score"],
                      "revealed_persisted_across_requests": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
