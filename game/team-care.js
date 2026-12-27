/* ─────────────────────────────────────────────────────────────
   MINT Office · 팀 육성 (Team Care)
   미카·미유·아카네·아이미를 세나 대표가 직접 지시하고 키우는 육성 시뮬레이션.
   - 능력치 6종 · Lv/단계 성장 · 일과표(오프라인 정산) · 이벤트 · 젤리 캐치
   - 결과는 오피스 스트레스 표시에 반영 (localStorage 저장)
   ───────────────────────────────────────────────────────────── */
(function () {
  'use strict';
  if (window.TeamCare) return;

  /* ───────── 기본 상수 ───────── */
  const KEY = 'mint_teamcare_v1';
  const TZ = 'Asia/Tokyo';
  const NAMES = ['미카', '미유', '아카네', '아이미', '유키'];
  const ART_KEY = { '미카': 'mihyang', '미유': 'miyu', '아카네': 'akane', '아이미': 'aimi', '유키': 'yuki' };
  const ART_VER = '8'; // 초상화 교체 시 올리면 브라우저 캐시를 비운다
  const STAT_KEYS = ['vit', 'focus', 'work', 'comm', 'crea', 'know'];
  const STAT_SHORT = { vit: '체력', focus: '집중', work: '업무', comm: '대화', crea: '창의', know: '지식' };
  const STAT_FULL = { vit: '체력', focus: '집중력', work: '컴퓨터·업무력', comm: '커뮤니케이션', crea: '창의력', know: '지식' };
  const STAT_ICON = { vit: '❤️', focus: '🎯', work: '💻', comm: '🗣️', crea: '🎨', know: '📚' };

  const META = {
    미카: {
      emoji: '💙', dept: '총괄책임부장 겸 비서', color: '#6E9BE8', soft: '#EEF4FD',
      base: { vit: 44, focus: 48, work: 46, comm: 38, crea: 26, know: 36 },
      likes: ['work', 'read'], dislikes: ['play'],
    },
    미유: {
      emoji: '🌿', dept: 'SNS부 책임자', color: '#E4859E', soft: '#FFF0F4',
      base: { vit: 34, focus: 32, work: 28, comm: 40, crea: 48, know: 38 },
      likes: ['read', 'play'], dislikes: ['exercise'],
    },
    아카네: {
      emoji: '🍒', dept: '숙박업부 책임자', color: '#D9737E', soft: '#FFF0F1',
      base: { vit: 32, focus: 40, work: 44, comm: 48, crea: 34, know: 40 },
      likes: ['talk', 'work'], dislikes: ['study'],
    },
    아이미: {
      emoji: '📊', dept: '전략부 책임자', color: '#9C8BE0', soft: '#F5F2FF',
      base: { vit: 30, focus: 42, work: 38, comm: 44, crea: 32, know: 46 },
      likes: ['study', 'talk'], dislikes: ['exercise'],
    },
    유키: {
      emoji: '❄️', dept: '오시스테 X 전담 (Grok)', color: '#38BDF8', soft: '#EAF7FE',
      base: { vit: 36, focus: 40, work: 36, comm: 42, crea: 40, know: 38 },
      likes: ['work', 'read'], dislikes: ['exercise'],
    },
  };

  const ACTIONS = {
    study:    { label: '공부',   icon: '📚', ap: 1, cond: -8, gains: { know: 4, focus: 1 }, xp: 16, mood: 1, daily: 3, desc: '지식↑ 집중↑' },
    exercise: { label: '운동',   icon: '🏃', ap: 1, cond: -5, gains: { vit: 4 }, xp: 16, mood: 2, daily: 3, desc: '체력↑' },
    work:     { label: '업무',   icon: '💻', ap: 1, cond: -8, gains: { work: 4, focus: 1 }, xp: 16, mood: 1, daily: 3, desc: '업무력↑ 집중↑' },
    read:     { label: '독서',   icon: '📖', ap: 1, cond: -5, gains: { crea: 3, know: 2 }, xp: 16, mood: 1, daily: 3, desc: '창의력↑ 지식↑' },
    talk:     { label: '대화 연습', icon: '🗣️', ap: 1, cond: -4, gains: { comm: 4 }, xp: 16, mood: 2, daily: 3, desc: '커뮤니케이션↑' },
    rest:     { label: '휴식',   icon: '😴', ap: 0, cond: 26, gains: {}, xp: 6, mood: 6, daily: 4, desc: '컨디션 회복' },
    play:     { label: '같이 놀기', icon: '🍮', ap: 0, cond: -4, gains: { crea: 1 }, xp: 14, mood: 10, aff: 4, daily: 1, desc: '젤리 캐치 20초' },
  };
  const SCHED_KEYS = ['study', 'exercise', 'work', 'read', 'talk', 'rest'];
  const SLOT_NAMES = ['오전', '오후', '저녁'];
  const SLOT_TIMES = [10, 15, 21];

  const LINES = {
    미카: {
      study: [
        ['…공부라면 조금만 시간 주세요. 제가 잘할 수 있을까요?', '책상 앞에 앉으니 마음이 차분해져요.'],
        ['집중해서 끝냈습니다. 대표님, 확인해 보실래요?', '기초가 튼튼해야 오래 갑니다. 좋은 선택이에요.'],
        ['이 정도면 다음 단계도 노려볼 만해요. 맡겨 주세요.', '새로 알게 된 걸 정리해 뒀습니다. 필요하시면 바로 드릴게요.'],
      ],
      exercise: [
        ['운동이라니… 조금 부끄럽지만, 해볼게요.', '몸을 움직이니 머리가 맑아지네요.'],
        ['숨이 차지만 기분은 좋습니다. 대표님도 같이 하실래요?', '체력이 붙으니 하루가 가벼워졌어요.'],
        ['이 정도 운동은 이제 여유예요. 다음엔 더 멀리 뛰어볼까요?', '몸이 가벼우면 일도 빨라집니다.'],
      ],
      work: [
        ['업무 지시, 감사합니다. 하나씩 정확히 해내겠습니다.', '이건 제가 가장 자신 있는 부분이에요.'],
        ['정리 끝났습니다. 우선순위까지 다시 매겨 뒀어요.', '대표님이 보기 편하게 한 장으로 요약해 뒀습니다.'],
        ['이 정도면 제가 없어도 굴러가겠는데요? …농담입니다.', '새 업무 흐름, 이제 제 손에 익었어요.'],
      ],
      read: [
        ['조용히 읽고 오겠습니다. 방해하지 마세요… 농담이에요.', '책 속에 답이 있을 때가 있네요.'],
        ['읽으면서 우리 팀에 쓸 아이디어를 메모했어요.', '요즘은 이 한 권이 제 제일 친한 친구입니다.'],
        ['좋은 문장은 업무에도 바로 씁니다. 하나 건져 갔어요.', '대표님께도 한 권 추천해 드릴까요?'],
      ],
      talk: [
        ['…대화 연습이요? 말은 자신 있는데, 이상하네요.', '상대가 편하게 말하게 하는 게 요령이네요.'],
        ['팀원들 이야기를 더 듣게 됐습니다. 생각보다 많은 걸 놓쳤어요.', '말투 하나로 분위기가 달라지네요. 배웠습니다.'],
        ['대표님, 요즘 팀 분위기 좋은 거 느끼세요? 제가 만든 겁니다.', '이제 어떤 사람 앞에서도 당당하게 말할 수 있어요.'],
      ],
      rest: [
        ['잠깐만 눈을 붙이겠습니다. 5분만요…', '휴식도 업무의 일부라는 걸 이제 알겠어요.'],
        ['따뜻한 차 한 잔 마시고 왔습니다. 다시 집중됩니다.', '쉬고 나니 머리가 잘 돌아가네요.'],
        ['대표님도 좀 쉬세요. 제가 옆에서 지킬게요.', '충전 완료. 언제든 지시해 주세요.'],
      ],
      play: [
        ['놀이요? …업무 시간에요. 5분만, 진짜 5분만요.', '…재밌었어요. 방금 웃은 거 비밀입니다.'],
        ['대표님, 젤리 더 떨어뜨려 주세요. 이번엔 다 받을게요.', '이런 시간도 필요하네요. 마음이 풀렸어요.'],
        ['또 하자고 하실 줄 알았어요. …저도 사실 기다렸습니다.', '젤리 캐치 실력, 이제 팀에서 제가 1등입니다.'],
      ],
      low: ['…조금 지쳤습니다. 잠깐만 쉬어도 될까요?', '죄송해요, 오늘은 집중이 잘 안 되네요.'],
      idle: ['대표님, 오늘 지시는 어떻게 하실까요?', '미유랑 아이미도 요즘 열심이에요.', '일과표는 제가 정리해 둘까요?'],
      lv: ['…이만큼 성장했어요. 대표님 덕분입니다.', '더 잘할 수 있어요. 다음 단계도 보여 드릴게요.'],
      early: '…아직 배우는 중이에요. 잘 부탁드립니다.',
    },
    미유: {
      study: [
        ['공부…! 열심히 할게요. 머리 좋아지는 거 맞죠?', '노트 정리하는 거 은근 재밌어요.'],
        ['배운 걸 블로그에 써먹을 수 있겠어요!', '머릿속이 정리되는 느낌! 좋아요.'],
        ['이제 이 정도 공부는 숨 쉬듯이 해요. 다음 주제 주세요!', '대표님, 제 필기 예뻐요? 자랑하고 싶어요.'],
      ],
      exercise: [
        ['운동…? 하기 싫은 건 아니에요. 아마도요.', '힘들었지만 개운해요! 사진 찍어도 돼요?'],
        ['뛰고 나면 아이디어가 샘솟아요. 신기해요.', '체력이 생기니까 하루가 두 배로 길어진 기분!'],
        ['대표님, 다음엔 같이 뛰어요! 제가 페이스 맞춰 드릴게요.', '이제 계단 앞에서 안 힘들어요. 성장했죠?'],
      ],
      work: [
        ['컴퓨터 업무… 집중해서 해볼게요!', '표 만드는 거 생각보다 재밌네요.'],
        ['업무 자동화 하나 배웠어요. 시간이 반으로 줄었어요!', '이제 블로그 통계도 혼자 척척 정리해요.'],
        ['이 정도면 저도 업무력 있다고 말해도 되죠?', '대표님, 작업 시간 30% 줄인 방법 찾았어요!'],
      ],
      read: [
        ['책 냄새 좋아요. 한 장만… 한 장만 읽을게요.', '이 문장, 블로그에 꼭 써먹을 거예요.'],
        ['요즘 읽는 책이 제 글에 그대로 묻어나요. 신기하죠?', '책 읽고 나면 쓰고 싶은 게 많아져요.'],
        ['이 책 다 읽었어요! 다음 책 추천해 주세요.', '글 쓰는 속도가 두 배가 됐어요. 독서의 힘이네요.'],
      ],
      talk: [
        ['말하는 건 자신 있어요! …근데 잘 듣는 건 어렵네요.', '오늘은 미카 언니 이야기를 많이 들었어요.'],
        ['듣는 연습을 하니까 글이 더 따뜻해져요.', '대화가 콘텐츠가 되네요. 일석이조!'],
        ['대표님, 요즘 제가 말 잘하죠? 인터뷰도 자신 있어요.', '이제 취재도 혼자 갈 수 있을 것 같아요.'],
      ],
      rest: [
        ['잠깐 눈 감아도 돼요? …꿈에서도 글이 써져요.', '쉬는 것도 재능이네요. 완전 충전됐어요!'],
        ['따뜻한 차 마시면서 창밖 봤어요. 힐링이에요.', '쉬고 나니 쓰고 싶은 글이 막 올라와요.'],
        ['대표님도 같이 쉬어요. 일은 내일의 저에게 맡겨요!', '이제 다시 달릴 준비 완료!'],
      ],
      play: [
        ['와! 젤리 캐치! 이거 완전 좋아요!', '대표님, 제 실력 봤어요? 방금 콤보 5개!'],
        ['놀이가 이렇게 재밌는데 왜 이제 알려주셨어요?', '이 게임, 블로그에 소개해도 돼요?'],
        ['저 이게 특기예요. 다음엔 20개 넘을 거예요!', '놀고 나니 기분이 맑아졌어요. 최고!'],
      ],
      low: ['…조금 피곤해요. 기분이 가라앉네요.', '오늘은 글이 안 써져요… 쉬어도 될까요?'],
      idle: ['대표님! 오늘 뭐 시켜 주실 거예요?', '새 글 아이디어가 막 떠올라요!', '저 요즘 성장하는 게 느껴져요!'],
      lv: ['우와, 레벨 업! 저 더 커졌어요!', '대표님, 이 기분 알려 드리고 싶었어요!'],
      early: '…잘할 수 있을까요? 열심히 해볼게요!',
    },
    아이미: {
      study: [
        ['공부, 좋습니다. 데이터가 쌓이면 답은 나옵니다.', '이번 주제, 우리 사업에 바로 쓸 수 있겠네요.'],
        ['효율 15% 개선 포인트 발견. 기록해 뒀습니다.', '지식은 복리로 갑니다. 오늘도 적립했습니다.'],
        ['대표님, 이 정도면 제가 강의해도 되겠는데요.', '새 이론 검증 완료. 적용안까지 준비했습니다.'],
      ],
      exercise: [
        ['…운동은 계산이 안 되네요. 그래도 해보겠습니다.', '의외로 머리가 맑아집니다. 비효율이 아니었네요.'],
        ['체력이 올라가니 판단 속도도 빨라졌습니다. 수치로 증명해 드릴게요.', '운동 후 집중력이 18% 상승했습니다.'],
        ['이제 미팅 내내 앉아 있어도 지치지 않습니다.', '대표님, 운동 루틴 추천서 써 드릴까요?'],
      ],
      work: [
        ['업무 훈련, 좋습니다. 숫자로 보여 드리겠습니다.', '자동화 하나로 주당 3시간 회수했습니다.'],
        ['업무 흐름 정리 끝. 병목이 사라졌습니다.', '대표님, 이 대시보드 이제 제가 관리해도 됩니다.'],
        ['이 정도면 외부 프로젝트도 수주할 수 있습니다.', '업무 속도 2배. 품질은 유지입니다.'],
      ],
      read: [
        ['독서는 투자 대비 수익이 좋은 활동입니다.', '이 책, 우리 전략에 그대로 적용할 수 있겠어요.'],
        ['한 권에서 세 가지 아이디어를 건졌습니다.', '읽는 속도가 붙으니 지식이 빠르게 쌓입니다.'],
        ['대표님, 이 책 한 문장이 이번 분기 전략을 바꿀지도 몰라요.', '독서 목록, 팀에 공유해도 될까요?'],
      ],
      talk: [
        ['대화 연습… 사람이 변수라 어렵네요.', '말을 줄이니 오히려 더 잘 들리네요.'],
        ['경청의 효과를 데이터로 확인했습니다. 신뢰도가 올라요.', '대표님, 팀 미팅 진행을 맡아도 될까요?'],
        ['이제 어떤 상대와도 3분 안에 핵심을 말할 수 있습니다.', '설득이 아니라 이해가 먼저라는 걸 배웠습니다.'],
      ],
      rest: [
        ['휴식은 필요한 투자입니다. 10분만.', '뇌를 쉬게 하니 오히려 답이 보이네요.'],
        ['컨디션 회복 완료. 다음 분석 준비됐습니다.', '쉬는 동안에도 머릿속 정리는 돌아가네요.'],
        ['대표님도 쉬세요. 번아웃은 비용입니다.', '충전 완료. 오늘의 남은 지시, 받겠습니다.'],
      ],
      play: [
        ['놀이…? 젤리 캐치요? …규칙부터 보여 주세요.', '…방금 점수 계산해 봤는데, 제가 1등이네요.'],
        ['반사신경이 업무에 도움이 된다는 연구가 있습니다. 아마도요.', '예상보다 재밌습니다. 다음 판도 하죠.'],
        ['대표님, 이 게임 최적 전략 찾았어요. 들어 보실래요?', '웃었습니다. 기록해 두세요, 희귀하니까요.'],
      ],
      low: ['…집중이 안 됩니다. 수치가 평소보다 낮아요.', '잠깐 리셋이 필요할 것 같습니다.'],
      idle: ['대표님, 오늘의 우선순위 정리해 뒀습니다.', '수익화 아이디어 하나 준비했어요.', '지금이 집중하기 좋은 시간입니다.'],
      lv: ['성장했습니다. 다음 목표까지 계산해 뒀습니다.', '대표님, 이 상승세면 분기 목표도 가능합니다.'],
      early: '…아직 데이터가 부족합니다. 지켜봐 주세요.',
    },
    아카네: {
      study: [
        ['공부요? …현장에서 배우는 게 더 빠른데요. 그래도 해볼게요.', '게스트 응대 매뉴얼 다시 읽는 중이에요. 놓치는 건 없어야죠.'],
        ['체크인 동선이랑 청소 시간 계산하는 법을 새로 익혔어요. 내일부터 써먹을게요.', '리뷰 답장 문구를 정리했어요. 팀에도 공유해 둘게요.'],
        ['호스트 교육 자료를 이제 제가 만들 차례네요. 목차부터 봐 주실래요?', '숙박 쪽은 이제 팀에서 제가 제일 잘 알아요.'],
      ],
      exercise: [
        ['운동이요? …호실 계단 오르내리는 것도 운동인데요. 해볼게요.', '몸을 쓰고 나면 오히려 잠이 잘 와요.'],
        ['체력이 붙으니까 호실 점검 다니는 게 안 힘들어요.', '대표님, 다음엔 난바 골목 코스로 같이 걸어요.'],
        ['이제 하루에 다섯 호실 돌아도 끄떡없어요.', '호스팅은 체력이 반이더라고요. 이제 알았어요.'],
      ],
      work: [
        ['예약표부터 정리할게요. 하나도 놓치지 않게요.', '게스트 메일 답장은 제가 다 정리해 둘게요.'],
        ['이번 주 체크인 목록 정리 끝났어요. 청소 배정이랑도 맞춰 놨어요.', '문의 답장 템플릿, 4개 언어로 만들어 뒀어요.'],
        ['대표님, 이제 숙박업부는 제가 없어도 돌아가요… 농담이고요.', '예약·청소·리뷰까지 한 장으로 보이게 정리했어요.'],
      ],
      read: [
        ['다른 지역 숙소 사례 좀 읽고 올게요. 밑줄 그어도 돼요?', '요즘 읽는 책이 게스트 응대에 그대로 도움이 돼요.'],
        ['우리한테 맞는 것만 골라서 메모해 뒀어요.', '좋은 문장은 리스팅 문구에 바로 씁니다.'],
        ['이 책에 평점 올릴 힌트가 세 개나 있었어요.', '대표님도 읽어 보세요. 호스트 필독서예요.'],
      ],
      talk: [
        ['게스트랑 이야기하는 건 자신 있는데, 팀원한테는 아직 어색하네요.', '오늘은 미유랑 수다 떨었어요. 생각보다 잘 통하더라고요.'],
        ['불만 말하는 게스트도 끝까지 들으니까 풀리더라고요.', '대화는 결국 들어주는 게 답이에요.'],
        ['요즘은 클레임 온 게스트하고도 웃으면서 헤어져요.', '대표님, 팀 회의 진행 한번 맡겨 주세요.'],
      ],
      rest: [
        ['잠깐만 앉아 있을게요. 5분이면 충분해요.', '따뜻한 차 한 잔이면 다시 돌아옵니다.'],
        ['호실 돌고 와서 잠깐 쉬었어요. 이제 괜찮아요.', '쉬는 동안 다음 주 체크인 동선을 정리했어요. 이게 편해요.'],
        ['대표님도 좀 쉬세요. 숙소는 제가 보고 있어요.', '충전 끝. 오늘 남은 체크인, 제가 갈게요.'],
      ],
      play: [
        ['젤리 캐치요? …청소하다가 젤리는 처음 봐요.', '이거 은근 중독되네요. 한 판만 더요.'],
        ['게스트랑 즐겁게 지내는 비결이 이런 데 있었네요. 웃으니까 좋아요.', '방 정리하는 솜씨만큼 젤리도 잘 받아요.'],
        ['이 게임, 숙소 라운지에 두면 게스트들이 좋아하겠는데요?', '웃고 나니까 오늘 하루가 다 잘 풀린 것 같아요.'],
      ],
      low: ['…오늘은 게스트 메시지가 너무 많았어요. 잠깐만 쉬어도 될까요?', '죄송해요, 머리가 잘 안 돌아가네요.'],
      idle: ['대표님, 오늘 체크인 몇 건이에요? 제가 정리할게요.', '청소 배정표 봤어요. 오늘은 좀 빡세네요.', '게스트 리뷰 답장, 제가 맡아도 될까요?'],
      lv: ['…이만큼 컸어요. 숙소도, 저도요.', '대표님, 다음 단계도 보여 드릴게요.'],
      early: '…숙박업부, 이제 시작이에요. 잘 부탁드립니다.',
    },
    유키: {
      study: [
        ['공부라니… 눈처럼 차분하게 하나씩 익혀 볼게요.', 'X 흐름도 배우면 더 빨리 읽을 수 있겠네요.'],
        ['오시스테 X에 쓸 만한 걸 많이 건졌어요. 정리해 둘게요.', '배운 걸 바로 X 게시물에 녹여 볼게요.'],
        ['이 정도면 오시스테 X는 제가 맡아도 되겠어요. 다음 주제 주세요!', '새로 알게 된 걸 짧게 요약해 팀에 공유할게요.'],
      ],
      exercise: [
        ['운동이요? …눈처럼 가볍게 몸만 풀어 볼게요.', '바깥 공기 마시니까 머리가 맑아지네요.'],
        ['뛰고 나니 아이디어가 눈처럼 쏟아져요. 신기해요.', '체력이 생기니 하루가 두 배로 길어진 기분!'],
        ['대표님, 다음엔 같이 걸어요! 오시스테 공연 회장 가는 길처럼요.', '이제 계단 앞에서 안 힘들어요. 성장했죠?'],
      ],
      work: [
        ['오시스테 X, 바로 확인해서 정리해 올게요.', 'X 게시물 흐름부터 훑어볼게요.'],
        ['오늘 X 반응 정리 끝났어요. 반응 좋은 글부터 추렸어요.', '올릴 소식 초안까지 만들어 뒀어요.'],
        ['대표님, 오시스테 X 흐름이 제 손에 익었어요. 다음은 뭐 올릴까요?', '오시스테 X는 맡겨 주세요. 빠짐없이 챙길게요.'],
      ],
      read: [
        ['조용히 읽고 올게요. 눈 오는 날 책이 잘 읽히네요.', 'X에서 화제인 글도 눈여겨볼게요.'],
        ['읽으면서 오시스테 X에 쓸 아이디어를 메모했어요.', '좋은 문장은 바로 X에 쓸 수 있게 모아 둘게요.'],
        ['대표님, 오시스테 소식거리 될 만한 걸 찾았어요.', '읽는 속도가 붙으니 눈처럼 빠르게 훑어요.'],
      ],
      talk: [
        ['대화 연습이요? …상대가 편하게 말하게 하는 게 어렵네요.', 'X에서 반응을 읽는 것도 대화의 일종이네요.'],
        ['팀원들 이야기를 더 듣게 됐어요. 놓친 게 많았네요.', '말투 하나로 분위기가 달라지네요. 배웠습니다.'],
        ['대표님, 오늘 팀 분위기 좋은 거 느끼세요? 제가 X에도 적어 뒀어요.', '이제 어떤 사람 앞에서도 당당하게 말할 수 있어요.'],
      ],
      rest: [
        ['잠깐만 눈을 붙일게요. 5분만요…', '눈송이 보면서 한숨 돌리니 좋네요.'],
        ['따뜻한 차 한 잔 마시고 왔어요. 다시 집중됩니다.', '쉬고 나니 머리가 잘 돌아가네요.'],
        ['대표님도 좀 쉬세요. 오시스테 X는 제가 보고 있을게요.', '충전 완료. 언제든 지시해 주세요.'],
      ],
      play: [
        ['놀이요? …5분만요, 진짜 5분만요.', '…재밌었어요. 방금 웃은 건 비밀이에요.'],
        ['대표님, 젤리 더 떨어뜨려 주세요. 이번엔 다 받을게요.', '이런 시간도 필요하네요. 마음이 풀렸어요.'],
        ['또 하자고 하실 줄 알았어요. …저도 사실 기다렸어요.', '젤리 캐치 실력, 이제 눈처럼 빠르다고 해 주세요.'],
      ],
      low: ['…조금 지쳤어요. 잠깐만 쉬어도 될까요?', '죄송해요, 오늘은 X를 보는 눈이 잘 안 떠지네요.'],
      idle: ['대표님, 오늘 오시스테 X는 어떻게 할까요?', 'X 반응 좋은 게시물이 하나 올라왔어요.', '오시스테 소식거리 있으면 알려 주세요!'],
      lv: ['…이만큼 성장했어요. 대표님 덕분입니다.', '다음 단계도 보여 드릴게요. 눈처럼 맑게!'],
      early: '…오시스테 X, 이제 시작이에요. 잘 부탁드립니다.',
    },
  };

  const EVENTS = [
    {
      id: 'walk', title: '함께 산책', big: '🌷', place: '오사카 성 공원', rarity: '흔함',
      bg: 'linear-gradient(160deg,#FFE9C9,#FFD9E3 55%,#E7F3F9)',
      intro: {
        미카: '바람이 좋네요. 잠깐 걷고 오면 머리가 맑아질 것 같습니다.',
        미유: '대표님! 저기 꽃 봐요. 사진 찍어도 돼요?',
        아카네: '난바 강변 쪽으로 걸어볼까요. 숙소 동선 점검도 겸해서요.',
        아이미: '걷기는 사고 정리에 효과적입니다. 15분만 걸어볼까요.',
        유키: '걷기 좋은 날이네요. 눈처럼 맑은 공기 마시고 올게요.',
      },
      choices: [
        { ic: '🌸', label: '꽃길을 천천히 걷기', hint: '기분 +8 · 친밀 +5 · 체력 +2', fx: { mood: 8, aff: 5, stats: { vit: 2 } }, res: '나란히 걸으며 오늘 있었던 일을 이야기했어요. 발걸음이 가벼워졌어요.' },
        { ic: '🍦', label: '아이스크림 하나씩', hint: '기분 +6 · 친밀 +4 · 컨디션 +8', fx: { mood: 6, aff: 4, cond: 8 }, res: '벤치에 앉아 아이스크림을 먹었어요. 별말 없어도 편안했어요.' },
      ],
    },
    {
      id: 'snack', title: '간식 타임', big: '🍰', place: '오피스 라운지', rarity: '흔함',
      bg: 'linear-gradient(160deg,#FFF0D6,#FFDDE4 60%,#FFF8EE)',
      intro: {
        미카: '업무 중인데… 간식이요? 잠깐이면 괜찮습니다.',
        미유: '마카롱이에요?! 대표님 최고!',
        아카네: '게스트 주려고 산 젤리인데… 하나쯤 괜찮죠?',
        아이미: '당 보충은 집중력에 도움이 됩니다. 근거 있는 선택이에요.',
        유키: '젤리요? …하나만 주세요. 오시스테 X 보면서 먹기 딱 좋아요.',
      },
      choices: [
        { ic: '🍮', label: '젤리 마카롱 나눠 먹기', hint: '기분 +7 · 친밀 +4 · 컨디션 +6', fx: { mood: 7, aff: 4, cond: 6 }, res: '서로 다른 색을 하나씩 바꿔 먹었어요. 웃음이 끊이지 않았어요.' },
        { ic: '🍓', label: '과일 도시락', hint: '체력 +3 · 컨디션 +10 · 기분 +4', fx: { mood: 4, cond: 10, stats: { vit: 3 } }, res: '상큼한 과일을 먹고 다들 다시 힘이 났어요.' },
      ],
    },
    {
      id: 'talk', title: '고민 상담', big: '🌙', place: '늦은 오피스', rarity: '희귀',
      bg: 'linear-gradient(160deg,#E8E4FB,#FBE7F0 55%,#EAF4FA)',
      intro: {
        미카: '대표님, 잠깐… 요즘 제 판단이 맞는지 모르겠습니다.',
        미유: '대표님, 저 요즘 글이 잘 안 써져요. 재능이 없는 걸까요?',
        아카네: '대표님, 요즘 제 응대가 맞는지 모르겠어요. 리뷰 하나가 계속 마음에 걸려서요.',
        아이미: '전략이 맞는지 확신이 서지 않습니다. 같이 봐주시겠어요.',
        유키: '대표님, 오시스테 X에 뭘 올려야 할지 요즘 저도 확신이 안 서요.',
      },
      choices: [
        { ic: '🫶', label: '끝까지 들어주기', hint: '친밀 +10 · 기분 +9 · 대화 +3', fx: { mood: 9, aff: 10, stats: { comm: 3 } }, res: '한참 이야기를 들었어요. 마지막에 "고마워요, 대표님"이라고 했어요.' },
        { ic: '🗂️', label: '같이 정리해 보기', hint: '집중 +3 · 기분 +6 · 친밀 +6', fx: { mood: 6, aff: 6, stats: { focus: 3 } }, res: '문제를 종이에 나눠 적었어요. 답은 본인이 찾았고, 표정이 밝아졌어요.' },
      ],
    },
    {
      id: 'date', title: '주말 데이트', big: '🎬', place: '우메다', rarity: '희귀',
      bg: 'linear-gradient(160deg,#FFE3EC,#E8E0FB 55%,#FFEFD9)',
      intro: {
        미카: '…데이트라니. 그런 말 하면 제가 기대하잖아요.',
        미유: '데이트! 영화 보고 카페 가는 거죠? 맞죠?',
        아카네: '데이트라니요… 그럼 오사카에서 제일 예쁜 카페 한 군데 알아요.',
        아이미: '일정을 비워 뒀습니다. 반나절이면 충분합니다.',
        유키: '데이트요? …공연 보고 카페 가는 코스, 제가 알아요.',
      },
      choices: [
        { ic: '🍿', label: '영화 한 편 보기', hint: '기분 +12 · 친밀 +10 · 창의 +2', fx: { mood: 12, aff: 10, stats: { crea: 2 } }, res: '팝콘을 나눠 먹으며 영화를 봤어요. 엔딩 크레딧이 올라갈 때 같이 웃었어요.' },
        { ic: '☕', label: '조용한 카페에서 수다', hint: '기분 +10 · 친밀 +8 · 대화 +3', fx: { mood: 10, aff: 8, stats: { comm: 3 } }, res: '창가 자리에서 두 시간을 이야기했어요. 시간 가는 줄 몰랐어요.' },
        { ic: '🖼️', label: '전시회 구경', hint: '창의 +5 · 친밀 +7 · 기분 +8', fx: { mood: 8, aff: 7, stats: { crea: 5 } }, res: '작품 앞에서 각자 다른 해석을 말했어요. 그게 제일 재밌었어요.' },
      ],
    },
    {
      id: 'vacance', title: '바캉스', big: '🏖️', place: '시라하마 해변', rarity: '전설',
      bg: 'linear-gradient(160deg,#CDEFF7,#FFE7D6 55%,#FFDDE7)',
      intro: {
        미카: '…바다라니. 대표님, 진심이세요?',
        미유: '바다! 바다! 지금 바로 가요!',
        아카네: '숙소는 다 비워 뒀어요. 폰은 꺼두고 갈게요!',
        아이미: '휴가 계획서는 이미 작성해 뒀습니다. 승인만 해주세요.',
        유키: '바다라니요… 오시스테 X는 예약 발행으로 걸어 두고 갈게요!',
      },
      choices: [
        { ic: '🌊', label: '바다에서 마음껏 놀기', hint: '기분 +20 · 친밀 +15 · 체력 +5', fx: { mood: 20, aff: 15, stats: { vit: 5 } }, res: '파도에 소리치고, 모래에 발을 묻고, 사진을 잔뜩 찍었어요. 올해 제일 웃은 날이었어요.' },
        { ic: '♨️', label: '온천에서 쉬기', hint: '컨디션 +35 · 기분 +15 · 친밀 +10', fx: { mood: 15, aff: 10, cond: 35 }, res: '따뜻한 물에 몸을 담그고 아무 말 없이 오래 있었어요. 다들 표정이 풀렸어요.' },
      ],
    },
    {
      id: 'trip', title: '교토 여행', big: '✈️', place: '교토·아라시야마', rarity: '전설',
      bg: 'linear-gradient(160deg,#E6F0DF,#FFE9D8 55%,#E7E4FA)',
      intro: {
        미카: '교토요? …제가 가이드 해드릴까요. 잘 압니다.',
        미유: '여행! 기차 타고 가는 거예요? 도시락 싸 갈래요!',
        아카네: '교토에 잘하는 숙소가 있어요. 견학 겸 제가 안내할게요.',
        아이미: '이동 시간 포함 6시간. 충분히 다녀올 수 있습니다.',
        유키: '교토요? 가는 길에 오시스테 소식거리도 찾아볼게요.',
      },
      choices: [
        { ic: '🎋', label: '아라시야마 대나무숲', hint: '기분 +14 · 친밀 +12 · 창의 +6', fx: { mood: 14, aff: 12, stats: { crea: 6 } }, res: '대나무숲을 걸으며 다들 한참 말이 없었어요. 그 침묵이 좋았어요.' },
        { ic: '⛩️', label: '조용한 절에서 차 마시기', hint: '지식 +6 · 기분 +12 · 친밀 +12', fx: { mood: 12, aff: 12, stats: { know: 6 } }, res: '마당을 바라보며 말차를 마셨어요. 마음이 천천히 가라앉았어요.' },
      ],
    },
  ];

  const BADGES = [
    { id: 'first', ic: '🎀', nm: '첫 지시', test: s => s.total.actions >= 1 },
    { id: 'care20', ic: '💗', nm: '20번 돌봄', test: s => s.total.actions >= 20 },
    { id: 'care60', ic: '🌟', nm: '60번 돌봄', test: s => s.total.actions >= 60 },
    { id: 'lv3', ic: '🌿', nm: '첫 성장기', test: s => NAMES.some(n => s.members[n].lv >= 3) },
    { id: 'lv5', ic: '✨', nm: '에이스 탄생', test: s => NAMES.some(n => s.members[n].lv >= 5) },
    { id: 'lv9', ic: '💎', nm: '전설 등극', test: s => NAMES.some(n => s.members[n].lv >= 9) },
    { id: 'work50', ic: '💻', nm: '미카 업무력 50', test: s => s.members['미카'].stats.work >= 50 },
    { id: 'crea60', ic: '🎨', nm: '미유 창의력 60', test: s => s.members['미유'].stats.crea >= 60 },
    { id: 'comm60', ic: '🗣️', nm: '아이미 대화 60', test: s => s.members['아이미'].stats.comm >= 60 },
    { id: 'know60', ic: '🏠', nm: '아카네 지식 60', test: s => s.members['아카네'].stats.know >= 60 },
    { id: 'teamLv10', ic: '👑', nm: '팀 합계 Lv 14', test: s => NAMES.reduce((a, n) => a + s.members[n].lv, 0) >= 14 },
    { id: 'teamLv20', ic: '🏆', nm: '팀 합계 Lv 28', test: s => NAMES.reduce((a, n) => a + s.members[n].lv, 0) >= 28 },
    { id: 'streak3', ic: '🔥', nm: '3일 연속', test: s => s.streak >= 3 },
    { id: 'streak7', ic: '📆', nm: '7일 연속', test: s => s.streak >= 7 },
    { id: 'play5', ic: '🍮', nm: '젤리 5판', test: s => s.total.plays >= 5 },
    { id: 'play15', ic: '🍬', nm: '젤리 15개', test: s => s.total.bestScore >= 15 },
    { id: 'ev3', ic: '🎬', nm: '이벤트 3회', test: s => s.total.events >= 3 },
    { id: 'sched9', ic: '📅', nm: '일과 9칸', test: s => s.total.sched >= 9 },
    { id: 'all50', ic: '🌈', nm: '전원 평균 50', test: s => NAMES.every(n => avgStats(s.members[n]) >= 50) },
  ];

  /* ───────── 유틸 ───────── */
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const rnd = (a, b) => a + Math.random() * (b - a);
  const pick = a => a[Math.floor(Math.random() * a.length)];
  const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.prototype.slice.call((root || document).querySelectorAll(sel));

  function ymd(d) {
    return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(d || new Date());
  }
  function jstHour() {
    return Number(new Intl.DateTimeFormat('en-US', { timeZone: TZ, hour: '2-digit', hour12: false }).format(new Date())) % 24;
  }
  function shiftDay(s, delta) {
    const p = String(s).split('-').map(Number);
    const d = new Date(Date.UTC(p[0], p[1] - 1, p[2] + delta));
    return d.toISOString().slice(0, 10);
  }
  function avgStats(m) {
    return STAT_KEYS.reduce((a, k) => a + m.stats[k], 0) / STAT_KEYS.length;
  }
  function needFor(lv) { return 50 + 20 * (lv - 1); }
  function josa(word, withB, withoutB) {
    const s = String(word || '');
    const ch = s.charCodeAt(s.length - 1);
    if (ch >= 0xAC00 && ch <= 0xD7A3) return s + (((ch - 0xAC00) % 28) ? withB : withoutB);
    return s + withoutB;
  }
  function apMaxFor(streak) { return 6 + (streak >= 3 ? 1 : 0) + (streak >= 7 ? 1 : 0); }
  function stageOf(lv) {
    if (lv >= 12) return { n: '마스터', ic: '🌟', art: 3 };
    if (lv >= 9) return { n: '전설', ic: '💎', art: 3 };
    if (lv >= 7) return { n: '베테랑', ic: '👑', art: 3 };
    if (lv >= 5) return { n: '에이스', ic: '✨', art: 2 };
    if (lv >= 3) return { n: '성장기', ic: '🌿', art: 2 };
    return { n: '새내기', ic: '🌱', art: 1 };
  }
  function artOf(name, lv) {
    const key = ART_KEY[name] || 'miyang';
    return 'game/art/' + key + '-' + stageOf(lv).art + '.jpg?v=' + ART_VER;
  }
  function tierOf(lv) { return lv <= 2 ? 0 : (lv <= 5 ? 1 : 2); }
  function lineFor(name, key, lv, alt) {
    const bucket = (LINES[name] || {})[key] || [];
    if (!bucket.length) return '…';
    // 액션 대사는 [단계별 배열], lv·idle 같은 대사는 [문장 배열]
    const tiered = Array.isArray(bucket[0]);
    const arr = tiered ? (bucket[tierOf(lv)] || bucket[0] || ['…']) : bucket;
    if (!arr || !arr.length) return '…';
    return alt ? arr[arr.length - 1] : arr[Math.floor(Math.random() * arr.length)];
  }

  /* ───────── 상태 ───────── */
  let state = null;
  let ui = { built: false, root: null, sheet: null, body: null, sel: '미카', settingsOpen: false };

  function blankLog() { return { a: 0, xp: 0, lv: 0, ev: 0, g: {}, sched: 0 }; }
  function seedMember(name) {
    const b = META[name].base;
    return {
      stats: Object.assign({}, b), prev: Object.assign({}, b), dayGain: {},
      xp: 0, lv: 1, mood: 74, cond: 78, aff: 12,
      today: { actions: 0, byAction: {}, relief: false },
      sched: { day: ymd(), slots: ['study', 'exercise', 'rest'], done: [false, false, false], active: false },
    };
  }
  /* ───────── 옛 이름(미향→미카) 이관 ───────── */
  // 2026-12-11 이름 교체 때 저장 상태의 멤버 키를 옮기지 않아, 예전 기록이 '미향'으로 남고
  // '미카'가 Lv.1로 새로 시작했다. 저장된 기록을 잃지 않도록 정식 멤버로 합친다.
  const LEGACY_NAMES = { '미향': '미카' };

  function totalXpOf(lv, xp) {
    let t = 0;
    for (let i = 1; i < (Number(lv) || 1); i++) t += needFor(i);
    return t + Math.max(0, Number(xp) || 0);
  }
  function lvFromTotalXp(total) {
    let lv = 1, rest = Math.max(0, Number(total) || 0);
    while (rest >= needFor(lv)) { rest -= needFor(lv); lv += 1; }
    return { lv: lv, xp: rest };
  }
  function mergeMember(cur, add) {
    if (!cur || !add) return cur;
    // XP·레벨은 두 기록 모두 실제로 쌓은 진행이라 합산하고, 능력치는 단조 증가라 큰 값을 남긴다.
    const v = lvFromTotalXp(totalXpOf(cur.lv, cur.xp) + totalXpOf(add.lv, add.xp));
    cur.lv = Math.max(Number(cur.lv) || 1, v.lv);
    cur.xp = v.xp;
    cur.stats = Object.assign({}, cur.stats || {});
    STAT_KEYS.forEach(k => {
      cur.stats[k] = Math.max(Number(cur.stats[k]) || 0, Number((add.stats || {})[k]) || 0);
    });
    cur.aff = Math.max(Number(cur.aff) || 0, Number(add.aff) || 0);
    return cur;
  }
  function replaceLegacyName(text) {
    let out = String(text == null ? '' : text);
    // '미향이'를 그대로 바꾸면 '미카이'가 되므로 조사부터 맞춘다(정산 문구는 "미향이 …" 형식).
    Object.keys(LEGACY_NAMES).forEach(old => {
      const to = LEGACY_NAMES[old];
      out = out.split(old + '이').join(to + '가').split(old + '을').join(to + '를').split(old + '은').join(to + '는');
    });
    Object.keys(LEGACY_NAMES).forEach(old => { out = out.split(old).join(LEGACY_NAMES[old]); });
    return out;
  }
  // 멱등: 옛 키가 없으면 아무 일도 하지 않는다.
  function migrateLegacyNames(s) {
    const olds = Object.keys(LEGACY_NAMES);
    olds.forEach(old => {
      if (!s.members[old]) return;
      const to = LEGACY_NAMES[old];
      if (s.members[to]) mergeMember(s.members[to], s.members[old]);
      else s.members[to] = s.members[old];
      delete s.members[old];
    });
    if (Array.isArray(s.pendingReport)) s.pendingReport = s.pendingReport.map(replaceLegacyName);
    Object.keys(s.logs || {}).forEach(day => {
      const L = s.logs[day];
      if (!L || !L.g) return;
      olds.forEach(old => {
        if (!L.g[old]) return;
        const to = LEGACY_NAMES[old], cur = L.g[to] || {};
        Object.keys(L.g[old]).forEach(k => { cur[k] = (Number(cur[k]) || 0) + (Number(L.g[old][k]) || 0); });
        L.g[to] = cur;
        delete L.g[old];
      });
    });
  }

  function fresh() {
    const t = ymd();
    const s = {
      v: 1, day: t, lastOpenDay: '', lastSeen: Date.now(), streak: 1, apMax: 6, ap: 6,
      sel: '미카', members: {}, events: { day: t, count: 0 }, reliefTotal: 0,
      badges: {}, logs: {}, total: { actions: 0, lvups: 0, plays: 0, events: 0, sched: 0, bestScore: 0 },
      pendingReport: [], goalBonus: false,
    };
    NAMES.forEach(n => { s.members[n] = seedMember(n); });
    s.logs[t] = blankLog();
    return s;
  }
  function load() {
    let s = null;
    try { s = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { s = null; }
    if (!s || s.v !== 1) return fresh();
    // 보강
    s.members = s.members || {};
    migrateLegacyNames(s);
    NAMES.forEach(n => {
      if (!s.members[n]) { s.members[n] = seedMember(n); return; }
      const m = s.members[n], base = seedMember(n);
      m.stats = Object.assign({}, base.stats, m.stats || {});
      m.prev = Object.assign({}, m.stats, m.prev || {});
      m.dayGain = m.dayGain || {};
      m.today = Object.assign({ actions: 0, byAction: {}, relief: false }, m.today || {});
      m.sched = Object.assign({}, base.sched, m.sched || {});
      m.sched.slots = (m.sched.slots || base.sched.slots).slice(0, 3);
      while (m.sched.slots.length < 3) m.sched.slots.push('rest');
      m.sched.done = (m.sched.done || [false, false, false]).slice(0, 3);
      m.xp = Math.max(0, Number(m.xp) || 0);
      m.lv = Math.max(1, Number(m.lv) || 1);
      m.mood = clamp(Number(m.mood) || 70, 0, 100);
      m.cond = clamp(Number(m.cond) || 70, 0, 100);
      m.aff = clamp(Number(m.aff) || 0, 0, 100);
    });
    s.total = Object.assign({ actions: 0, lvups: 0, plays: 0, events: 0, sched: 0, bestScore: 0 }, s.total || {});
    s.logs = s.logs || {};
    s.logs[s.day || ymd()] = s.logs[s.day || ymd()] || blankLog();
    s.pendingReport = s.pendingReport || [];
    s.events = s.events || { day: s.day, count: 0 };
    s.badges = s.badges || {};
    s.sel = NAMES.indexOf(s.sel) >= 0 ? s.sel : '미카';
    return s;
  }
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {}
  }

  /* ───────── 날짜·오프라인 ───────── */
  function settleSchedule(all, silent) {
    const t = ymd(), h = jstHour(), out = [];
    NAMES.forEach(n => {
      const m = state.members[n], sc = m.sched;
      if (!sc || !sc.active) return;
      const pastDay = sc.day < t;
      for (let i = 0; i < 3; i++) {
        const passed = all || pastDay || (sc.day === t && h >= SLOT_TIMES[i]);
        if (sc.done[i] || !passed) continue;
        sc.done[i] = true;
        const key = sc.slots[i] || 'rest', A = ACTIONS[key];
        const eff = 0.55, apt = META[n].likes.indexOf(key) >= 0 ? 1.35 : (META[n].dislikes.indexOf(key) >= 0 ? 0.75 : 1);
        const low = m.cond < 30 ? 0.7 : 1;
        const gains = {};
        Object.keys(A.gains || {}).forEach(k => {
          const v = Math.max(1, Math.round(A.gains[k] * eff * apt * low));
          m.stats[k] = clamp(m.stats[k] + v, 0, 100);
          gains[k] = v;
          logGain(n, k, v);
        });
        if (key === 'rest') {
          m.cond = clamp(m.cond + Math.round(16 * apt), 0, 100);
          m.mood = clamp(m.mood + 3, 0, 100);
        } else {
          m.cond = clamp(m.cond + Math.round((A.cond || 0) * 0.8), 0, 100);
          m.mood = clamp(m.mood + 1, 0, 100);
        }
        const xp = 8;
        m.xp += xp;
        state.logs[t] = state.logs[t] || blankLog();
        state.logs[t].xp += xp;
        state.logs[t].sched += 1;
        state.total.sched += 1;
        const ups = checkLv(n, m, true);
        if (ups && !silent) queueLvUp(n, m.lv, ups);
        out.push({
          name: n, slot: i, key, gains, day: sc.day, at: Date.now(),
          text: (sc.day < t ? '어제 ' : '') + josa(n, '이', '가') + ' ' + SLOT_NAMES[i] + ' ' + josa(A.label, '을', '를') + ' 마쳤어요' + gainText(gains) + ' · XP +' + xp + (ups ? ' · Lv.' + m.lv : ''),
        });
      }
      if (sc.day < t) { sc.active = false; sc.done = [false, false, false]; sc.day = t; }
    });
    if (out.length) {
      out.forEach(o => state.pendingReport.push(o.text));
      if (state.pendingReport.length > 12) state.pendingReport = state.pendingReport.slice(-12);
      evaluateBadges(true);
      syncOffice();
      if (!silent && lvQueue.length && ui.root && ui.root.classList.contains('open')) setTimeout(showNextLvUp, 500);
    }
    save();
    return out;
  }

  function gainText(g) {
    const parts = Object.keys(g || {}).map(k => STAT_SHORT[k] + ' +' + g[k]);
    return parts.length ? ' · ' + parts.join(' · ') : '';
  }

  function logGain(name, k, v) {
    const t = ymd();
    state.logs[t] = state.logs[t] || blankLog();
    state.logs[t].g[name] = state.logs[t].g[name] || {};
    state.logs[t].g[name][k] = (state.logs[t].g[name][k] || 0) + v;
  }

  function checkLv(name, m, silent) {
    let ups = 0;
    while (m.xp >= needFor(m.lv)) {
      m.xp -= needFor(m.lv);
      m.lv += 1;
      ups += 1;
    }
    if (ups) {
      const t = ymd();
      state.logs[t] = state.logs[t] || blankLog();
      state.logs[t].lv += ups;
      state.total.lvups += ups;
      if (!silent) queueLvUp(name, m.lv, ups);
      syncOffice();
    }
    return ups;
  }

  function rollover() {
    const t = ymd();
    const prevDay = state.day || t;
    const keepActive = {};
    NAMES.forEach(n => { keepActive[n] = !!(state.members[n].sched && state.members[n].sched.active); });
    // 지난 일과 정산 (자리를 비운 사이 결과)
    if (prevDay !== t) settleSchedule(true, true);
    if (prevDay !== t) {
      NAMES.forEach(n => {
        const m = state.members[n];
        m.prev = Object.assign({}, m.stats);
        m.dayGain = {};
        m.today = { actions: 0, byAction: {}, relief: false };
        m.sched.active = keepActive[n];
        m.sched.done = [false, false, false];
        m.sched.day = t;
      });
      const y = shiftDay(prevDay, 1);
      if (y === t) state.streak = Math.max(1, (state.streak || 1) + 1);
      else state.streak = 1;
      state.day = t;
      state.apMax = apMaxFor(state.streak);
      state.ap = state.apMax;
      state.events = { day: t, count: 0 };
      state.reliefTotal = 0;
      state.goalBonus = false;
      state.logs[t] = state.logs[t] || blankLog();
      const keys = Object.keys(state.logs).sort();
      while (keys.length > 45) { delete state.logs[keys.shift()]; }
    }
    // 자연 감소 (시간 기준)
    const h = (Date.now() - (state.lastSeen || Date.now())) / 3600000;
    if (h >= 0.6) {
      NAMES.forEach(n => {
        const m = state.members[n];
        m.mood = clamp(m.mood - Math.min(34, h * 1.0), 0, 100);
        m.cond = clamp(m.cond + Math.min(46, h * 2.4), 0, 100);
      });
    }
    state.lastSeen = Date.now();
    // 오늘 지난 칸 정산
    settleSchedule(false, true);
    save();
  }

  /* ───────── 능력치 ───────── */
  function applyAction(name, key) {
    const m = state.members[name], A = ACTIONS[key];
    const apt = META[name].likes.indexOf(key) >= 0 ? 1.5 : (META[name].dislikes.indexOf(key) >= 0 ? 0.65 : 1);
    const lowEff = m.cond < 30 ? 0.6 : 1;
    const gains = {};
    Object.keys(A.gains || {}).forEach(k => {
      const room = (100 - m.stats[k]) / 100;
      const dim = 0.35 + 0.65 * room;
      const v = Math.max(0.3, A.gains[k] * dim * apt * lowEff);
      const iv = Math.round(v * 10) / 10;
      m.stats[k] = clamp(m.stats[k] + iv, 0, 100);
      gains[k] = Math.round(iv);
      logGain(name, k, iv);
    });
    m.cond = clamp(m.cond + A.cond, 0, 100);
    let moodD = A.mood || 1;
    if (apt > 1) moodD += 2;
    if (apt < 1) moodD -= 1;
    if (m.cond < 30) moodD -= 1;
    m.mood = clamp(m.mood + moodD, 0, 100);
    if (A.aff) m.aff = clamp(m.aff + A.aff, 0, 100);
    const xp = Math.round(A.xp * lowEff);
    m.xp += xp;
    state.logs[ymd()] = state.logs[ymd()] || blankLog();
    state.logs[ymd()].a += 1;
    state.logs[ymd()].xp += xp;
    m.today.actions += 1;
    m.today.byAction[key] = (m.today.byAction[key] || 0) + 1;
    state.total.actions += 1;
    const ups = checkLv(name, m, false);
    return { gains, xp, ups, moodD };
  }

  function reliefAmount(name) {
    const m = state && state.members && state.members[name];
    return m && m.today && m.today.relief ? 5 : 0;
  }

  function grantRelief(name) {
    const m = state.members[name];
    if (!m || m.today.relief) return false;
    if (state.reliefTotal >= 15) return false;
    m.today.relief = true;
    state.reliefTotal += 5;
    syncOffice();
    toast('💙 ' + name + ' 스트레스 -5% (오피스 반영)');
    return true;
  }

  /* ───────── Lv up 큐 ───────── */
  let lvQueue = [];
  function queueLvUp(name, lv, ups) {
    lvQueue.push({ name: name, lv: lv, ups: ups });
  }
  function showNextLvUp() {
    if (!lvQueue.length) return;
    const q = lvQueue.shift();
    const m = state.members[q.name], st = stageOf(q.lv);
    const chg = st.art !== stageOf(q.lv - q.ups).art || st.n !== stageOf(q.lv - q.ups).n;
    const line = lineFor(q.name, 'lv', q.lv);
    const ov = document.createElement('div');
    ov.className = 'tc-lvup';
    ov.innerHTML =
      '<div class="tc-lvup-card"><div class="tc-lvup-rays"></div>' +
      '<div class="tc-lvup-img"><img src="' + artOf(q.name, q.lv) + '" alt=""></div>' +
      '<h4>Lv.' + q.lv + ' <span style="font-size:13px">' + q.name + '</span></h4>' +
      '<div class="st">' + st.ic + ' ' + st.n + (chg ? ' · 새 단계!' : '') + '</div>' +
      '<p>' + esc(line) + '</p><div class="tap">탭해서 계속</div></div>';
    ov.addEventListener('click', function () {
      ov.remove();
      renderAll();
      setTimeout(showNextLvUp, 120);
    });
    ui.sheet.appendChild(ov);
    m.mood = clamp(m.mood + 6, 0, 100);
    m.cond = clamp(m.cond + 10, 0, 100);
    evaluateBadges(true);
    syncOffice();
  }

  /* ───────── 이벤트 ───────── */
  let eventOpen = false;
  function maybeEvent(chance) {
    if (eventOpen) return;
    if (state.events.day !== ymd()) state.events = { day: ymd(), count: 0 };
    if (state.events.count >= 2) return;
    if (Math.random() > chance) return;
    openEvent();
  }
  function openEvent() {
    const pool = EVENTS.filter(e => e.rarity !== '전설' || Math.random() < 0.6);
    const rare = Math.random();
    let tier = rare < 0.6 ? '흔함' : (rare < 0.9 ? '희귀' : '전설');
    let cands = pool.filter(e => e.rarity === tier);
    if (!cands.length) cands = EVENTS.filter(e => e.rarity === '희귀');
    const ev = pick(cands.length ? cands : EVENTS);
    const name = pick(NAMES);
    state.events = { day: ymd(), count: (state.events.count || 0) + 1 };
    state.total.events += 1;
    state.logs[ymd()] = state.logs[ymd()] || blankLog();
    state.logs[ymd()].ev += 1;
    eventOpen = true;
    const m = state.members[name];
    const ov = document.createElement('div');
    ov.className = 'tc-event';
    ov.innerHTML =
      '<div class="tc-event-card">' +
      '<div class="tc-event-scene" style="background:' + ev.bg + '">' +
      '<div class="rar' + (ev.rarity === '전설' ? ' epic' : '') + '">' + (ev.rarity === '전설' ? '★ ' : '') + ev.rarity + ' EVENT</div>' +
      '<button class="tc-ev-x" aria-label="나중에">✕</button>' +
      '<div class="big">' + ev.big + '</div>' +
      '<div class="pic"><img src="' + artOf(name, m.lv) + '" alt=""></div>' +
      '</div>' +
      '<div class="tc-event-body">' +
      '<h4>' + ev.title + '</h4><div class="who">' + name + ' · ' + ev.place + '</div>' +
      '<div class="line">“' + esc(ev.intro[name]) + '”</div>' +
      '<div id="tc-ev-choices"></div>' +
      '</div></div>';
    const box = ov.querySelector('#tc-ev-choices');
    const x = ov.querySelector('.tc-ev-x');
    if (x) x.addEventListener('click', function () { ov.remove(); eventOpen = false; renderAll(); });
    ev.choices.forEach(function (c, i) {
      const b = document.createElement('button');
      b.className = 'tc-choice';
      b.innerHTML = '<span class="ic">' + c.ic + '</span><span class="tx"><b>' + c.label + '</b><small>' + c.hint + '</small></span><span class="go">›</span>';
      b.addEventListener('click', function () { chooseEvent(ov, ev, name, i); });
      box.appendChild(b);
    });
    ui.sheet.appendChild(ov);
    save();
  }
  function chooseEvent(ov, ev, name, idx) {
    const m = state.members[name], c = ev.choices[idx];
    const fx = c.fx || {};
    if (fx.mood) m.mood = clamp(m.mood + fx.mood, 0, 100);
    if (fx.aff) m.aff = clamp(m.aff + fx.aff, 0, 100);
    if (fx.cond) m.cond = clamp(m.cond + fx.cond, 0, 100);
    if (fx.stats) Object.keys(fx.stats).forEach(k => {
      m.stats[k] = clamp(m.stats[k] + fx.stats[k], 0, 100);
      logGain(name, k, fx.stats[k]);
    });
    m.xp += 12;
    const ups = checkLv(name, m, false);
    const body = ov.querySelector('.tc-event-body');
    body.innerHTML =
      '<h4>' + c.ic + ' ' + c.label + '</h4><div class="who">' + name + ' · ' + ev.place + '</div>' +
      '<div class="line">' + esc(c.res) + '</div>' +
      '<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:8px">' +
      '<span class="tc-chip" style="height:22px;font-size: 10px">기분 ' + (fx.mood ? '+' + fx.mood : '–') + '</span>' +
      '<span class="tc-chip" style="height:22px;font-size: 10px">친밀 ' + (fx.aff ? '+' + fx.aff : '–') + '</span>' +
      '<span class="tc-chip" style="height:22px;font-size: 10px">컨디션 ' + (fx.cond ? '+' + fx.cond : '–') + '</span>' +
      (fx.stats ? Object.keys(fx.stats).map(k => '<span class="tc-chip" style="height:22px;font-size: 10px">' + STAT_SHORT[k] + ' +' + fx.stats[k] + '</span>').join('') : '') +
      '</div>' +
      '<button class="tc-choice" id="tc-ev-ok" style="margin-top:10px;justify-content:center"><span class="tx"><b>좋아, 계속 키우자</b></span></button>';
    body.querySelector('#tc-ev-ok').addEventListener('click', function () {
      ov.remove(); eventOpen = false;
      renderAll(); syncOffice();
      checkGoal();
      if (ups) showNextLvUp();
    });
    syncOffice();
    save();
  }

  /* ───────── 젤리 캐치 ───────── */
  let jelly = null;
  function openJelly() {
    const name = state.sel, m = state.members[name];
    if (m.today.byAction.play >= ACTIONS.play.daily) { toast('오늘은 이미 같이 놀았어요 🍮'); return; }
    if (jelly) return;
    const ov = document.createElement('div');
    ov.className = 'tc-jelly';
    ov.innerHTML =
      '<div class="tc-jelly-top"><b>🍮 젤리 캐치</b><span style="font-size: 10px;font-weight:900;color:#B2798B">' + name + '와 놀이</span>' +
      '<div class="sc"><span id="tc-j-score">0</span><span id="tc-j-combo">COMBO 0</span></div>' +
      '<button class="tc-j-x" aria-label="그만두기">✕</button></div>' +
      '<div class="tc-jelly-stage"><canvas></canvas><div class="tc-jelly-hint" id="tc-j-hint">좌우로 움직여 젤리를 받아요! 20초</div><div class="tc-jelly-timer"><i id="tc-j-bar" style="width:100%"></i></div></div>' +
      '<div class="tc-jelly-foot"><div class="em">🍮</div><div class="t1">' + name + ', 젤리를 놓치지 마세요!</div><div class="t2">드래그 · 탭 둘 다 돼요 · <b>10개 이상이면 성공</b></div></div>';
    ui.sheet.appendChild(ov);
    const canvas = ov.querySelector('canvas'), stage = ov.querySelector('.tc-jelly-stage');
    const hint = ov.querySelector('#tc-j-hint'), bar = ov.querySelector('#tc-j-bar');
    const scEl = ov.querySelector('#tc-j-score'), cbEl = ov.querySelector('#tc-j-combo');
    const ctx = canvas.getContext('2d');
    let W = 0, H = 0, dpr = Math.min(2, window.devicePixelRatio || 1);
    let plateX = 0, score = 0, combo = 0, bestCombo = 0, misses = 0, t = 20, last = performance.now(), acc = 0, items = [], pops = [], alive = true;
    const COLORS = ['#FFB3C7', '#A8E6CF', '#FFE0A3', '#C7B8F5', '#FFC7A8', '#A8D8F0'];
    function size() {
      const r = stage.getBoundingClientRect();
      W = r.width; H = r.height;
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (!plateX) plateX = W / 2;
    }
    function plateGeom() {
      const pw = Math.min(142, W * 0.42), ph = 17;
      return { pw: pw, ph: ph, y: H - 48 };
    }
    function spawn() {
      const size = Math.max(22, Math.min(33, W * 0.066));
      const gold = Math.random() < 0.12;
      items.push({ x: rnd(size + 6, W - size - 6), y: -size, vy: rnd(H * 0.16, H * 0.25), s: size, c: gold ? '#FFD25E' : pick(COLORS), gold: gold, rot: rnd(-0.2, 0.2), ph: Math.random() * 6.28 });
    }
    function update(dt) {
      t -= dt;
      acc += dt;
      const spawnGap = t > 12 ? 0.44 : (t > 6 ? 0.36 : 0.30);
      while (acc > spawnGap) { acc -= spawnGap; spawn(); }
      const g = plateGeom();
      for (let i = items.length - 1; i >= 0; i--) {
        const it = items[i];
        it.y += it.vy * dt;
        it.vy += 8 * dt;
        it.ph += dt * 3;
        const caught = it.y + it.s > g.y - 2 && it.y < g.y + g.ph + 8 && Math.abs(it.x - plateX) < g.pw / 2 + it.s * 0.35;
        if (caught) {
          score += it.gold ? 3 : 1;
          combo += 1; misses = 0;
          if (combo > bestCombo) bestCombo = combo;
          pops.push({ x: it.x, y: g.y - 6, txt: '+' + (it.gold ? 3 : 1), life: 0.8, gold: it.gold });
          items.splice(i, 1);
          continue;
        }
        if (it.y > H + 40) {
          items.splice(i, 1);
          misses += 1;
          if (misses >= 3) { combo = 0; misses = 0; }
        }
      }
      for (let i = pops.length - 1; i >= 0; i--) { pops[i].life -= dt; pops[i].y -= 26 * dt; if (pops[i].life <= 0) pops.splice(i, 1); }
      scEl.textContent = String(score);
      cbEl.textContent = 'COMBO ' + combo;
      bar.style.width = Math.max(0, t / 20 * 100) + '%';
      if (t <= 0) end();
    }
    function jellyPath(x, y, s, ph) {
      const wob = Math.sin(ph) * s * 0.035;
      ctx.beginPath();
      ctx.moveTo(x - s * 0.5, y + s * 0.18);
      ctx.bezierCurveTo(x - s * 0.5, y - s * 0.55 - wob, x + s * 0.5, y - s * 0.55 - wob, x + s * 0.5, y + s * 0.18);
      ctx.quadraticCurveTo(x + s * 0.42, y + s * 0.5, x, y + s * 0.5);
      ctx.quadraticCurveTo(x - s * 0.42, y + s * 0.5, x - s * 0.5, y + s * 0.18);
      ctx.closePath();
    }
    function draw() {
      ctx.clearRect(0, 0, W, H);
      // 배경 하트·반짝이
      ctx.save();
      ctx.globalAlpha = 0.35;
      ctx.fillStyle = '#FFC7D8';
      for (let i = 0; i < 7; i++) {
        const x = ((i * 137.5 + t * 9) % (W + 40)) - 20;
        const y = H * (0.16 + 0.1 * i) + Math.sin(t * 0.8 + i) * 8;
        ctx.beginPath(); ctx.arc(x, y, 2.2, 0, 6.283); ctx.fill();
      }
      ctx.restore();
      // 접시
      const g = plateGeom();
      const px = clamp(plateX, g.pw / 2 + 4, W - g.pw / 2 - 4);
      ctx.save();
      ctx.shadowColor = 'rgba(200,90,130,.28)'; ctx.shadowBlur = 12; ctx.shadowOffsetY = 5;
      const grd = ctx.createLinearGradient(px - g.pw / 2, 0, px + g.pw / 2, 0);
      grd.addColorStop(0, '#FBD3DE'); grd.addColorStop(.5, '#FFF3F6'); grd.addColorStop(1, '#FBD3DE');
      ctx.fillStyle = grd;
      roundRect(ctx, px - g.pw / 2, g.y, g.pw, g.ph, 8); ctx.fill();
      ctx.restore();
      ctx.fillStyle = '#E4638A';
      ctx.globalAlpha = .85;
      roundRect(ctx, px - 9, g.y + g.ph / 2 - 2.5, 18, 5, 2.5); ctx.fill();
      ctx.globalAlpha = 1;
      // 젤리
      items.forEach(it => {
        ctx.save();
        ctx.translate(it.x, it.y + it.s * 0.25);
        ctx.rotate(it.rot);
        ctx.translate(-it.x, -(it.y + it.s * 0.25));
        ctx.fillStyle = it.c;
        ctx.shadowColor = 'rgba(120,60,80,.18)'; ctx.shadowBlur = 8; ctx.shadowOffsetY = 4;
        jellyPath(it.x, it.y + it.s * 0.25, it.s, it.ph);
        ctx.fill();
        ctx.shadowColor = 'transparent';
        // 하이라이트
        ctx.fillStyle = 'rgba(255,255,255,.65)';
        ctx.beginPath(); ctx.ellipse(it.x - it.s * 0.16, it.y + it.s * 0.02, it.s * 0.1, it.s * 0.07, -0.5, 0, 6.283); ctx.fill();
        // 눈·입
        ctx.fillStyle = 'rgba(90,45,60,.75)';
        ctx.beginPath(); ctx.arc(it.x - it.s * 0.13, it.y + it.s * 0.24, 1.7, 0, 6.283); ctx.fill();
        ctx.beginPath(); ctx.arc(it.x + it.s * 0.13, it.y + it.s * 0.24, 1.7, 0, 6.283); ctx.fill();
        ctx.strokeStyle = 'rgba(90,45,60,.65)'; ctx.lineWidth = 1.4;
        ctx.beginPath(); ctx.arc(it.x, it.y + it.s * 0.29, it.s * 0.09, 0.15, Math.PI - 0.15); ctx.stroke();
        if (it.gold) {
          ctx.fillStyle = 'rgba(255,255,255,.8)';
          ctx.beginPath(); ctx.arc(it.x + it.s * 0.2, it.y + it.s * 0.02, 1.6, 0, 6.283); ctx.fill();
        }
        ctx.restore();
      });
      // 점수 팝
      pops.forEach(p => {
        ctx.globalAlpha = clamp(p.life / 0.8, 0, 1);
        ctx.fillStyle = p.gold ? '#D79A22' : '#E4638A';
        ctx.font = '900 15px -apple-system, "Apple SD Gothic Neo", sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(p.txt, p.x, p.y);
        ctx.globalAlpha = 1;
      });
    }
    function roundRect(c, x, y, w, h, r) {
      c.beginPath();
      c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
      c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
    }
    function loop(now) {
      if (!alive) return;
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      update(dt);
      draw();
      if (alive) requestAnimationFrame(loop);
    }
    function end() {
      if (!alive) return;
      alive = false;
      jelly = null;
      const win = score >= 10;
      const m2 = state.members[name];
      m2.today.byAction.play = (m2.today.byAction.play || 0) + 1;
      m2.today.actions += 1;
      m2.xp += win ? 18 : 10;
      state.total.plays += 1;
      state.total.bestScore = Math.max(state.total.bestScore || 0, score);
      m2.mood = clamp(m2.mood + (win ? 12 : 5), 0, 100);
      m2.aff = clamp(m2.aff + (win ? 5 : 2), 0, 100);
      m2.stats.crea = clamp(m2.stats.crea + 1, 0, 100);
      m2.cond = clamp(m2.cond - 4, 0, 100);
      logGain(name, 'crea', 1);
      const ups = checkLv(name, m2, false);
      state.logs[ymd()] = state.logs[ymd()] || blankLog();
      state.logs[ymd()].a += 1;
      state.logs[ymd()].xp += win ? 18 : 10;
      const line = win ? lineFor(name, 'play', m2.lv) : '아쉬워요… 한 판 더 하고 싶어요!';
      const res = document.createElement('div');
      res.className = 'tc-jelly-result';
      res.innerHTML =
        '<div class="box"><div class="big">' + (win ? '🎉' : '🍮') + '</div>' +
        '<h4>' + (win ? '놀이 성공!' : '아쉬워요!') + '</h4>' +
        '<div class="line">' + score + '개 받았어요 · 최고 콤보 ' + bestCombo + '<br>“' + esc(line) + '”</div>' +
        '<div class="rew"><span>기분 +' + (win ? 12 : 5) + '</span><span>친밀 +' + (win ? 5 : 2) + '</span><span>창의 +1</span><span>XP +' + (win ? 18 : 10) + '</span></div>' +
        '<button id="tc-j-ok">' + name + '에게 돌아가기</button></div>';
      ov.appendChild(res);
      res.querySelector('#tc-j-ok').addEventListener('click', function () {
        ov.remove();
        renderAll(); syncOffice(); checkGoal();
        if (ups) showNextLvUp();
      });
      syncOffice();
      save();
    }
    function quit() {
      if (!alive) return;
      alive = false; jelly = null;
      ov.remove();
    }
    ov.querySelector('.tc-j-x').addEventListener('click', quit);
    // 입력
    function moveTo(clientX) {
      const r = canvas.getBoundingClientRect();
      plateX = clamp(clientX - r.left, 0, W);
    }
    canvas.addEventListener('pointerdown', function (e) { e.preventDefault(); canvas.setPointerCapture(e.pointerId); moveTo(e.clientX); });
    canvas.addEventListener('pointermove', function (e) { if (e.pressure > 0 || e.buttons) { moveTo(e.clientX); } });
    canvas.addEventListener('touchstart', function (e) { if (e.touches[0]) moveTo(e.touches[0].clientX); }, { passive: true });
    canvas.addEventListener('touchmove', function (e) { if (e.touches[0]) moveTo(e.touches[0].clientX); }, { passive: true });
    size();
    window.addEventListener('resize', size);
    requestAnimationFrame(function () { size(); last = performance.now(); requestAnimationFrame(loop); setTimeout(function(){ if (hint) hint.style.opacity = '0'; }, 2400); });
    jelly = { ov: ov, stop: function () { alive = false; } };
  }

  /* ───────── 배지 ───────── */
  function evaluateBadges(showToast) {
    let earned = null;
    BADGES.forEach(b => {
      if (state.badges[b.id]) return;
      let ok = false;
      try { ok = b.test(state); } catch (e) { ok = false; }
      if (ok) {
        state.badges[b.id] = { at: Date.now(), day: ymd() };
        earned = b;
      }
    });
    if (earned) {
      save();
      if (showToast) toast('🏅 배지 획득 · ' + earned.nm);
    }
  }

  /* ───────── 목표 ───────── */
  function goalState() {
    const t = ymd(), log = state.logs[t] || blankLog();
    const apUsed = state.apMax - state.ap;
    return { a: Math.min(state.apMax, Math.max(0, apUsed)), aMax: state.apMax, lv: log.lv, lvMax: 1 };
  }
  function checkGoal() {
    const g = goalState();
    if (g.a >= g.aMax && !state.goalBonus) {
      state.goalBonus = true;
      state.ap += 1;
      toast('🎯 오늘 목표 달성! 지시 포인트 +1');
      save();
      paintHud();
      paintValues();
    }
  }

  /* ───────── 저장/동기화 ───────── */
  function syncOffice() {
    const rel = {};
    NAMES.forEach(n => { rel[n] = reliefAmount(n); });
    window._gameRelief = rel;
    try {
      if (typeof DATA !== 'undefined' && DATA) {
        if (typeof renderMapBubbles === 'function') renderMapBubbles();
        if (typeof renderMembers === 'function') renderMembers();
      }
    } catch (e) {}
    paintStrip();
  }

  function memberLv(name) {
    const m = state && state.members && state.members[name];
    return m ? m.lv : 1;
  }
  function relief(name) { return reliefAmount(name); }
  function badgeCount() { return Object.keys(state.badges || {}).length; }

  /* ───────── 오피스 상시 카드 ───────── */
  function ensureStrip() {
    let el = document.getElementById('tc-strip');
    if (el) return el;
    const q = document.querySelector('.office-quick');
    if (!q) return null;
    el = document.createElement('button');
    el.id = 'tc-strip';
    el.className = 'tc-strip';
    el.addEventListener('click', function () { open(); });
    q.parentNode.insertBefore(el, q.nextSibling);
    return el;
  }
  function paintStrip() {
    const el = ensureStrip();
    if (!el) return;
    const lvs = NAMES.map(n => n + ' Lv.' + memberLv(n)).join(' · ');
    const rel = state.reliefTotal || 0;
    el.innerHTML =
      '<span class="em">🌱</span>' +
      '<span class="tx"><b>팀 육성</b><span>' + lvs + '</span></span>' +
      '<span class="go">' + (rel ? '💙 -' + rel + '% · ' : '') + (badgeCount() ? '🏅' + badgeCount() + ' · ' : '') + '지시 ' + Math.min(state.apMax, Math.max(0, state.apMax - state.ap)) + '/' + state.apMax + '</span>';
  }

  /* ───────── UI ───────── */
  function toast(msg) {
    if (!ui.sheet) return;
    let wrap = ui.sheet.querySelector('.tc-toast-wrap');
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.className = 'tc-toast-wrap';
      ui.sheet.appendChild(wrap);
    }
    const t = document.createElement('div');
    t.className = 'tc-toast';
    t.textContent = msg;
    wrap.appendChild(t);
    setTimeout(function () { t.remove(); }, 2500);
  }

  function build() {
    if (ui.built) return;
    const root = document.createElement('div');
    root.className = 'tc-root';
    root.id = 'tc-root';
    root.innerHTML =
      '<div class="tc-sheet" id="tc-sheet">' +
      '<div class="tc-head">' +
      '<div class="tc-head-title"><b>🎮 팀 육성</b><span>MINT OFFICE CARE</span></div>' +
      '<div class="tc-hud" id="tc-hud"></div>' +
      '</div>' +
      '<div class="tc-body" id="tc-body">' +
      '<div class="tc-sena" id="tc-sena"></div>' +
      '<div class="tc-row" id="tc-row"></div>' +
      '<div id="tc-report"></div>' +
      '<div id="tc-detail"></div>' +
      '<div id="tc-sched"></div>' +
      '<div id="tc-badges"></div>' +
      '<div id="tc-week"></div>' +
      '</div>' +
      '</div>';
    root.addEventListener('click', function (e) {
      if (e.target === root) close();
    });
    document.body.appendChild(root);
    ui.root = root;
    ui.sheet = root.querySelector('#tc-sheet');
    ui.body = root.querySelector('#tc-body');
    ui.built = true;
  }

  function paintHud() {
    const hud = document.getElementById('tc-hud');
    if (!hud) return;
    const g = goalState();
    hud.innerHTML =
      '<span class="tc-chip ap">🍮 <b>' + state.ap + '</b>' + (state.ap > state.apMax ? '<em style="font-style:normal;font-size: 10px">+1</em>' : '/' + state.apMax) + '</span>' +
      '<span class="tc-chip hot">🔥 <b>' + state.streak + '</b>일</span>' +
      '<span class="tc-chip' + (state.goalBonus ? ' ap' : '') + '" title="오늘 지시 ' + g.a + '/' + g.aMax + (state.goalBonus ? ' · 목표 달성' : '') + '">🎯 <b>' + (state.goalBonus ? '+1 완료' : g.a + '/' + g.aMax) + '</b></span>' +
      '<button class="tc-close" onclick="TeamCare.close()">✕</button>';
  }

  function senaLine() {
    const name = state.sel, m = state.members[name];
    if (m.mood < 45) return name + ' 기분이 가라앉았어요. 같이 놀거나 쉬게 해 주세요.';
    if (m.cond < 30) return name + ' 컨디션이 낮아요. <em>휴식</em>을 시켜 주세요.';
    if (!m.today.relief && m.today.actions >= 2) return name + ', 오늘 2번 지시했어요. 스트레스가 내려갈 준비가 됐어요.';
    // 추천: 가장 낮은 능력치
    let lowK = STAT_KEYS[0];
    STAT_KEYS.forEach(k => { if (m.stats[k] < m.stats[lowK]) lowK = k; });
    const map = { vit: 'exercise', focus: 'work', work: 'work', comm: 'talk', crea: 'read', know: 'study' };
    const A = ACTIONS[map[lowK]];
    return name + ', 오늘은 <em>' + A.label + '</em> 어때요? (' + STAT_SHORT[lowK] + ' ' + Math.round(m.stats[lowK]) + ')';
  }

  function paintSena() {
    const el = document.getElementById('tc-sena');
    if (!el) return;
    el.innerHTML =
      '<div class="tc-sena-ava">👑</div>' +
      '<div class="tc-sena-txt"><b>세나 대표의 지시</b><div>' + senaLine() + '</div></div>';
  }

  function cardHtml(name) {
    const m = state.members[name], meta = META[name], st = stageOf(m.lv);
    const face = m.mood >= 76 ? '😊' : (m.mood >= 52 ? '🙂' : (m.mood >= 30 ? '😔' : '😢'));
    const d = STAT_KEYS.reduce((a, k) => a + (m.stats[k] - m.prev[k]), 0) / 6;
    const acc = m.lv >= 12 ? '🌟' : (m.lv >= 9 ? '👑' : (m.lv >= 7 ? '💎' : (m.lv >= 5 ? '✨' : (m.lv >= 3 ? '🎖️' : ''))));
    return '<div class="tc-card ' + (state.sel === name ? 'sel ' : '') + (m.mood < 45 ? 'tired ' : '') + (m.mood >= 80 ? 'happy' : '') + '" data-card="' + name + '" onclick="TeamCare.select(\'' + name + '\')">' +
      '<div class="tc-card-top"><span class="lv" style="background:linear-gradient(135deg,' + meta.color + 'cc,' + meta.color + ')">Lv.' + m.lv + '</span><span class="stage">' + st.ic + ' ' + st.n + '</span></div>' +
      '<div class="tc-portrait">' +
      '<img src="' + artOf(name, m.lv) + '" alt="' + name + '" draggable="false">' +
      '<div class="aura"></div>' + (acc ? '<div class="acc">' + acc + '</div>' : '') +
      (m.mood >= 80 ? '<div class="spark" style="left:6%;top:12%">✨</div><div class="spark" style="right:8%;top:30%;animation-delay:.8s">✨</div>' : '') +
      '</div>' +
      '<div class="tc-card-name"><span class="em">' + meta.emoji + '</span>' + name + '</div>' +
      '<div class="tc-card-mood">' + face + ' 기분 <b>' + Math.round(m.mood) + '</b> · 컨디션 <b>' + Math.round(m.cond) + '</b></div>' +
      '<div class="tc-mini">' + STAT_KEYS.map(k =>
        '<div class="tc-mini-i" data-mk="' + k + '"><div class="l">' + STAT_SHORT[k] + '<span class="v">' + Math.round(m.stats[k]) + '</span></div><div class="t"><i style="width:' + m.stats[k] + '%"></i></div></div>'
      ).join('') + '</div>' +
      (d >= 0.4 ? '<div class="tc-delta" data-delta style="font-size: 10px;font-weight:900;color:#2E9C7C;margin-top:3px;padding:0 1px">+전일 ' + d.toFixed(1) + '</div>' : '') +
      '</div>';
  }

  function paintRow() {
    const row = document.getElementById('tc-row');
    if (!row) return;
    row.innerHTML = NAMES.map(cardHtml).join('');
  }

  function detailHtml() {
    const name = state.sel, m = state.members[name], meta = META[name], st = stageOf(m.lv);
    const need = needFor(m.lv);
    const xpPct = Math.round(m.xp / need * 100);
    const likes = meta.likes.map(k => ACTIONS[k].label).join('·');
    const dislike = ACTIONS[meta.dislikes[0]].label;
    const acts = ['study', 'exercise', 'work', 'read', 'talk', 'rest'].map(k => {
      const A = ACTIONS[k], used = m.today.byAction[k] || 0;
      const noAp = A.ap > state.ap;
      const full = used >= A.daily;
      const low = A.ap > 0 && m.cond <= 2;
      const dis = noAp || full || low;
      const best = meta.likes.indexOf(k) >= 0;
      return '<button class="tc-act' + (best ? ' best' : '') + '" data-a="' + k + '" ' + (dis ? 'disabled' : '') + ' onclick="TeamCare.act(\'' + k + '\')">' +
        '<span class="ic">' + A.icon + '</span>' +
        '<span class="nm"><b>' + A.label + '</b><small>' + A.desc + '</small></span>' +
        '<span class="ap" data-cnt="' + k + '">' + used + '/' + A.daily + '</span>' +
        '</button>';
    }).join('');
    const playUsed = m.today.byAction.play || 0;
    const playDis = playUsed >= ACTIONS.play.daily;
    const rel = m.today.relief;
    return '<div class="tc-detail">' +
      '<div class="tc-dhead">' +
      '<div class="tc-dava"><img src="' + artOf(name, m.lv) + '" alt=""></div>' +
      '<div class="tc-dname"><b>' + name + '</b><div>' + meta.emoji + ' ' + meta.dept + ' · Lv.' + m.lv + ' ' + st.ic + ' ' + st.n + '</div></div>' +
      '<div class="tc-dxp"><span data-xp>다음 Lv까지 ' + Math.floor(m.xp) + '/' + need + '</span><div class="bar"><i data-xpbar style="width:' + xpPct + '%"></i></div></div>' +
      '</div>' +
      '<div style="font-size: 10px;font-weight:900;color:#B08E98;letter-spacing:-.2px;margin:-2px 1px 7px">' + (state.ap <= 0 ? '🌙 오늘 지시 포인트를 다 썼어요 — 내일 다시, 일과표는 계속 돌아가요' : '👑 세나의 지시 — 1회 AP 1 · 버튼을 눌러 ' + name + '에게 일을 맡기세요') + '</div>' +
      '<div class="tc-stats">' + STAT_KEYS.map(k => {
        const dv = m.stats[k] - m.prev[k];
        return '<div class="tc-g" data-g="' + k + '"><div class="top"><span class="ic">' + STAT_ICON[k] + '</span>' + STAT_FULL[k] +
          '<span class="val" data-gv="' + k + '">' + Math.round(m.stats[k]) + '</span>' +
          '<span class="dl' + (dv <= 0 ? ' zero' : '') + '" data-gd="' + k + '">' + (dv > 0 ? '+' + dv.toFixed(1) : '—') + '</span></div>' +
          '<div class="track"><i data-gb="' + k + '" style="width:' + m.stats[k] + '%"></i></div></div>';
      }).join('') + '</div>' +
      '<div class="tc-hearts">' +
      '<div class="tc-heart mood" data-h="mood"><div class="l">💗 기분<b data-hv="mood">' + Math.round(m.mood) + '</b></div><div class="t"><i data-hb="mood" style="width:' + m.mood + '%"></i></div></div>' +
      '<div class="tc-heart cond" data-h="cond"><div class="l">⚡ 컨디션<b data-hv="cond">' + Math.round(m.cond) + '</b></div><div class="t"><i data-hb="cond" style="width:' + m.cond + '%"></i></div></div>' +
      '<div class="tc-heart aff" data-h="aff"><div class="l">🤍 친밀<b data-hv="aff">' + Math.round(m.aff) + '</b></div><div class="t"><i data-hb="aff" style="width:' + m.aff + '%"></i></div></div>' +
      '</div>' +
      '<div class="tc-like"><span>💗 좋아함 ' + likes + '</span><span class="no">😑 글쎄 ' + dislike + '</span>' + (rel ? '<span style="background:#EAF8F2;color:#2E8C72;border-color:#CCEDE1">💙 스트레스 -5%</span>' : '') + '</div>' +
      '<div class="tc-acts">' + acts +
      '<button class="tc-play" ' + (playDis ? 'disabled' : '') + ' onclick="TeamCare.play()">' +
      '<span class="ic">🍮</span><span class="txt"><b>같이 놀기 · 젤리 캐치</b><small>20초 · 기분↑ 친밀↑ · 오늘 ' + playUsed + '/' + ACTIONS.play.daily + '</small></span>' +
      '<span class="go">' + (playDis ? '완료' : '시작') + '</span></button>' +
      '</div></div>';
  }

  function paintDetail() {
    const el = document.getElementById('tc-detail');
    if (!el) return;
    el.innerHTML = detailHtml();
  }

  function paintValues() {
    const name = state.sel, m = state.members[name];
    // 카드
    NAMES.forEach(n => {
      const mm = state.members[n];
      const card = document.querySelector('[data-card="' + n + '"]');
      if (!card) return;
      const lv = card.querySelector('.lv'); if (lv) lv.textContent = 'Lv.' + mm.lv;
      const stage = card.querySelector('.stage'); if (stage) { const s = stageOf(mm.lv); stage.textContent = s.ic + ' ' + s.n; }
      $$('[data-mk]', card).forEach(cell => {
        const k = cell.getAttribute('data-mk'), v = Math.round(mm.stats[k]);
        const vEl = cell.querySelector('.v'); if (vEl) vEl.textContent = v;
        const bar = cell.querySelector('i'); if (bar) bar.style.width = mm.stats[k] + '%';
      });
      const mood = card.querySelector('.tc-card-mood');
      if (mood) {
        const face = mm.mood >= 76 ? '😊' : (mm.mood >= 52 ? '🙂' : (mm.mood >= 30 ? '😔' : '😢'));
        mood.innerHTML = face + ' 기분 <b>' + Math.round(mm.mood) + '</b> · 컨디션 <b>' + Math.round(mm.cond) + '</b>';
      }
      card.classList.toggle('tired', mm.mood < 45 || mm.cond < 30);
      card.classList.toggle('happy', mm.mood >= 80);
      const img = card.querySelector('.tc-portrait img');
      if (img && img.getAttribute('src') !== artOf(n, mm.lv)) img.setAttribute('src', artOf(n, mm.lv));
    });
    // 상세
    const d = document.getElementById('tc-detail');
    if (!d) return;
    STAT_KEYS.forEach(k => {
      const v = Math.round(m.stats[k]);
      const gv = d.querySelector('[data-gv="' + k + '"]'); if (gv) gv.textContent = v;
      const gb = d.querySelector('[data-gb="' + k + '"]'); if (gb) gb.style.width = m.stats[k] + '%';
      const dv = m.stats[k] - m.prev[k];
      const gd = d.querySelector('[data-gd="' + k + '"]');
      if (gd) { gd.textContent = dv > 0 ? '+' + dv.toFixed(1) : '—'; gd.classList.toggle('zero', dv <= 0); }
    });
    ['mood', 'cond', 'aff'].forEach(k => {
      const v = Math.round(m[k]);
      const hv = d.querySelector('[data-hv="' + k + '"]'); if (hv) hv.textContent = v;
      const hb = d.querySelector('[data-hb="' + k + '"]'); if (hb) hb.style.width = m[k] + '%';
    });
    const need = needFor(m.lv);
    const xp = d.querySelector('[data-xp]'); if (xp) xp.textContent = '다음 Lv까지 ' + Math.floor(m.xp) + '/' + need;
    const xpb = d.querySelector('[data-xpbar]'); if (xpb) xpb.style.width = Math.round(m.xp / need * 100) + '%';
    const dname = d.querySelector('.tc-dname b'); if (dname) dname.textContent = name;
    const dsub = d.querySelector('.tc-dname div'); if (dsub) { const s = stageOf(m.lv); dsub.textContent = META[name].emoji + ' ' + META[name].dept + ' · Lv.' + m.lv + ' ' + s.ic + ' ' + s.n; }
    const dimg = d.querySelector('.tc-dava img'); if (dimg) dimg.setAttribute('src', artOf(name, m.lv));
    // 액션 잠금 상태
    ['study', 'exercise', 'work', 'read', 'talk', 'rest'].forEach(k => {
      const A = ACTIONS[k], used = m.today.byAction[k] || 0;
      const btn = d.querySelector('[data-a="' + k + '"]');
      if (!btn) return;
      btn.disabled = (A.ap > state.ap) || used >= A.daily || (A.ap > 0 && m.cond <= 2);
      const c = btn.querySelector('[data-cnt]'); if (c) c.textContent = used + '/' + A.daily;
    });
    const playUsed = m.today.byAction.play || 0;
    const pb = d.querySelector('.tc-play');
    if (pb) { pb.disabled = playUsed >= ACTIONS.play.daily; const go = pb.querySelector('.go'); if (go) go.textContent = pb.disabled ? '완료' : '시작'; }
    paintHud();
  }

  function schedHtml() {
    const t = ymd(), h = jstHour();
    const rows = NAMES.map(n => {
      const m = state.members[n], sc = m.sched;
      const cells = [0, 1, 2].map(i => {
        const key = sc.slots[i], A = ACTIONS[key];
        const done = sc.done[i] && sc.active;
        const now = sc.active && !done && sc.day === t && h >= SLOT_TIMES[i];
        return '<button class="tc-slot' + (done ? ' done' : '') + (now ? ' now' : '') + '" data-slot="' + n + ':' + i + '"' + (done ? ' disabled' : '') + '>' +
          '<span class="s">' + SLOT_NAMES[i] + '</span><span class="a">' + (done ? '✓ ' : '') + A.icon + ' ' + A.label + '</span></button>';
      }).join('');
      return '<div class="tc-sched-row"><div class="tc-sched-who"><i>' + META[n].emoji + '</i>' + n + '</div>' + cells + '</div>';
    }).join('');
    const active = NAMES.some(n => state.members[n].sched.active);
    const nextTxt = active ? '지난 칸은 자동으로 정산돼요' : '칸을 누르면 오늘 일과가 시작돼요';
    return '<div class="tc-sec"><div class="tc-sec-h"><b>📅 오늘의 일과</b><span>' + nextTxt + '</span>' +
      '<div class="r"><button class="tc-mini-btn" onclick="TeamCare.recommend()">✨ 추천</button></div></div>' +
      rows +
      '<div class="tc-sched-foot"><span class="hint">오전 10:00 · 오후 15:00 · 저녁 21:00에 결과가 쌓여요</span></div></div>';
  }

  function badgesHtml() {
    const earned = BADGES.filter(b => state.badges[b.id]);
    const locked = BADGES.filter(b => !state.badges[b.id]).slice(0, 4);
    const list = earned.concat(locked);
    return '<div class="tc-sec"><div class="tc-sec-h"><b>🏅 성장 배지</b><span>' + earned.length + '/' + BADGES.length + ' 달성</span><div class="r"><button class="tc-mini-btn" onclick="TeamCare.summary()">주간 요약</button></div></div>' +
      '<div class="tc-badges">' + (list.length ? list.map(b => {
        const on = !!state.badges[b.id];
        return '<div class="tc-badge' + (on ? '' : ' lock') + '"><span class="ic">' + b.ic + '</span><span class="nm">' + b.nm + '</span></div>';
      }).join('') : '<div class="tc-week-t">아직 배지가 없어요. 첫 지시를 내려 보세요!</div>') + '</div></div>';
  }

  function weekHtml() {
    const days = [];
    for (let i = 6; i >= 0; i--) days.push(shiftDay(ymd(), -i));
    const vals = days.map(d => (state.logs[d] || {}).a || 0);
    const max = Math.max(1, Math.max.apply(null, vals));
    const totalA = vals.reduce((a, b) => a + b, 0);
    const totalLv = days.reduce((a, d) => a + ((state.logs[d] || {}).lv || 0), 0);
    const totalEv = days.reduce((a, d) => a + ((state.logs[d] || {}).ev || 0), 0);
    const best = NAMES.slice().sort((a, b) => avgStats(state.members[b]) - avgStats(state.members[a]))[0];
    return '<div class="tc-sec"><div class="tc-sec-h"><b>📈 이번 주 성장</b><span>' + totalA + '번 지시 · Lv업 ' + totalLv + '</span></div>' +
      '<div class="tc-week">' + vals.map(v => '<i class="' + (v ? '' : 'zero') + '" style="height:' + Math.max(4, v / max * 100) + '%"></i>').join('') + '</div>' +
      '<div class="tc-week-l">' + days.map(d => '<span>' + d.slice(8) + '일</span>').join('') + '</div>' +
      '<div class="tc-week-t">이벤트 <b>' + totalEv + '회</b> · 지금 가장 큰 멤버는 <b>' + best + '</b> (평균 ' + Math.round(avgStats(state.members[best])) + ')</div></div>';
  }

  function reportHtml() {
    if (!state.pendingReport || !state.pendingReport.length) return '';
    const items = state.pendingReport.slice(-6);
    return '<div class="tc-report"><div class="rt">📋 일과 정산 — 이만큼 자랐어요</div>' +
      items.map(l => '<div class="rl">' + esc(l) + '</div>').join('') +
      '<button class="rbtn" onclick="TeamCare.clearReport()">확인했어요</button></div>';
  }

  function renderAll() {
    build();
    paintHud();
    paintSena();
    paintRow();
    const rep = document.getElementById('tc-report');
    if (rep) rep.innerHTML = reportHtml();
    paintDetail();
    const sch = document.getElementById('tc-sched');
    if (sch) sch.innerHTML = schedHtml();
    const bd = document.getElementById('tc-badges');
    if (bd) bd.innerHTML = badgesHtml();
    const wk = document.getElementById('tc-week');
    if (wk) wk.innerHTML = weekHtml();
  }

  /* ───────── 액션 ───────── */
  function act(key) {
    const name = state.sel, m = state.members[name], A = ACTIONS[key];
    if (!A) return;
    if (A.ap > state.ap) { toast('오늘 지시 포인트를 다 썼어요'); return; }
    const used = m.today.byAction[key] || 0;
    if (used >= A.daily) { toast('오늘은 ' + A.label + '은 여기까지예요'); return; }
    if (A.ap > 0 && m.cond <= 2) { toast('컨디션이 바닥이에요. 먼저 휴식!'); return; }
    if (A.ap > 0) state.ap -= A.ap;
    const r = applyAction(name, key);
    // 반응
    const line = lineFor(name, key, m.lv);
    const card = document.querySelector('[data-card="' + name + '"]');
    if (card) {
      const portrait = card.querySelector('.tc-portrait');
      if (portrait) {
        const old = portrait.querySelector('.tc-say'); if (old) old.remove();
        const say = document.createElement('div');
        say.className = 'tc-say';
        say.textContent = '“' + line + '”';
        portrait.appendChild(say);
        setTimeout(function () { if (say.parentNode) say.remove(); }, 3200);
      }
      const plus = document.createElement('div');
      plus.className = 'tc-up';
      const gk = Object.keys(r.gains || {});
      plus.textContent = gk.length ? gk.map(k => STAT_SHORT[k] + ' +' + r.gains[k]).join(' · ') : '+' + r.moodD + ' 기분';
      card.appendChild(plus);
      setTimeout(function () { plus.remove(); }, 1500);
    }
    // 즉시 저장/그리기
    paintValues();
    checkRelief(name);
    evaluateBadges(true);
    save();
    checkGoal();
    // 이벤트 확률
    if (state.total.actions % 3 === 0) setTimeout(function () { maybeEvent(0.42); }, 650);
    if (r.ups) setTimeout(showNextLvUp, 450);
  }

  function checkRelief(name) {
    const m = state.members[name];
    if (m.today.relief) return;
    if (m.today.actions >= 2 && m.mood >= 75) {
      if (grantRelief(name)) {
        const d = document.getElementById('tc-detail');
        if (d) paintDetail();
        state.logs[ymd()] = state.logs[ymd()] || blankLog();
        evaluateBadges(true);
        save();
      }
    }
  }

  function select(name) {
    if (NAMES.indexOf(name) < 0) return;
    state.sel = name;
    save();
    paintSena();
    $$('.tc-card').forEach(c => c.classList.toggle('sel', c.getAttribute('data-card') === name));
    paintDetail();
    const body = document.getElementById('tc-body');
    const detail = document.getElementById('tc-detail');
    if (body && detail) {
      const r = detail.getBoundingClientRect();
      if (r.bottom > window.innerHeight - 40) {
        detail.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }
  }

  function cycleSlot(name, i) {
    const m = state.members[name], sc = m.sched;
    if (sc.done[i] && sc.active) { toast('이미 정산된 칸이에요'); return; }
    const cur = SCHED_KEYS.indexOf(sc.slots[i]);
    sc.slots[i] = SCHED_KEYS[(cur + 1) % SCHED_KEYS.length];
    sc.active = true;
    sc.day = ymd();
    const A = ACTIONS[sc.slots[i]];
    save();
    const settled = settleSchedule(false, false);
    const mine = settled.filter(o => o.name === name);
    if (mine.length) {
      const g = mine.map(o => gainText(o.gains).replace(' · ', '')).join(' ');
      toast(name + ' ' + SLOT_NAMES[i] + ' 지시 완료' + (g ? ' · ' + g : ''));
    } else {
      toast(name + ' ' + SLOT_NAMES[i] + ' · ' + A.icon + ' ' + A.label + ' → ' + SLOT_TIMES[i] + ':00에 정산');
    }
    renderAll();
    if (settled.length) syncOffice();
  }

  function recommend() {
    const map = { know: 'study', vit: 'exercise', work: 'work', crea: 'read', comm: 'talk', focus: 'work' };
    NAMES.forEach(n => {
      const m = state.members[n], sc = m.sched;
      if (sc.done.some(Boolean) && sc.active) return; // 이미 진행 중이면 건드리지 않음
      const sorted = STAT_KEYS.slice().sort((a, b) => m.stats[a] - m.stats[b]);
      sc.slots = sorted.slice(0, 3).map(k => map[k]);
      sc.active = true;
      sc.day = ymd();
      sc.done = [false, false, false];
    });
    save();
    const out = settleSchedule(false, false);
    toast('✨ 다섯 명의 오늘 일과를 짰어요');
    renderAll();
    evaluateBadges(true);
    if (out.length) syncOffice();
  }

  /* ───────── 열기/닫기 ───────── */
  function open() {
    if (!state) state = load();
    rollover();
    if (state.lastOpenDay !== ymd()) {
      // 방문 기록 (연속 접속)
      state.lastOpenDay = ymd();
      save();
    }
    build();
    state.sel = state.sel || '미카';
    ui.root.classList.add('open');
    document.body.style.overflow = 'hidden';
    renderAll();
    syncOffice();
    const first = state.total.actions === 0 && !state.pendingReport.length;
    if (first) toast('👑 세나 대표, 첫 지시를 내려 보세요');
    evaluateBadges(false);
    // 첫 방문/오랜만 이벤트
    setTimeout(function () { maybeEvent(first ? 0 : 0.35); }, 700);
  }
  function close() {
    if (!ui.root) return;
    ui.root.classList.remove('open');
    document.body.style.overflow = '';
    if (jelly) { jelly.stop(); if (jelly.ov && jelly.ov.parentNode) jelly.ov.remove(); jelly = null; }
    $$('.tc-event', ui.sheet).forEach(n => n.remove());
    eventOpen = false;
    lvQueue = [];
    $$('.tc-lvup', ui.sheet).forEach(n => n.remove());
    save();
    syncOffice();
  }

  function clearReport() {
    state.pendingReport = [];
    save();
    const rep = document.getElementById('tc-report');
    if (rep) rep.innerHTML = '';
  }
  function summary() {
    // 주간 요약으로 스크롤
    const wk = document.getElementById('tc-week');
    if (wk) {
      wk.scrollIntoView({ behavior: 'smooth', block: 'center' });
      wk.style.transition = 'box-shadow .4s';
      wk.style.boxShadow = '0 0 0 3px rgba(246,168,190,.35)';
      setTimeout(function () { wk.style.boxShadow = ''; }, 1400);
    }
  }

  /* ───────── 초기화 ───────── */
  function init() {
    state = load();
    rollover();
    state.lastOpenDay = state.lastOpenDay || ymd();
    save();
    // 아트 프리로드
    NAMES.forEach(n => { [1, 2, 3].forEach(a => { const im = new Image(); im.src = 'game/art/' + ART_KEY[n] + '-' + a + '.jpg?v=' + ART_VER; }); });
    ensureStrip();
    paintStrip();
    syncOffice();
    // 매 10분: 일과 정산/기분 감소를 화면에 반영
    setInterval(function () {
      if (!state) return;
      settleSchedule(false, false);
      if (ui.root && ui.root.classList.contains('open')) {
        paintValues();
        const rep = document.getElementById('tc-report');
        if (rep) rep.innerHTML = reportHtml();
        const sch = document.getElementById('tc-sched');
        if (sch) sch.innerHTML = schedHtml();
      }
      paintStrip();
    }, 600000);
  }

  window.TeamCare = {
    open: open, close: close, select: select, act: act, play: openJelly,
    recommend: recommend, clearReport: clearReport, summary: summary,
    memberLv: memberLv, relief: relief, count: badgeCount,
    cycleSlot: cycleSlot,
  };

  // 카드/슬롯 위임 (동적 DOM)
  document.addEventListener('click', function (e) {
    const slot = e.target.closest && e.target.closest('[data-slot]');
    if (slot) {
      const p = slot.getAttribute('data-slot').split(':');
      cycleSlot(p[0], Number(p[1]));
    }
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
