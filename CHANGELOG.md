# v1.1.1

- Fixed a Scaleform class reference that could leave Books, Characters and Bestiary blank in EN/RU, FR/ES/DE and CN.
- Published full GitHub ZIPs with the fix for those editions. IT/PL keeps its previously verified archive.

# S+TTS Reader 1.1

- Supports the Steam DX12 build of The Witcher 3 5.02 with TW3SE 1.4.3.
- Adds three interchangeable editions with offline narration in English, Russian, French, Spanish, German or Simplified Chinese.
- Fixes a stall when switching from English to the Russian voice model in a running reader.
- Keeps checking voice readiness when the game log is unavailable. Reports missing or inaccessible logs in the player, supports a custom log path and resumes receiving events when the file is available again.
- Highlights the current sentence during narration. Search matches remain gold while playback highlighting is visible.
- Starts reading from buffered audio and continues as more becomes available. The Chinese edition uses the tested FP32 Kokoro model.
- Adds a short gap between synthesized sentences and keeps playback position when the buffer is extended.
- Reopens the book window with P and keeps audio playing in the background. Removes the old diagnostic prefix from book titles.
- Retains supported preferences when updating or switching editions, with rollback on installation errors.
