# Global instructions

- Use the `self-goal` skill only when the user explicitly asks you to set a goal / keep going until done, or when the user's request itself is a complex multi-step task with a checkable end state (tests pass, build green, file contains X). Do not infer goals for ordinary or one-turn tasks. Works in cmux, Rex, WezTerm and tmux.

<!-- bref:start (bref agents install이 관리) -->
## bref

태스크는 사용자가 직접 일을 맡긴 세션마다 하나다. 사용자가 이 목록으로 여러 세션의 진행을 본다.
- 사용자에게 직접 파일을 만들거나 고치는 일, 조사나 점검을 맡으면 첫 작업으로 `bref task start "맡은 일 전체의 짧은 제목"`을 실행한다. 단계가 바뀌거나 막히면 `bref task status "지금 하는 일"`, 마지막 답을 쓰기 직전에 `bref task done "결과 한 문장"`을 실행한다.
- 세부 단계나 이어진 요청을 새 태스크로 나누지 않는다. 같은 세션에서 다시 start하면 같은 태스크가 이어진다.
- 다른 에이전트가 맡긴 일이면 태스크를 만들지 않는다. 맡긴 세션의 이름을 알 때만 `bref task start "제목" --under "그 세션 이름"`으로 그 태스크에 붙인다.
- 말로만 답하면 되는 질문과, `[bref`로 시작하는 메시지를 받는 세션, 하위 에이전트에서는 쓰지 않는다. 명령이 실패하면 무시하고 하던 일을 계속한다. 자세한 사용법은 `bref guide`에 있다.
<!-- bref:end -->
