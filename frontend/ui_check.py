"""Local browser regression checks. Uses synthetic pixels and a mocked detection API."""
import base64
import io
import json
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts' / 'ui'
OUT.mkdir(parents=True, exist_ok=True)
im = Image.new('RGB', (900, 520), '#dce6f1')
draw = ImageDraw.Draw(im)
draw.rectangle((0, 0, 900, 50), fill='#ffffff')
draw.text((25, 18), 'PixelClean / synthetic review fixture', fill='#192235')
for y, text in [(100, 'API_KEY = EXAMPLE_NOT_A_REAL_SECRET'), (140, 'continued_example_value'), (230, 'EMAIL = example@example.test')]:
    draw.rectangle((20, y - 10, 650, y + 28), fill='white')
    draw.text((30, y), text, fill='black')
data = io.BytesIO()
im.save(data, format='PNG')
payload = {'name': 'synthetic.png', 'mimeType': 'image/png', 'buffer': data.getvalue()}
boxes = [
    {'id': 'b0', 'span_id': 's0', 'type': 'api_key', 'confidence': .86, 'box': [100, 95, 260, 20], 'source': 'rule', 'masked_by_default': True},
    {'id': 'b1', 'span_id': 's0', 'type': 'api_key', 'confidence': .86, 'box': [30, 135, 200, 20], 'source': 'rule', 'masked_by_default': True},
    {'id': 'b2', 'span_id': 's1', 'type': 'email', 'confidence': .65, 'box': [100, 225, 250, 20], 'source': 'model', 'masked_by_default': False},
]
response = {'boxes': boxes, 'image_size': [900, 520], 'latency_ms': {'ocr': 120, 'detect': 30, 'total': 150}, 'model_version': 'fixture'}

meta = {
    'types': ['api_key', 'token', 'private_key', 'password', 'connection_string'],
    'scope': 'mvp', 'formats': ['image/png', 'image/jpeg', 'image/webp'],
    'limits': {'max_upload_bytes': 15 * 1024 * 1024, 'max_pixels': 40_000_000},
    'presets': ['strict', 'balanced', 'relaxed'], 'default_preset': 'balanced', 'taxonomy': [],
}

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, device_scale_factor=1)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/api/meta', lambda route: route.fulfill(json=meta))
    page.route('**/api/detect', lambda route: route.fulfill(json=response))
    page.goto('http://localhost:5173', wait_until='networkidle')
    expect(page.get_by_role('heading', name='스크린샷을 붙여넣으세요')).to_be_visible()
    assert page.get_by_role('button', name='PNG 저장', exact=True).count() == 0
    expect(page.get_by_role('button', name='이메일')).to_have_count(0)
    expect(page.locator('input[type=file]')).to_have_attribute('multiple', '')
    page.screenshot(path=str(OUT / 'idle.png'), full_page=True)
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    page.locator('input[type=file]').set_input_files(payload)
    save = page.get_by_role('button', name='PNG 저장', exact=True)
    expect(save).to_be_enabled()
    expect(page.get_by_role('heading', name='1개 항목을 가렸습니다')).to_be_visible()
    expect(page.locator('.detection-row')).to_have_count(2)
    page.get_by_role('button', name='새 이미지', exact=True).click()
    confirm = page.get_by_role('dialog', name='다른 사진을 선택하시겠습니까?')
    expect(confirm).to_be_visible()
    expect(confirm.get_by_role('button', name='취소', exact=True)).to_be_focused()
    confirm.get_by_role('button', name='취소', exact=True).click()
    expect(page.locator('.detection-row')).to_have_count(2)
    expect(save).to_be_enabled()
    page.get_by_role('button', name='새 이미지', exact=True).click()
    page.keyboard.press('Escape')
    expect(confirm).not_to_be_visible()
    expect(page.locator('.detection-row')).to_have_count(2)

    help_button = page.locator('.canvas-area .help summary')
    assert page.locator('header .help').count() == 0
    help_button.hover()
    expect(page.locator('.help')).to_have_attribute('open', '')
    page.locator('.help > div').hover()
    expect(page.locator('.help')).to_have_attribute('open', '')
    page.mouse.move(10, 10)
    expect(page.locator('.help')).not_to_have_attribute('open', '')
    help_button.focus()
    expect(page.locator('.help')).to_have_attribute('open', '')
    page.keyboard.press('Escape')
    expect(page.locator('.help')).not_to_have_attribute('open', '')
    expect(page.locator('.detection-row').first).to_contain_text('가려짐')
    original_button = page.get_by_role('button', name='원본 보기 B', exact=True)
    text_rect = original_button.locator('span').bounding_box()
    key_rect = original_button.locator('kbd').bounding_box()
    assert abs(text_rect['y'] + text_rect['height']/2 - key_rect['y'] - key_rect['height']/2) < 1
    page.screenshot(path=str(OUT / 'preview.png'), full_page=True)
    # Preview and export share exact pixels, including padded masks and labels.
    expect(page.locator('canvas')).to_be_visible()
    preview = page.locator('canvas').evaluate('(c) => c.toDataURL("image/png").split(",")[1]')
    with page.expect_download() as downloaded:
        save.click()
    exported = Image.open(downloaded.value.path()).convert('RGBA')
    shown = Image.open(io.BytesIO(base64.b64decode(preview))).convert('RGBA')
    assert exported.size == (900, 520) and exported.tobytes() == shown.tobytes()
    assert exported.getpixel((98, 94)) == (0, 0, 0, 255)
    assert 'exif' not in exported.info
    page.get_by_role('button', name='클립보드 복사', exact=True).click()
    expect(page.locator('.toast')).to_contain_text('클립보드에 복사했습니다')
    page.keyboard.down('b')
    expect(page.locator('canvas')).to_have_css('visibility', 'hidden')
    page.keyboard.up('b')
    expect(page.locator('canvas')).to_have_css('visibility', 'visible')
    page.get_by_role('link', name='편집', exact=True).click()
    page.locator('.row-select').first.click()
    editor = page.get_by_role('region', name='선택한 박스 편집')
    expect(editor).to_be_visible()
    expect(page.locator('.side-panel .selection-editor')).to_have_count(1)
    expect(page.locator('.box.selected')).to_have_count(2)
    expect(editor.get_by_role('spinbutton')).to_have_count(0)
    select = editor.get_by_role('combobox', name='종류', exact=True)
    select.focus()
    page.keyboard.press('Alt+ArrowDown')
    page.keyboard.press('Escape')
    select.select_option('password')
    expect(select).to_have_value('password')
    expect(page.locator('.file-info')).to_contain_text('저장 후 수정')
    page.get_by_role('button', name='실행 취소', exact=True).click()
    expect(select).to_have_value('api_key')
    expect(page.locator('.file-info')).to_contain_text('저장 완료')
    page.screenshot(path=str(OUT / 'edit.png'), full_page=True)
    editor.get_by_role('switch').click()
    expect(page.locator('.box.off')).to_have_count(3)
    page.get_by_role('button', name='실행 취소', exact=True).click()
    expect(page.locator('.box.off')).to_have_count(1)
    page.get_by_role('button', name='박스 추가').click()
    expect(page.locator('.box')).to_have_count(4)
    page.get_by_role('button', name='실행 취소', exact=True).click()
    expect(page.locator('.box')).to_have_count(3)
    page.get_by_role('button', name='다시 실행', exact=True).click()
    expect(page.locator('.box')).to_have_count(4)
    page.keyboard.press('Escape')
    stage = page.locator('.stage').bounding_box()
    page.mouse.move(stage['x'] + 600, stage['y'] + 350)
    page.mouse.down()
    page.mouse.move(stage['x'] + 720, stage['y'] + 400, steps=5)
    page.mouse.up()
    expect(page.locator('.box')).to_have_count(5)
    page.get_by_role('button', name='실행 취소', exact=True).click()
    expect(page.locator('.box')).to_have_count(4)
    page.keyboard.press('Escape')
    page.get_by_role('button', name='확대', exact=True).click()
    page.get_by_role('button', name='화면에 맞춤', exact=True).click()
    page.set_viewport_size({'width': 390, 'height': 844})
    # The fitted width is well below 75% of 900px on mobile.
    page.wait_for_function("document.querySelector('.stage').clientWidth < 400")
    fitted = page.locator('.stage').bounding_box()['width']
    page.get_by_role('button', name='축소', exact=True).click()
    assert page.locator('.stage').bounding_box()['width'] < fitted
    page.keyboard.press('0')
    assert abs(page.locator('.stage').bounding_box()['width'] - fitted) < 1
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(OUT / 'mobile-edit.png'), full_page=True)
    page.get_by_role('button', name='라이트 테마', exact=True).click()
    page.screenshot(path=str(OUT / 'mobile-light.png'), full_page=True)
    assert page.evaluate('getComputedStyle(document.documentElement).colorScheme') == 'light'
    page.get_by_role('button', name='새 이미지', exact=True).click()
    page.get_by_role('button', name='새 이미지로 이동', exact=True).click()
    page.route('**/api/detect', lambda route: route.fulfill(status=503, json={'detail': '테스트: 서버에 연결할 수 없습니다.'}))
    page.locator('input[type=file]').set_input_files(payload)
    expect(page.get_by_role('alert')).to_be_visible()
    expect(save).to_be_disabled()
    page.screenshot(path=str(OUT / 'error.png'), full_page=True)
    page.route('**/api/detect', lambda route: route.fulfill(json={**response, 'boxes': []}))
    page.get_by_role('button', name='다시 시도', exact=True).click()
    expect(save).to_be_enabled()
    expect(page.get_by_text('찾은 민감정보가 없습니다.', exact=False)).to_be_visible()
    # Unsupported files never enter the request/processing flow.
    page.get_by_role('button', name='새 이미지', exact=True).click()
    page.get_by_role('button', name='새 이미지로 이동', exact=True).click()
    page.locator('input[type=file]').set_input_files({'name': 'bad.txt', 'mimeType': 'text/plain', 'buffer': b'not an image'})
    expect(page.get_by_role('alert')).to_contain_text('PNG, JPEG, WebP')
    page.get_by_role('button', name='오류 닫기', exact=True).click()
    held = []
    page.route('**/api/detect', lambda route: held.append(route))
    encoded = base64.b64encode(data.getvalue()).decode()
    page.evaluate('''async (encoded) => {
      const blob = await (await fetch('data:image/png;base64,' + encoded)).blob();
      const dt = new DataTransfer(); dt.items.add(new File([blob], 'pasted.png', {type: 'image/png'}));
      window.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt}));
    }''', encoded)
    expect(page.get_by_role('heading', name='탐지하고 있습니다')).to_be_visible()
    expect(save).to_be_disabled()
    page.get_by_role('button', name='취소', exact=True).click()
    expect(page.get_by_role('heading', name='검사를 마치지 못했습니다')).to_be_visible()
    expect(save).to_be_disabled()
    assert held
    held[0].fulfill(json=response)
    page.wait_for_timeout(200)
    expect(save).to_be_disabled()
    page.get_by_role('button', name='새 이미지', exact=True).click()
    page.get_by_role('button', name='새 이미지로 이동', exact=True).click()
    page.route('**/api/detect', lambda route: route.fulfill(json=response))
    page.evaluate('''async (encoded) => {
      const blob = await (await fetch('data:image/png;base64,' + encoded)).blob();
      const dt = new DataTransfer(); dt.items.add(new File([blob], 'dropped.png', {type: 'image/png'}));
      window.dispatchEvent(new DragEvent('drop', {dataTransfer: dt}));
    }''', encoded)
    expect(save).to_be_enabled()
    # Adding another batch keeps the previous work. Duplicate names still have separate state.
    page.locator('input[type=file]').set_input_files([payload, payload])
    photos = page.locator('.photo-list .photo-select')
    expect(photos).to_have_count(3)
    expect(page.locator('.photo-count')).to_contain_text('검사 완료 3/3')
    expect(page.locator('.photo-list canvas.photo-thumb')).to_have_count(3)
    expect(page.locator('.photo-list .review-needed')).to_have_count(3)
    expect(page.locator('.photo-list .saved')).to_have_count(0)
    # Check the initial position, before a click can scroll the toolbar into view.
    page.set_viewport_size({'width': 1280, 'height': 720})
    for mode in ['미리보기', '편집']:
        page.get_by_role('link', name=mode, exact=True).click()
        page.evaluate('window.scrollTo(0, 0)')
        expect(page.get_by_role('toolbar', name='보기 조절')).to_be_in_viewport(ratio=1)
        expect(help_button).to_be_in_viewport(ratio=1)
    page.get_by_role('link', name='미리보기', exact=True).click()
    page.set_viewport_size({'width': 390, 'height': 844})
    with page.expect_download():
        save.click()
    expect(photos.nth(1)).to_contain_text('저장 완료')
    expect(page.locator('.photo-list .saved')).to_have_count(1)
    expect(photos.nth(1)).to_have_attribute('aria-current', 'true')
    page.get_by_role('link', name='편집', exact=True).click()
    expect(page.locator('.box')).to_have_count(3)
    page.get_by_role('button', name='박스 추가').click()
    expect(page.locator('.box')).to_have_count(4)
    expect(editor).to_be_visible()
    expect(editor.get_by_role('spinbutton')).to_have_count(0)
    expect(photos.nth(1)).to_contain_text('저장 후 수정')
    photos.nth(2).click()
    expect(page.locator('.box')).to_have_count(3)
    expect(page.get_by_role('button', name='실행 취소')).to_be_disabled()
    photos.nth(1).click()
    expect(page.locator('.box')).to_have_count(4)
    page.get_by_role('button', name='실행 취소').click()
    expect(page.locator('.box')).to_have_count(3)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    expect(photos.nth(1)).to_contain_text('저장 완료')
    archive = page.get_by_role('button', name='전체 저장 (ZIP)', exact=True)
    with page.expect_download() as downloaded:
        archive.click()
    with zipfile.ZipFile(downloaded.value.path()) as zipped:
        assert zipped.namelist() == [f'pixelclean-{n:03}.png' for n in range(1, 4)]
        for name in zipped.namelist():
            with Image.open(io.BytesIO(zipped.read(name))) as masked:
                assert masked.size == (900, 520)
                assert masked.getpixel((98, 94))[:3] == (0, 0, 0)
    expect(page.locator('.photo-list .saved')).to_have_count(3)
    page.get_by_role('button', name='1번 사진 닫기', exact=True).click()
    page.get_by_role('dialog').get_by_role('button', name='이 사진 닫기').click()
    expect(photos).to_have_count(2)
    expect(photos.first).to_have_attribute('aria-current', 'true')
    page.route('**/api/detect', lambda route: route.fulfill(json={**response, 'image_size': [520, 900]}))
    page.locator('input[type=file]').set_input_files(payload)
    expect(page.get_by_role('alert')).to_contain_text('이미지 크기가 다릅니다')
    expect(save).to_be_disabled()
    expect(archive).to_be_disabled()
    photos.first.click()
    expect(save).to_be_enabled()
    assert not errors, errors
    browser.close()
    (OUT / 'checks.json').write_text(json.dumps({'passed': ['idle', 'grouped spans', 'preview/export pixel equality', 'padding', 'PNG metadata', 'hold original', 'edit selection', 'toggle and undo', 'add undo redo', 'zoom', 'mobile overflow', 'light theme', 'failure blocks export', 'retry empty result', 'file validation', 'clipboard PNG', 'draw undo', 'paste', 'drop', 'loading cancellation ignores late response', 'independent image edits', 'side editor without coordinate inputs', 'fit zoom out', 'saved state and undo', 'individual close', 'masked ZIP', 'image size mismatch blocks export'], 'browser_errors': errors}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Browser checks passed; evidence: artifacts/ui/checks.json')
