const assert = require('node:assert/strict');
const test = require('node:test');
const { findMoneySpans, maskAmounts, isOnlyMoney } = require('../assets/mint-privacy.js');

const count = (s) => findMoneySpans(s).length;

test('통화 기호가 붙은 금액은 가린다', () => {
  assert.equal(count('¥1,119,193'), 1);
  assert.equal(count('확정 ¥1,119,193'), 1);
  assert.equal(count('￥500'), 1);
  assert.equal(count('₩45,000'), 1);
  assert.equal(count('-¥3,000'), 1);
  assert.equal(count('¥0'), 1);
  assert.equal(count('¥1,837.5'), 1);
  assert.equal(maskAmounts('확정 ¥1,119,193'), '확정 ¥•,•••,•••');
});

test('엔·원·만 엔 같은 꼬리 단위 금액도 가린다', () => {
  assert.equal(count('5,000엔'), 1);
  assert.equal(count('1,234円'), 1);
  assert.equal(count('810원'), 1);
  assert.equal(count('110만 엔'), 1);
  assert.equal(count('68만'), 1);
  assert.equal(count('1.2억'), 1);
  assert.equal(maskAmounts('5,000엔'), '•,•••엔');
});

test('기호가 없어도 쉼표가 들어간 금액은 가린다', () => {
  assert.equal(count('1,043,116'), 1);
  assert.equal(count('20,000'), 1);
  assert.equal(maskAmounts('1,043,116'), '•,•••,•••');
});

test('건수·방 수·인원·비율·날짜·시각은 그대로 둔다', () => {
  ['설문 3,011건', '1,553건', '17방', '5명', '전환율 3.2%', '예약률 99.40%',
   '2026-12-13', '14:26', 'T-198', '누적 860/1,911건', '#0F9B7F'].forEach((s) => {
    assert.equal(count(s), 0, s);
    assert.equal(maskAmounts(s), s, s);
  });
});

test('조회수처럼 뒤에 개수 말이 붙는 축약 숫자는 금액이 아니다', () => {
  assert.equal(count('1,200만 조회'), 0);
  assert.equal(count('5만 건 출처'), 0);
});

test('청소 달력의 K·M 축약 금액도 가린다', () => {
  assert.equal(count('9K'), 1);
  assert.equal(count('9.5K'), 1);
  assert.equal(count('1.2M'), 1);
  assert.equal(count('1.35M'), 1);
  assert.equal(count('2.91M'), 1);
  assert.equal(count('확정 3.5M'), 1);
  assert.equal(count('예정 9K'), 1);
  assert.equal(maskAmounts('확 2.91M'), '확 •.••M');
  assert.equal(maskAmounts('확정 9K · 15방'), '확정 •K · 15방');
  /* 단어 중간(3Km·1.2MB)은 금액이 아니다 */
  assert.equal(count('3Km'), 0);
  assert.equal(count('1.2MB'), 0);
});

test('HTML 태그 안의 숫자는 건드리지 않는다', () => {
  assert.equal(maskAmounts('<b>12월</b> 확정 ¥1,000'), '<b>12월</b> 확정 ¥•,•••');
  assert.equal(maskAmounts('<span style="color:#0F9B7F">26/10</span>'), '<span style="color:#0F9B7F">26/10</span>');
});

test('칸 전체가 금액인지 판별한다', () => {
  assert.equal(isOnlyMoney('¥1,119,193'), true);
  assert.equal(isOnlyMoney('  ₩45,000 '), true);
  assert.equal(isOnlyMoney('목표 ¥1,000 · 83% 달성'), false);
  assert.equal(isOnlyMoney('설문 3,011건'), false);
});
