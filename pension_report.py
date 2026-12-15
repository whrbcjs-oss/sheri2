"""Fill the supplied Shinhan retirement-pension forms without redesigning them."""
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import base64
import os

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / 'assets' / 'pension'
DPI = 150
SCALE = DPI / 72


def _font(size=8.5, bold=False):
    windows = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    candidates = [
        windows / ('malgunbd.ttf' if bold else 'malgun.ttf'),
        windows / 'gulim.ttc',
        Path('/usr/share/fonts/opentype/noto') / ('NotoSansCJK-Bold.ttc' if bold else 'NotoSansCJK-Regular.ttc'),
        Path('/System/Library/Fonts/AppleSDGothicNeo.ttc'),
    ]
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), max(8, round(size * SCALE)))
    raise ValueError('한글 출력 글꼴을 찾지 못했습니다. Windows 맑은 고딕 설치 여부를 확인하세요.')


def _pages(prefix):
    paths = sorted(TEMPLATES.glob(prefix + '-*.jpg'), key=lambda p: int(p.stem.rsplit('-', 1)[1]))
    if not paths:
        raise ValueError('신한은행 공식 양식 파일을 찾지 못했습니다.')
    return [Image.open(path).convert('RGB') for path in paths]


def _fit(draw, box, value, size=8.5, bold=False, align='left'):
    value = str(value or '').strip()
    if not value:
        return
    x0, y0, x1, y1 = [round(v * SCALE) for v in box]
    font_size = size
    font = _font(font_size, bold)
    while font_size > 4.5 and draw.textbbox((0, 0), value, font=font)[2] > x1 - x0 - 4:
        font_size -= .25
        font = _font(font_size, bold)
    bounds = draw.textbbox((0, 0), value, font=font)
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    x = x0 + 2 if align == 'left' else x1 - width - 2 if align == 'right' else x0 + (x1 - x0 - width) / 2
    y = y0 + (y1 - y0 - height) / 2 - bounds[1]
    draw.text((x, y), value, font=font, fill='black')


def _inline(draw, box, segments, size=5.2, align='left'):
    """Draw differently colored text runs on one line without changing wording."""
    x0, y0, x1, y1 = [round(v * SCALE) for v in box]
    font_size = size
    font = _font(font_size)
    while font_size > 4.0:
        width = sum(draw.textlength(text, font=font) for text, _ in segments)
        if width <= x1 - x0 - 4:
            break
        font_size -= .2
        font = _font(font_size)
    width = sum(draw.textlength(text, font=font) for text, _ in segments)
    bounds = draw.textbbox((0, 0), '가', font=font)
    height = bounds[3] - bounds[1]
    cursor = x0 + 2 if align == 'left' else x0 + (x1 - x0 - width) / 2
    y = y0 + (y1 - y0 - height) / 2 - bounds[1]
    for text, color in segments:
        draw.text((cursor, y), text, font=font, fill=color)
        cursor += draw.textlength(text, font=font)


def _image(payload, prefix):
    raw = payload.get(prefix + '_data')
    if not raw:
        return None
    try:
        image = Image.open(BytesIO(base64.b64decode(raw))).convert('RGBA')
        return image
    except Exception:
        return None


def _transparent_seal(image):
    """Remove only the paper background and keep the red impression vivid."""
    if image is None:
        return None
    image = image.convert('RGBA')
    pixels = []
    for red, green, blue, alpha in image.getdata():
        redness = red - max(green, blue)
        if (red >= 238 and green >= 238 and blue >= 238) or redness < 12:
            pixels.append((255, 255, 255, 0))
        else:
            pixels.append((max(red, 185), min(green, 48), min(blue, 58), alpha))
    image.putdata(pixels)
    bounds = image.getbbox()
    return image.crop(bounds) if bounds else None


def _paste(page, image, box):
    if image is None:
        return
    x0, y0, x1, y1 = [round(v * SCALE) for v in box]
    image = image.copy()
    image.thumbnail((x1 - x0, y1 - y0), Image.Resampling.LANCZOS)
    page.paste(image, (x0 + (x1 - x0 - image.width) // 2, y0 + (y1 - y0 - image.height) // 2), image)


def _clear(page, box, fill='white'):
    """Clear a writable form area without touching its surrounding rules."""
    ImageDraw.Draw(page).rectangle(tuple(round(v * SCALE) for v in box), fill=fill)


def _registration_grid(page):
    """Restore the page-1 additional-information grid hidden by sample cleanup."""
    draw = ImageDraw.Draw(page)
    gray = (128, 128, 128)
    black = (40, 40, 40)
    xs = [42.5, 113.4, 304.8, 375.6, 559.9]
    ys = [358.0, 379.9, 398.8, 415.1, 430.1, 451.0, 475.2, 499.6, 580.1]
    for x in xs:
        color = black if x in (xs[0], xs[-1]) else gray
        draw.line((round(x * SCALE), round(ys[0] * SCALE), round(x * SCALE), round(ys[-1] * SCALE)), fill=color, width=1)
    for y in ys:
        color = black if y in (ys[0], ys[-1]) else gray
        draw.line((round(xs[0] * SCALE), round(y * SCALE), round(xs[-1] * SCALE), round(y * SCALE)), fill=color, width=1)


def _rule(draw, points, color=(75, 150, 185), width=.6):
    draw.line(tuple(round(value * SCALE) for point in points for value in point), fill=color, width=max(1, round(width * SCALE)))


def _cell(draw, box, fill='white', outline=(70, 155, 190), width=.55):
    coords = tuple(round(value * SCALE) for value in box)
    draw.rectangle(coords, fill=fill, outline=outline, width=max(1, round(width * SCALE)))


def _payment_company_table(page, case, source):
    """Rebuild the official company table whose proprietary font breaks in PDF conversion."""
    _clear(page, (40, 126, 556, 263))
    draw = ImageDraw.Draw(page)
    blue = (65, 174, 217)
    pale = (211, 240, 249)
    red = (235, 20, 30)
    x = [43.8, 84.8, 125.0, 209.0, 276.0, 315.0, 364.0, 475.0, 553.0]
    y = [128.8, 151.0, 169.5, 187.5, 209.5, 232.0]

    # Main table fills and rules.
    _cell(draw, (x[0], y[0], x[-1], y[4]), 'white', blue)
    _cell(draw, (x[0], y[0], x[1], y[4]), pale, blue)
    _cell(draw, (x[4], y[0], x[5], y[4]), pale, blue)
    for value in (x[1], x[2], x[4], x[5], x[6], x[7]):
        _rule(draw, ((value, y[0]), (value, y[4])), blue)
    # 신고인감 칸은 회사명 행에만 존재합니다. 퇴직연금 계좌번호
    # 값 영역은 회사명 값·신고인감 폭을 합친 하나의 병합 셀입니다.
    _rule(draw, ((x[3], y[0]), (x[3], y[2])), blue)
    # Company name spans the first two participant rows; the retirement
    # account spans the remaining rows, exactly as in the supplied form.
    _rule(draw, ((x[1], y[2]), (x[4], y[2])), blue)
    # 가입자정보는 성명·주민번호·연락처의 세 행만 사용합니다.
    # 연락처 셀 가운데를 가르는 불필요한 선을 만들지 않습니다.
    for value in (y[1], y[2]):
        _rule(draw, ((x[5], value), (x[7], value)), blue)
    draw.rectangle(tuple(round(value * SCALE) for value in (x[0], y[0], x[7], y[4])), outline=red, width=max(2, round(1.5 * SCALE)))

    # Company contact row.
    _cell(draw, (x[0], y[4], x[-1], y[5]), 'white', blue)
    for value in (x[2], x[5], x[6]):
        _rule(draw, ((value, y[4]), (value, y[5])), blue)

    _fit(draw, (x[0], y[0], x[1], y[4]), '기업\n정보', 7.5, True, 'center')
    _fit(draw, (x[1], y[0], x[2], y[2]), '회사명', 7, align='center')
    _fit(draw, (x[2], y[0], x[3], y[2]), source['name'], 8, True, 'center')
    _fit(draw, (x[3], y[0], x[4], y[2]), '(신고인감/서명)', 6.2, align='center')
    _fit(draw, (x[1], y[2], x[2], y[4]), '퇴직연금\n계좌번호', 6.7, align='center')
    _fit(draw, (x[2], y[2], x[4], y[4]), source['pension_account'], 8.5, align='center')
    _fit(draw, (x[4], y[0], x[5], y[4]), '가입자\n정보', 7.2, True, 'center')
    _fit(draw, (x[5], y[0], x[6], y[1]), '성명', 7, align='center')
    _fit(draw, (x[6], y[0], x[7], y[1]), case['employee_name'], 8, align='center')
    _fit(draw, (x[5], y[1], x[6], y[2]), '주민번호', 6.7, align='center')
    _fit(draw, (x[6], y[1], x[7], y[2]), case['resident_no'], 7.2, align='center')
    _fit(draw, (x[5], y[2], x[6], y[4]), '연락처', 6.7, align='center')
    _fit(draw, (x[6], y[2], x[7], y[4]), case['phone'], 7.2, align='center')
    _fit(draw, (x[7], y[0], x[8], y[4]), '(인감/서명)\n근로자(가입자)가\n직접 신청하는 경우\n날인 필수', 5.7, align='center')
    _fit(draw, (x[0], y[4], x[2], y[5]), '회사담당자명', 6.7, align='center')
    _fit(draw, (x[2], y[4], x[5], y[5]), source.get('contact_name'), 7.2, align='center')
    _fit(draw, (x[5], y[4], x[6], y[5]), '연락처', 6.7, align='center')
    _fit(draw, (x[6], y[4], x[8], y[5]), source.get('contact_phone'), 7.2, align='center')
    # Official 1.8cm square seal. It may overlap cell rules; only the paper
    # background is transparent, so the red impression remains vivid.
    seal = _transparent_seal(_image(source, 'seal'))
    _paste(page, seal, (217.0, 123.6, 268.0, 174.6))

    foot = [
        '주1) 회사에서 지급 신청을 하는 경우, (신고인감/서명)에 사전에 신고된 인감/서명 날인 필수',
        '주2) 가입자정보는 필수기재 사항이며 가입자 인감/서명 날인은 선택이나 폐업 등의 사유로 가입자가 직접 지급 신청을 하는 경우 필수',
        '주3) 특약거래 약정이 되어 있어 전자매체(E-mail/Fax)를 통한 퇴직급여 지급 신청을 하는 경우 필수 기재',
    ]
    for index, value in enumerate(foot):
        _fit(draw, (43, 234 + index * 8, 553, 242 + index * 8), value, 5.4)


def _payment_detail_tables(page, case):
    """Restore page-2 bank and company-return tables using the official grid."""
    _clear(page, (40, 72, 555, 503))
    draw = ImageDraw.Draw(page)
    blue = (65, 174, 217)
    pale = (211, 240, 249)
    red = (235, 20, 30)

    # Section 3 title and account table.
    draw.rectangle(tuple(round(v * SCALE) for v in (42, 74, 553, 93)), fill=(244, 244, 244))
    _fit(draw, (48, 74, 300, 93), '3. 입금계좌정보', 10, True)
    _fit(draw, (393, 75, 550, 91), '*빨간색 굵은선은 필수 기재사항', 5.7, True, 'right')
    x3 = [43.7, 92.9, 198.7, 274.7, 366.9, 459.1, 551.3]
    y3 = [97.3, 117.5, 137.8]
    _cell(draw, (x3[0], y3[0], x3[-1], y3[-1]), 'white', blue)
    _cell(draw, (x3[0], y3[0], x3[1], y3[-1]), pale, blue)
    for value in x3[1:-1]:
        _rule(draw, ((value, y3[0]), (value, y3[-1])), blue)
    _rule(draw, ((x3[1], y3[1]), (x3[-1], y3[1])), blue)
    _fit(draw, (x3[0], y3[0], x3[1], y3[-1]), '입금계좌\n정보', 7, align='center')
    payment = case.get('payment_type', 'IRP 이전')
    irp = payment in ('IRP 이전', '분산입금')
    cash = payment in ('현금지급', '분산입금')
    _fit(draw, (x3[1], y3[0], x3[2], y3[1]), ('■' if irp else '□') + '  IRP 이전', 7)
    _fit(draw, (x3[1], y3[1], x3[2], y3[2]), ('■' if cash else '□') + '  현금지급(일시금)', 6.8)
    _fit(draw, (x3[2], y3[0], x3[3], y3[1]), '입금은행', 6.7, align='center')
    _fit(draw, (x3[2], y3[1], x3[3], y3[2]), '입금은행', 6.7, align='center')
    _fit(draw, (x3[3], y3[0], x3[4], y3[1]), case.get('payment_bank') if irp else '', 6.8, align='center')
    _fit(draw, (x3[3], y3[1], x3[4], y3[2]), case.get('payment_bank') if cash else '', 6.8, align='center')
    _fit(draw, (x3[4], y3[0], x3[5], y3[1]), 'IRP계좌번호', 6.5, align='center')
    _fit(draw, (x3[4], y3[1], x3[5], y3[2]), '입출금계좌번호', 6.2, align='center')
    _fit(draw, (x3[5], y3[0], x3[6], y3[1]), case.get('payment_account') if irp else '', 6.8, align='center')
    _fit(draw, (x3[5], y3[1], x3[6], y3[2]), case.get('payment_account') if cash else '', 6.8, align='center')
    _fit(draw, (44, 139, 552, 153), '※ 지급형태 「입출금계좌와 IRP에 분산입금」을 선택한 경우 IRP이전과 현금지급(일시금) 모두 기재하시기 바랍니다.', 5.6)

    # Section 4 title.
    draw.rectangle(tuple(round(v * SCALE) for v in (42, 165, 553, 184)), fill=(244, 244, 244))
    _fit(draw, (48, 165, 430, 184), '4. 추가입력정보  ※ 각 항목에 해당할 경우 반드시 기재', 9.5, True)

    x = [42.5, 89.9, 144.3, 307.5, 356.2, 412.4, 552.1]
    # Keep the middle-settlement account-number row compact and reserve a
    # clean gap below the delayed-payment consent for its explanatory notes.
    y = [187.0, 228.0, 250.0, 263.0, 285.0, 307.0, 326.0, 363.0, 407.0]
    _cell(draw, (x[0], y[0], x[-1], y[-1]), 'white', blue)
    # Pale label areas.
    for box in [(x[0], y[0], x[1], y[3]), (x[3], y[0], x[4], y[3]), (x[0], y[3], x[1], y[6]), (x[3], y[3], x[4], y[5]), (x[0], y[6], x[1], y[7]), (x[0], y[7], x[1], y[8])]:
        draw.rectangle(tuple(round(v * SCALE) for v in box), fill=pale)
    # Official merged-cell grid.
    _rule(draw, ((x[1], y[0]), (x[1], y[8])), blue)
    # 가운데 세로선은 추가입력·회사반환 계좌 영역까지만 사용합니다.
    # 근로자지급, 가입자부담금, 지연지급동의서의 병합 셀을 가르지 않습니다.
    _rule(draw, ((x[3], y[0]), (x[3], y[5])), blue)
    _rule(draw, ((x[4], y[3]), (x[4], y[5])), blue)
    _rule(draw, ((x[5], y[3]), (x[5], y[5])), blue)
    _rule(draw, ((x[1], y[1]), (x[3], y[1])), blue)
    _rule(draw, ((x[1], y[2]), (x[3], y[2])), blue)
    _rule(draw, ((x[0], y[3]), (x[-1], y[3])), blue)
    _rule(draw, ((x[4], y[4]), (x[-1], y[4])), blue)
    _rule(draw, ((x[0], y[5]), (x[-1], y[5])), blue)
    _rule(draw, ((x[0], y[6]), (x[-1], y[6])), blue)
    _rule(draw, ((x[0], y[7]), (x[-1], y[7])), blue)
    # Blue emphasis belongs only to the full reserve-return block.
    draw.rectangle(
        tuple(round(value * SCALE) for value in (x[0], y[3], x[-1], y[6])),
        outline=(0, 112, 192),
        width=max(2, round(1.5 * SCALE)),
    )
    # Left labels and values.
    _fit(draw, (x[0], y[0], x[1], y[3]), '중간정산\n특례적용', 6.8, True, 'center')
    _fit(draw, (x[1], y[0], x[3], y[1]), '□ 적용      ■ 미적용\n(중간정산 합산과세 신청 시 퇴직소득원천징수영수증 제출)', 5.5)
    _fit(draw, (x[1], y[1], x[2], y[2]), '입금은행', 6.2, align='center')
    _fit(draw, (x[1], y[2], x[2], y[3]), '계좌번호', 6.2, align='center')
    _fit(draw, (x[3], y[0], x[4], y[3]), '추가입력\n정보', 6.8, True, 'center')
    _fit(draw, (x[4], y[0], x[6], y[3]), '□ 당해년도 회사에서 지급받은 퇴직금 있음\n  금액: (                         원)\n\n□ 타 금융기관에서 지급받은 퇴직금 있음\n  금액: (                         원)', 5.5)

    _fit(draw, (x[0], y[3], x[1], y[6]), '적립금\n회사반환', 6.8, True, 'center')
    _fit(draw, (x[1], y[3], x[2], y[5]), '회사로 반환', 6.3, True, 'center')
    company_return = payment == '적립금회사반환'
    return_text = '□ 국민연금전환금  (                 원)\n□ 임원퇴직소득한도 초과 금액\n' + ('■' if company_return else '□') + ' 계속근로기간 1년 미만 퇴직자'
    _fit(draw, (x[2], y[3], x[3], y[5]), return_text, 5.7)
    _fit(draw, (x[3], y[3], x[4], y[5]), '회사반환\n계좌번호', 6.2, align='center')
    _fit(draw, (x[4], y[3], x[5], y[4]), '입금은행', 6.1, align='center')
    _fit(draw, (x[5], y[3], x[6], y[4]), case.get('payment_bank') if company_return else '', 6.5, align='center')
    _fit(draw, (x[4], y[4], x[5], y[5]), '계좌번호', 6.1, align='center')
    _fit(draw, (x[5], y[4], x[6], y[5]), case.get('payment_account') if company_return else '', 6.5, align='center')
    _fit(draw, (x[1], y[5], x[2], y[6]), '근로자 지급', 6.3, True, 'center')
    _fit(draw, (x[2], y[5], x[6], y[6]), '□ 계속근로기간 1년 미만 퇴직자 (퇴직자에게 적립금 지급)', 5.8)
    _fit(draw, (x[0], y[6], x[1], y[7]), '가입자\n부담금', 6.5, True, 'center')
    _fit(draw, (x[1] + 2, y[6] + 1, x[6] - 2, y[6] + 16), '□  없음', 5.5)
    _inline(draw, (x[1] + 2, y[6] + 15, x[6] - 2, y[7] - 1), [
        ('□  있음 ( 소득/세액공제  □ 신청   □ 미신청 )   ', 'black'),
        ('※ 미신청 체크시 ', (120, 120, 120)),
        ('『연금보험료 등 소득,세액공제확인서』', (0, 112, 192)),
        (' 필수 제출', (120, 120, 120)),
    ], 5.2)
    _fit(draw, (x[0], y[7], x[1], y[8]), '지연지급\n동의서', 6.5, True, 'center')
    _fit(draw, (x[1] + 2, y[7] + 1, x[6] - 2, y[7] + 21), '본인은 사용자(기업)와 합의하여 법정 지급기한(14일)을 초과하여 퇴직급여를 수령하는 것에 동의합니다.', 5.2)
    _fit(draw, (x[3], y[7] + 22, x[6] - 3, y[8] - 1), '가입자(퇴직자명)                         (서명)', 5.4, align='center')
    notes = (
        '주9) 중간정산 특례적용 적용시 세금환급이 발생 할 수 있으므로 근로자 입출금계좌번호 필수 기재\n'
        '        중간정산일자와 최종 퇴직시 입사기산일자는 연속되어야 하며, 퇴직소득원천징수영수증을 제출하지 않은 경우 합산과세 불가\n'
        '주10) 당해년도에 회사에서 지급받은 퇴직금 : ① 당해년도 퇴직연금 외 퇴직금제도에서 지급하는 퇴직금 혹은 명예퇴직금 등이 있는 경우\n'
        '         ② 당해년도 타회사에서 받은 퇴직금 및 동일회사에서 받은 중간정산금액 등이 있는 경우  ③ 혼합형 DB형 퇴직연금 지급이 있는 경우\n'
        '         신한은행 외 타금융기관에서 지급받은 퇴직금 : 회사가 퇴직연금사업자를 복수로 운용하고 있어 타금융기관에서 퇴직연금 지급이 있는 경우\n'
        '주11) 반환항목 체크 시 회사반환계좌번호 필수 기재\n'
        '      - 국민연금전환금 반환 : 국민연금전환금 원금 기재 (국민연금전환금에 대한 세금은 은행에서 원천징수)\n'
        '      - 계속 근로기간 1년 미만 퇴직자 적립금 ‘회사로 반환’ : 규약상 퇴직급여 수급조건이 ‘계속 근로기간 1년 이상 근로자에게 일시금 지급하는 경우’에 한함 ☞ 하단의 ‘필요시 추가서류’ 참조'
    )
    _fit(draw, (44, 414, 551, 500), notes, 4.1)


def _payment_delay_consent(page, source):
    """Fill the page-1 delayed-interest consent signer and official seal."""
    draw = ImageDraw.Draw(page)
    _fit(draw, (354, 721, 445, 741), source.get('name'), 7.2, True, 'center')
    seal = _transparent_seal(_image(source, 'seal'))
    _paste(page, seal, (467, 694, 518, 745))


def _date(value):
    text = str(value or '')
    parts = text.split('-')
    return f'{parts[0]}년 {int(parts[1])}월 {int(parts[2])}일' if len(parts) == 3 else text


def _birth(resident):
    digits = ''.join(ch for ch in str(resident or '') if ch.isdigit())
    if len(digits) < 6:
        return ''
    century = '19' if len(digits) < 7 or digits[6] in '1256' else '20'
    return f'{century}{digits[:2]}년 {int(digits[2:4])}월 {int(digits[4:6])}일'


def _pdf(pages, title):
    stream = BytesIO()
    pages[0].save(stream, format='PDF', save_all=True, append_images=pages[1:], resolution=DPI, quality=95, subsampling=0, title=title)
    data = stream.getvalue()
    if not data.startswith(b'%PDF-'):
        raise ValueError('PDF 문서를 생성하지 못했습니다.')
    return data


def registration(case, target):
    pages = _pages('registration')
    page = pages[0]
    _registration_grid(page)
    draw = ImageDraw.Draw(page)
    _fit(draw, (128, 256, 260, 274), case['employee_name'], 9)
    _fit(draw, (337, 256, 548, 274), case['resident_no'], 8.5)
    _fit(draw, (128, 277, 260, 296), case['phone'], 8.5)
    _fit(draw, (333, 277, 548, 296), case.get('email', ''), 8)
    _fit(draw, (128, 298, 548, 316), case.get('home_address', ''), 7.5)
    _fit(draw, (128, 317, 548, 336), target.get('address', ''), 7.5)
    _fit(draw, (137, 358, 273, 376), '■ 등록(신규)   □ 변경', 7.7)
    plan = target.get('plan', 'DC')
    _fit(draw, (406, 358, 535, 376), ('■ DB   □ DC   □ 기업형IRP' if plan == 'DB' else '□ DB   ■ DC   □ 기업형IRP' if plan == 'DC' else '□ DB   □ DC   ■ 기업형IRP'), 7)
    kind = case.get('employee_kind', '근로자')
    _fit(draw, (136, 378, 280, 397), ('■ 근로자   □ 임원   □ 촉탁근로자' if kind == '근로자' else '□ 근로자   ■ 임원   □ 촉탁근로자' if kind == '임원' else '□ 근로자   □ 임원   ■ 촉탁근로자'), 6.8)
    _fit(draw, (420, 378, 545, 397), ' / '.join(v for v in [case.get('department', ''), case.get('position', '')] if v), 7.5)
    _fit(draw, (128, 397, 315, 415), _date(case.get('move_date') or case.get('hire_date')), 8)
    _fit(draw, (420, 397, 545, 415), case.get('employee_no', ''), 8)
    _fit(draw, (418, 414, 545, 434), f"{int(case.get('standard_salary') or 0):,}원" if case.get('standard_salary') else '', 8, align='right')
    _fit(draw, (430, 596, 558, 619), _date(case['application_date']), 7.8, align='center')
    _paste(page, _image(target, 'nameplate'), (300, 618, 480, 660))
    _paste(page, _image(target, 'seal'), (495, 610, 548, 663))
    if len(pages) > 1:
        d = ImageDraw.Draw(pages[1])
        _fit(d, (175, 204, 260, 221), case['employee_name'], 7.5)
        _fit(d, (132, 223, 225, 239), case['resident_no'], 7)
        _fit(d, (145, 240, 225, 257), case['phone'], 7)
        _fit(d, (342, 222, 535, 239), case.get('email', ''), 7)
        _clear(pages[1], (411, 169, 548, 182))
        _fit(d, (411, 169, 548, 182), _date(case['application_date']), 7.2, align='center')
        _fit(d, (100, 738, 202, 760), case['employee_name'], 7.5, align='center')
    if len(pages) > 2:
        d = ImageDraw.Draw(pages[2])
        _fit(d, (98, 362, 202, 386), case['employee_name'], 7.5, align='center')
        _fit(d, (98, 609, 202, 635), case['employee_name'], 7.5, align='center')
    if len(pages) > 3:
        d = ImageDraw.Draw(pages[3])
        _clear(pages[3], (467, 166, 548, 180))
        _fit(d, (467, 166, 548, 180), _date(case['application_date']), 7.2, align='center')
        _fit(d, (124, 210, 280, 237), case['employee_name'], 8, align='center')
        _fit(d, (124, 238, 280, 263), case['phone'], 7.5, align='center')
    if len(pages) > 4:
        d = ImageDraw.Draw(pages[4])
        _fit(d, (98, 220, 202, 247), case['employee_name'], 7.5, align='center')
        _fit(d, (98, 523, 202, 551), case['employee_name'], 7.5, align='center')
    if len(pages) > 5:
        d = ImageDraw.Draw(pages[5])
        _fit(d, (487, 184, 500, 201), 'V', 9, True, 'center')
        _clear(pages[5], (220, 638, 355, 674))
        _fit(d, (220, 638, 355, 674), _date(case['application_date']), 9, align='center')
        _fit(d, (247, 680, 358, 708), case['employee_name'], 8, align='center')
        _fit(d, (466, 680, 545, 708), case['phone'], 7, align='center')
    return _pdf(pages, '가입자등록신청서')


def transfer(case, source, target):
    pages = _pages('transfer')
    page = pages[0]
    draw = ImageDraw.Draw(page)
    _fit(draw, (445, 143, 557, 160), _date(case['application_date']), 9, align='center')
    _fit(draw, (160, 202, 238, 225), source['name'], 10, align='center')
    _fit(draw, (398, 202, 478, 225), source['business_no'], 10.5, align='center')
    _fit(draw, (170, 232, 225, 253), case['employee_name'], 8, True, 'center')
    # Remove only the preprinted day suffix. Keep the gray label cell and all
    # rules intact, then draw the whole date at one consistent 9pt size.
    _clear(page, (475, 231, 500, 250))
    _fit(draw, (385, 231, 495, 253), _birth(case['resident_no']), 9, True, 'center')
    plan = source.get('plan', 'DC')
    _fit(draw, (90, 333, 295, 359), ('■ DB   □ DC   □ 기업형IRP' if plan == 'DB' else '□ DB   ■ DC   □ 기업형IRP' if plan == 'DC' else '□ DB   □ DC   ■ 기업형IRP'), 8.35)
    _fit(draw, (385, 338, 477, 360), source['pension_account'], 9, align='center')

    # Restore every rule in the plan/account row explicitly.
    grid = (135, 135, 135)
    for y in (333.5, 361.5):
        _rule(draw, ((35, y), (560, y)), grid, .55)
    for x in (35, 85, 297, 382, 560):
        _rule(draw, ((x, 333.5), (x, 361.5)), grid, .55)

    # Keep both official reason choices and populate the relationship transfer
    # with the existing and receiving company names.
    _clear(page, (278, 482, 557, 518))
    _fit(draw, (282, 483, 554, 501), '□ 합병 / 영업양수도 (합병/양수 회사명 :                         )', 8)
    _fit(draw, (282, 501, 554, 518), f"■ 관계사/계열사이전 (수관회사: {source['name']} → {target['name']})", 8)

    _fit(draw, (145, 684, 232, 706), target.get('operator') or target.get('bank'), 8.35)
    _fit(draw, (300, 684, 557, 706), target.get('bank'), 8.35)
    _fit(draw, (145, 707, 232, 729), target.get('asset_manager') or target.get('bank'), 8.35)
    _fit(draw, (275, 707, 450, 729), target.get('pension_account'), 8.35)
    _fit(draw, (490, 707, 557, 729), target.get('name'), 8.35)
    # Official 1.8cm seal with transparent paper and vivid red impression.
    _paste(page, _transparent_seal(_image(source, 'seal')), (216, 187, 267, 238))
    return _pdf(pages, '계약이전신청서')


def payment(case, source):
    pages = _pages('payment')
    page = pages[0]
    _payment_company_table(page, case, source)
    _payment_delay_consent(page, source)
    draw = ImageDraw.Draw(page)
    _fit(draw, (46, 314, 100, 339), case.get('hire_date'), 6.8, align='center')
    _fit(draw, (179, 314, 232, 339), case.get('retire_date'), 6.8, align='center')
    _fit(draw, (234, 314, 287, 339), case.get('application_date'), 6.8, align='center')
    worker = case.get('employee_kind', '근로자')
    _fit(draw, (340, 293, 548, 310), '■ 임원   □ 근로자' if worker == '임원' else '□ 임원   ■ 근로자', 7.5)
    reason = case.get('retire_reason', '자발적퇴직')
    choices = [('자발적퇴직', '자발적퇴직(중도)'), ('사망', '사망'), ('해외이주', '해외이주'), ('기타', '기타')]
    _fit(draw, (340, 344, 548, 379), '  '.join(('■ ' if reason == key else '□ ') + label for key, label in choices), 6.6)
    if len(pages) > 1:
        _payment_detail_tables(pages[1], case)
    return _pdf(pages, '퇴직급여 지급신청서')


def documents(case, companies):
    lookup = {item['id']: item for item in companies}
    result = {}
    if case['kind'] in ('신규', '이동'):
        target = lookup[case['target_company_id']]
        result['가입자등록신청서.pdf'] = registration(case, target)
    if case['kind'] == '이동':
        result['계약이전신청서.pdf'] = transfer(case, lookup[case['source_company_id']], lookup[case['target_company_id']])
    if case['kind'] == '퇴직':
        result['퇴직급여_지급신청서.pdf'] = payment(case, lookup[case['source_company_id']])
    return result


def bundle(case, companies):
    stream = BytesIO()
    with ZipFile(stream, 'w', ZIP_DEFLATED) as archive:
        for name, data in documents(case, companies).items():
            archive.writestr(case['employee_name'] + '_' + name, data)
    return stream.getvalue()


def first_page_png(case, companies):
    docs = documents(case, companies)
    if not docs:
        return b''
    # Preview the same filled artwork directly, avoiding browser PDF differences.
    if case['kind'] == '퇴직':
        pages = _pages('payment')
    elif case['kind'] == '이동':
        pages = _pages('registration')
    else:
        pages = _pages('registration')
    stream = BytesIO()
    pages[0].save(stream, format='PNG')
    return stream.getvalue()
