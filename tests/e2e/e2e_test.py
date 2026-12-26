"""
확장 프로그램 E2E 테스트 (Playwright + Chrome for Testing).

- 실제 제타 대신 tests/e2e/mock 의 가상 페이지를 같은 주소(zeta-ai.io, frame.pingpong.ai)로 응답한다.
  확장 입장에서는 주소와 iframe 구조가 실제와 같다. 테스트 페이지에는 가상의 문장만 있다.
- 사이드 패널은 Playwright 로 열 수 없어서 패널 HTML 을 일반 탭으로 열고 ?room= 으로 대화방을 지정한다.
  "지금 탭의 주소로 대화방 찾기"는 서비스 워커에서 탭 주소를 읽는 것으로 따로 확인한다.

실행: python3 tests/e2e/e2e_test.py  (환경 변수 CHROME 으로 브라우저 경로 지정 가능)
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MOCK = Path(__file__).resolve().parent / "mock"
SHOTS = Path(os.environ.get("SHOTS", "/tmp/story-threads-shots"))
ROOM_A = "aaaaaaaa-1111-4111-8111-111111111111"
ROOM_B = "bbbbbbbb-2222-4222-8222-222222222222"
ROOM_C = "cccccccc-3333-4333-8333-333333333333"
ROOM_D = "dddddddd-4444-4444-8444-444444444444"
FRAME_URL = "https://frame.pingpong.ai/v3/index.html"

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail and not condition else ""))


def route_mocks(context):
    def zeta(route):
        if "/rooms/" in route.request.url:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=(MOCK / "room.html").read_text())
        else:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body="<title>제타</title><p>plot page</p>")

    context.route("https://zeta-ai.io/**", zeta)
    context.route(f"{FRAME_URL}*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8",
                                                     body=(MOCK / "frame.html").read_text()))


def launch(p, user_dir):
    context = p.chromium.launch_persistent_context(
        user_dir,
        executable_path=os.environ.get("CHROME") or p.chromium.executable_path,
        headless=True,
        args=[f"--disable-extensions-except={ROOT}", f"--load-extension={ROOT}", "--lang=ko-KR"],
        viewport={"width": 1280, "height": 860},
    )
    route_mocks(context)
    worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
    return context, worker


def wait_until(page, expression, timeout_ms=5000):
    """확장 페이지는 CSP 때문에 wait_for_function 을 못 써서, evaluate 로 직접 반복 확인한다."""
    waited = 0
    while waited < timeout_ms:
        if page.evaluate(expression):
            return True
        page.wait_for_timeout(100)
        waited += 100
    raise AssertionError(f"timeout: {expression}")


def room_data(worker, room_id):
    return worker.evaluate("(k) => chrome.storage.local.get(k).then(d => d[k] ?? null)", f"room:{room_id}")


def send(page, message):
    """패널이 background 로 보내는 메시지를 그대로 보낸다."""
    return page.evaluate("(m) => chrome.runtime.sendMessage(m)", message)


def paste_text(context):
    """클립보드 내용을 일반 페이지 textarea 에 붙여 넣어 읽는다."""
    page = context.new_page()
    page.set_content("<textarea id='t'></textarea>")
    page.focus("#t")
    page.keyboard.press("Control+V")
    value = page.input_value("#t")
    page.close()
    return value


def switch_room(panel, other_page, room_id):
    panel.evaluate("(r) => history.replaceState(null, '', '?room=' + r)", room_id)
    other_page.bring_to_front()  # tabs.onActivated → 패널이 대화방을 다시 확인
    panel.bring_to_front()
    wait_until(panel, f"document.querySelector('#room-line').textContent.includes('{room_id[:8]}')")


def state_checks(context, worker, ext_id):
    for room, texts in ((ROOM_C, ["C 첫째", "C 둘째", "C 셋째"]), (ROOM_D, ["D 첫째"])):
        for t in texts:
            worker.evaluate("""async ([room, text]) => {
                const key = 'room:' + room;
                const d = (await chrome.storage.local.get(key))[key] ?? {version:1, roomId: room, currentRun:1, runs:[{n:1, startedAt: 1}], threads:[], updatedAt:1};
                d.threads.push({id: crypto.randomUUID(), run:1, type:'clue', text, note:'', status:'open', createdAt: Date.now() + d.threads.length, updatedAt: 1});
                await chrome.storage.local.set({[key]: d});
            }""", [room, t])
    other = context.new_page()
    other.goto(f"https://zeta-ai.io/ko/rooms/{ROOM_C}")
    panel = open_panel(context, ext_id, ROOM_C)
    wait_until(panel, "document.querySelectorAll('.item').length === 3")

    # (1) 삭제 확인창을 띄운 채 다른 방으로 이동
    panel.click("#delete-room")
    switch_room(panel, other, ROOM_D)
    check("방을 옮기면 삭제 확인창이 닫힘", not panel.is_visible("#delete-confirm"))
    panel.evaluate("document.querySelector('#delete-confirm').hidden = false")  # 남아 있었다고 가정하고 확인
    panel.click("#delete-yes")
    panel.wait_for_timeout(300)
    check("이전 방에서 띄운 삭제 확인은 새 방을 지우지 않음",
          room_data(worker, ROOM_D) is not None and room_data(worker, ROOM_C) is not None)
    # 새 회차 확인창도 같은 조건
    panel.click("#new-run")
    switch_room(panel, other, ROOM_C)
    panel.evaluate("document.querySelector('#new-run-confirm').hidden = false")
    panel.click("#new-run-yes")
    panel.wait_for_timeout(300)
    check("이전 방에서 띄운 새 회차 확인은 새 방에 적용되지 않음",
          len(room_data(worker, ROOM_C)["runs"]) == 1 and len(room_data(worker, ROOM_D)["runs"]) == 1)

    # (2) 메모 입력 직후(500ms 이내) 방 전환
    item = panel.locator(".item").first
    item_id = item.get_attribute("data-id")
    item.locator(".add-note").click()
    item.locator(".note").type("빨리 옮김")
    switch_room(panel, other, ROOM_D)
    panel.wait_for_timeout(900)
    c_note = next(t for t in room_data(worker, ROOM_C)["threads"] if t["id"] == item_id)["note"]
    check("방 전환 직전 메모가 원래 방에 저장됨", c_note == "빨리 옮김", repr(c_note))
    check("새 방 목록이 바로 표시됨", panel.locator(".item").count() == 1 and "D 첫째" in panel.inner_text("#list"))

    # (3) 여러 개 선택 후 일부 삭제
    switch_room(panel, other, ROOM_C)
    wait_until(panel, "document.querySelectorAll('.item').length === 3")
    for i in range(3):
        panel.locator(".item .pick-box").nth(i).check()
    removed_text = panel.locator(".item .text").nth(1).inner_text()
    panel.locator(".item").nth(1).locator(".remove").click()
    wait_until(panel, "document.querySelectorAll('.item').length === 2")
    recall = panel.input_value("#recall-text")
    check("선택 항목 삭제 후 다시 꺼내기 문장 갱신",
          recall.count("\n") == 1 and removed_text not in recall and panel.inner_text("#picked-count") == "2", recall)
    # 다른 패널에서 지워도 갱신
    panel2 = open_panel(context, ext_id, ROOM_C)
    wait_until(panel2, "document.querySelectorAll('.item').length === 2")
    gone = panel2.locator(".item").first
    gone_text = gone.locator(".text").inner_text()
    gone.locator(".remove").click()
    wait_until(panel, "document.querySelectorAll('.item').length === 1")
    check("다른 패널에서 지운 선택 항목도 문장에서 빠짐",
          gone_text not in panel.input_value("#recall-text") and panel.inner_text("#picked-count") == "1")
    panel2.close()
    panel.close()
    other.close()


def open_panel(context, ext_id, room=None, width=380, height=820):
    page = context.new_page()
    page.set_viewport_size({"width": width, "height": height})
    query = f"?room={room}" if room else ""
    page.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html{query}")
    return page


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    user_dir = tempfile.mkdtemp(prefix="st-e2e-")
    try:
        with sync_playwright() as p:
            context, worker = launch(p, user_dir)
            ext_id = worker.url.split("/")[2]

            # 1) 권한 범위
            manifest = worker.evaluate("chrome.runtime.getManifest()")
            check("권한은 sidePanel, storage 만", sorted(manifest["permissions"]) == ["sidePanel", "storage"])
            check("호스트 권한은 zeta-ai.io 하나", manifest["host_permissions"] == ["https://zeta-ai.io/*"])
            check("콘텐츠 스크립트 없음", "content_scripts" not in manifest)

            # 2) 제타 구조: 최상위 zeta-ai.io + 교차 출처 채팅 iframe
            page = context.new_page()
            page.goto(f"https://zeta-ai.io/ko/rooms/{ROOM_A}")
            frame = page.frame(url=lambda u: u.startswith(FRAME_URL))
            check("채팅 본문이 교차 출처 iframe 안에 있음", frame is not None and frame.locator("#m1").count() == 1)
            tab = worker.evaluate("chrome.tabs.query({url: 'https://zeta-ai.io/*'}).then(t => t[0])")
            check("탭 주소로 대화방을 알 수 있음(호스트 권한)", tab and tab["url"].endswith(ROOM_A), str(tab and tab.get("url")))
            check("AI 메시지는 선택 불가(실제 제타와 같은 조건)", frame.evaluate("getComputedStyle(document.querySelector('#m1')).userSelect") == "none")

            # 3) 패널 빠른 입력
            panel = open_panel(context, ext_id, ROOM_A)
            wait_until(panel, "!document.querySelector('#inside').hidden")
            check("처음에는 사용 안내 표시", panel.is_visible("#how-to"))
            panel.fill("#quick-text", "  은색 나침반은 북쪽이 아니라\n 섬 안쪽을 가리킨다  ")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 1")
            data = room_data(worker, ROOM_A)
            check("Enter 로 저장, 공백 정리, 기본 유형 단서",
                  data["threads"][0]["text"] == "은색 나침반은 북쪽이 아니라 섬 안쪽을 가리킨다" and data["threads"][0]["type"] == "clue"
                  and panel.input_value("#quick-text") == "")

            panel.fill("#quick-text", "첫 줄")
            panel.press("#quick-text", "Shift+Enter")
            check("Shift+Enter 는 줄바꿈(저장 안 함)", panel.input_value("#quick-text") == "첫 줄\n" and len(room_data(worker, ROOM_A)["threads"]) == 1)

            # 붙여 넣은 긴 메시지: 글자 수 경고 → 저장 시 500자로 자름
            panel.fill("#quick-text", "*지문* " + "가" * 600)
            check("500자 초과 시 글자 수 경고", "over" in panel.get_attribute("#quick-count", "class"))
            panel.click("#quick-type [data-type=event]")
            panel.click("#quick-add button[type=submit]")
            wait_until(panel, "document.querySelectorAll('.item').length === 2")
            long_text = next(t for t in room_data(worker, ROOM_A)["threads"] if t["type"] == "event")["text"]
            check("긴 텍스트는 500자로 잘려 저장", len(long_text) == 500 and long_text.endswith("…"))

            panel.fill("#quick-text", "은색 나침반은 북쪽이 아니라 섬 안쪽을 가리킨다")
            panel.click("#quick-type [data-type=clue]")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelector('#quick-result').textContent.includes('이미')")
            check("같은 회차·유형 중복은 저장하지 않고 안내", len(room_data(worker, ROOM_A)["threads"]) == 2)
            panel.fill("#quick-text", "")

            # 4) 동시 요청 5건이 겹쳐도 모두 보존(쓰기는 background 한 곳에서 순서대로)
            panel.evaluate("""(room) => Promise.all([1,2,3,4,5].map(i => chrome.runtime.sendMessage(
                {action: 'add', roomId: room, type: i % 2 ? 'promise' : 'event', text: '연속 저장 ' + i})))""", ROOM_A)
            wait_until(panel, "document.querySelectorAll('.item').length === 7")
            check("동시 저장 5건 모두 보존", len(room_data(worker, ROOM_A)["threads"]) == 7)

            # 5) 잘못된 요청은 무시
            check("잘못된 유형 거부", not send(panel, {"action": "add", "roomId": ROOM_A, "type": "x", "text": "a"})["ok"])
            send(panel, {"action": "update", "roomId": ROOM_A, "id": data["threads"][0]["id"], "patch": {"text": "조작", "run": 99}})
            t0 = next(t for t in room_data(worker, ROOM_A)["threads"] if t["id"] == data["threads"][0]["id"])
            check("본문·회차는 수정 요청으로 바뀌지 않음", t0["text"].startswith("은색") and t0["run"] == 1)

            # 6) 다른 방은 따로
            send(panel, {"action": "add", "roomId": ROOM_B, "type": "promise", "text": "선장이 내일 해 지기 전까지 배를 고쳐 주기로 함"})
            check("방 B 기록은 방 B에만", len(room_data(worker, ROOM_B)["threads"]) == 1 and len(room_data(worker, ROOM_A)["threads"]) == 7)

            # 7) 다시 찾기: 필터, 검색
            panel.click("#type-chips [data-type=clue]")
            check("유형 필터(단서)", panel.locator(".item").count() == 1)
            panel.click("#type-chips [data-type=all]")
            panel.fill("#search", "연속 저장 3")
            check("검색", panel.locator(".item").count() == 1)
            panel.fill("#search", "")

            # 8) 다시 꺼내기
            panel.locator(".item .pick-box").nth(0).check()
            panel.locator(".item .pick-box").nth(6).check()
            recall = panel.input_value("#recall-text")
            check("장면형 문장 생성(두 줄, 지문 표시)", recall.count("\n") == 1 and recall.count("*") == 4, recall)
            panel.select_option("#style-select", "line")
            check("대사형으로 바꾸면 문장도 바뀜", "*" not in panel.input_value("#recall-text"))
            panel.select_option("#style-select", "note")
            check("참고 메모형", panel.input_value("#recall-text").startswith("(앞선 이야기 참고"))
            panel.fill("#recall-text", "직접 고친 문장")
            panel.click("#copy")
            wait_until(panel, "document.querySelector('#copy-result').textContent !== ''")
            check("복사 성공 안내", panel.inner_text("#copy-result") == "복사했어요. 제타 입력창에 붙여 넣으세요.", panel.inner_text("#copy-result"))
            check("클립보드에 고친 문장이 들어감", paste_text(context) == "직접 고친 문장")
            # 복사가 실패하면 실패 안내와 함께 문장을 선택해 둔다(성공 안내와 구분)
            panel.evaluate("() => { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')); }")
            panel.click("#copy")
            wait_until(panel, "document.querySelector('#copy-result').textContent.includes('못했')")
            sel = panel.evaluate("(() => { const t = document.querySelector('#recall-text'); return [t.selectionStart, t.selectionEnd, t.value.length]; })()")
            check("복사 실패 시 실패 안내와 문장 선택", sel[0] == 0 and sel[1] == sel[2] > 0)
            panel.click("#clear-pick")
            check("선택 해제하면 꺼내기 영역 숨김", not panel.is_visible("#composer"))

            # 9) 메모, 상태, 삭제
            first = panel.locator(".item").first
            first_id = first.get_attribute("data-id")
            first.locator(".add-note").click()
            first.locator(".note").fill("섬 안쪽 동굴과 관련 있을 듯")
            panel.wait_for_timeout(900)
            check("메모 저장(입력 멈춘 뒤)", next(t for t in room_data(worker, ROOM_A)["threads"] if t["id"] == first_id)["note"] == "섬 안쪽 동굴과 관련 있을 듯")
            panel.locator("body").click(position={"x": 5, "y": 5})
            first.locator(".toggle-status").click()
            wait_until(panel, "document.querySelector('#count-resolved').textContent === '1'")
            check("해결로 표시하면 진행 중 목록에서 빠짐", panel.locator(".item").count() == 6)
            panel.locator(".item").first.locator(".remove").click()
            wait_until(panel, "document.querySelectorAll('.item').length === 5")
            check("삭제", len(room_data(worker, ROOM_A)["threads"]) == 6)

            # 10) 패널 두 개(복수 탭/창)가 같은 데이터를 보여 주는지
            panel2 = open_panel(context, ext_id, ROOM_A)
            wait_until(panel2, "document.querySelectorAll('.item').length === 5")
            panel2.fill("#quick-text", "지난밤 등불이 세 번 깜빡이고 꺼짐")
            panel2.click("#quick-type [data-type=event]")
            panel2.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            check("다른 패널에서 저장한 것이 바로 반영", True)
            panel2.close()

            # 11) 회차
            panel.click("#new-run")
            panel.click("#new-run-yes")
            wait_until(panel, "document.querySelector('#run-select').options.length === 2")
            check("새 회차는 비어 있음", panel.locator(".item").count() == 0 and panel.is_visible("#how-to"))
            panel.fill("#quick-text", "은색 나침반은 북쪽이 아니라 섬 안쪽을 가리킨다")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 1")
            check("새 회차에는 같은 문장도 저장 가능", True)
            panel.select_option("#run-select", "1")
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            check("이전 회차로 돌아가면 이전 기록", True)
            panel.screenshot(path=str(SHOTS / "panel-list.png"))

            # 12) 새로고침, 내보내기
            panel.reload()
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            check("새로고침 후에도 유지", True)
            with panel.expect_download() as dl:
                panel.click("#export")
            exported = json.loads(Path(dl.value.path()).read_text())
            check("내보내기 JSON에 두 회차 모두 포함", exported["room"]["roomId"] == ROOM_A and len(exported["room"]["threads"]) == 8)

            # 13) 사용자 텍스트가 HTML 로 해석되지 않음
            panel.fill("#quick-text", '<img src=x onerror="document.title=\'pwned\'">')
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 7")
            check("HTML 문자열은 글자로만 표시", panel.title() != "pwned" and panel.locator(".item img").count() == 0)

            # 14) 대화방 전환 중 상태(패널의 ?room= 을 바꾸고 다른 탭을 활성화해 전환을 흉내 냄)
            state_checks(context, worker, ext_id)

            # 15) 대화방이 아닐 때
            outside = open_panel(context, ext_id, None, height=400)
            outside.wait_for_timeout(300)
            check("대화방이 아니면 안내만 표시(입력란 없음)", outside.is_visible("#outside") and not outside.is_visible("#quick-add"))
            outside.close()

            # 16) 방 기록 삭제
            panel.click("#delete-room")
            panel.click("#delete-yes")
            panel.wait_for_timeout(300)
            check("이 방 기록만 삭제", room_data(worker, ROOM_A) is None and room_data(worker, ROOM_B) is not None)
            context.close()

            # 17) 브라우저 재시작 후 유지
            context, worker = launch(p, user_dir)
            check("브라우저 재시작 후에도 유지", room_data(worker, ROOM_B) and len(room_data(worker, ROOM_B)["threads"]) == 1)

            # 18) 외부 요청 없음
            requests = []
            panel = context.new_page()
            panel.on("request", lambda r: requests.append(r.url))
            panel.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html?room={ROOM_B}")
            wait_until(panel, "document.querySelectorAll('.item').length === 1")
            external = [u for u in requests if not u.startswith("chrome-extension://")]
            check("패널은 외부 요청 0건", not external, ", ".join(external))
            context.close()
    finally:
        shutil.rmtree(user_dir, ignore_errors=True)

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
