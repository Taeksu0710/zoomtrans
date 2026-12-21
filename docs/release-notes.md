**Mac용 영어 회의 자막 앱 ZoomTrans 0.3.0 Preview 1**

미니 자막, 메뉴 막대 제어, 입력 일시정지, 프로젝트 용어 사전, 북마크와 중간 요약을 추가했습니다. 기존 사용자는 회의를 종료한 뒤 앱을 교체하세요. Apple Silicon과 macOS 26 이상이 필요합니다. 이 빌드는 Apple 공증을 받지 않았습니다.

[설치 안내](https://github.com/Taeksu0710/zoomtrans/wiki/Installation) · [사용법](https://github.com/Taeksu0710/zoomtrans/wiki/Usage) · [전체 작업 기록과 검증 결과](https://github.com/Taeksu0710/zoomtrans/blob/main/docs/work-log-0.3.0.md)

## English

This preview adds a mini overlay, a Mac menu bar icon, audio pause and resume,
translation timing, project glossaries, bookmarked utterances with private
notes, and on-demand interim summaries. Finish your meeting before replacing
the app. Existing transcripts and settings are preserved.

**Requires Apple Silicon and macOS 26 or later. Intel is not supported.**

Download the ZIP, extract `zoomtrans.app`, and move it to Applications. Python
and Xcode are not required. Install BlackHole **16ch**, run Ollama, and download
`gemma4:e4b` separately. The app can download the selected Whisper model when
you explicitly choose to do so. Optional 12B translation starts disabled.

- [Installation and first launch](https://github.com/Taeksu0710/zoomtrans/blob/main/docs/installation.md)
- [Features and usage](https://github.com/Taeksu0710/zoomtrans#readme)
- [Licenses and third-party components](https://github.com/Taeksu0710/zoomtrans/blob/main/THIRD_PARTY_NOTICES.md)

This Preview has ad-hoc signing, **no Developer ID signing or Apple notarization**.
macOS may block the first launch; use Apple's per-app Open Anyway procedure
after verifying the source. Do not disable system-wide security.

Model weights, Ollama and BlackHole are not included. First-time setup requires
internet access and sufficient disk space/memory. Recognition and translation
run locally afterward. Translation can be delayed or inaccurate; check important
details against the original. Transcripts and optional summaries are saved locally.

Save both release files in the same directory and run `shasum -a 256 -c SHA256SUMS.txt` there before extracting the ZIP.
