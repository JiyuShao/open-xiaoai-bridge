# 常驻对话记录与 Hermes 联动首版

Status: ready-for-agent
Design: confirmed
Execution: software-complete; silent-local-and-server-validated (2026-10-31); production-enabled (2026-11-01)

## Problem Statement

用户希望无需逐次开启会议，就能让音箱附近的谈话持续形成可回顾的记录，并按自然日查询“今天聊了什么”“昨天做了哪些决定”。当前 Bridge 能接收音频、运行 VAD 和 ASR，也能与小爱豆包 Hermes 对话，但没有独立的常驻记录、可恢复转写队列、按日文件归档或记录查询工具。

如果把所有转写实时推送给 Hermes，默认聊天上下文会持续膨胀，环境谈话会污染普通聊天记忆，Hermes 故障还可能影响采音。记录中的“明天记得关灯”也不能被误当成设备操作或提醒创建请求。

## Solution

Bridge 作为事实记录系统，独立消费音频，完成 VAD 分段、本地 ASR、说话人标签、缺口标记和按自然日持久化。Hermes 继续使用 `xiaoai-doubao` profile，但常驻记录分析使用独立的 `agent:xiaoai-doubao:ambient-recording` session；默认聊天继续使用默认 session。

用户明确询问记录时，Hermes 通过已有 `xiaoai-bridge` 的只读记录工具查询本地文件，生成带内部引用依据的口语化回答。每天 00:10（Asia/Shanghai）由 Bridge 创建前一天的日报任务，Hermes 负责理解和生成日报，Bridge 负责调度、保存、失败补偿和版本管理。后台日报不播报，不执行小爱、Home Assistant、提醒、场景或自动化动作。

首版采用按自然日的 JSONL、Markdown 和任务状态文件，不引入数据库或独立索引。音频保留七天；原始转写、机器修正、人工修正、日报和日报版本保留一年。

## User Stories

1. As a household member, I want the Bridge to keep recording nearby speech without starting a meeting each time, so that ordinary conversations can be reviewed later.
2. As a household member, I want speech to be split into identifiable voice segments, so that silence is not stored as continuous audio.
3. As a household member, I want each segment to retain its observation time, so that I can understand when a conversation happened.
4. As a household member, I want the system to mark observable interruptions and uncertain recognition, so that an incomplete record is not presented as complete.
5. As a household member, I want a local ASR queue to survive slow recognition and process restarts, so that saved audio is not silently lost.
6. As a household member, I want daily records to use my Asia/Shanghai natural-day boundary, so that late-night conversations appear under the expected date.
7. As a household member, I want machine speaker labels to remain consistent within a day when possible, so that a conversation can be followed.
8. As a household member, I want to correct speaker labels and text directly, so that later queries use the corrected layer while the original evidence remains available.
9. As a household member, I want audio to expire after seven days, so that sensitive recordings do not accumulate indefinitely.
10. As a household member, I want text and reports to remain for one year, so that I can review older decisions without retaining old audio.
11. As a household member, I want to ask the XiaoAI Doubao assistant what was discussed on a date, so that I can review conversations by voice.
12. As a household member, I want to search records by time range, keyword, or machine speaker label, so that I can find a relevant conversation without reading every file.
13. As a household member, I want the assistant to return the latest report version by default, so that late ASR results and corrections are reflected.
14. As a household member, I want older report versions to remain available, so that I can compare the effect of late recognition or correction.
15. As a household member, I want answers to use natural spoken references such as “有人提到” and “另一位参与者”, so that the result sounds natural through XiaoAI.
16. As a household member, I want the assistant to avoid treating machine labels as real identities, so that uncertain speaker recognition is not overstated.
17. As a household member, I want every important claim to have an internal time and segment reference, so that the answer can be traced back to source text.
18. As a household member, I want ordinary chat to avoid reading ambient records unless I explicitly ask about them, so that unrelated conversations remain private.
19. As a household member, I want daily reports to use the same `ambient-recording` analysis session, so that report generation has a stable Hermes context without polluting ordinary chat.
20. As a household member, I want the report task to run at 00:10 without speaking through the speaker, so that overnight processing is quiet.
21. As a household member, I want a Hermes outage to leave a persistent pending report task, so that the report can be generated after recovery.
22. As a household member, I want pending reports to be processed from the oldest date forward, so that a long outage is repaired predictably.
23. As a household member, I want a late transcript or correction to produce a new report version, so that the report remains reproducible.
24. As a household member, I want a lost Hermes session to be reconstructible from local text, so that the session is not the source of truth.
25. As a household member, I want a failed query or unavailable report to be stated clearly, so that the assistant does not guess from stale summaries.
26. As a household member, I want decisions, reminders, and follow-up items found in a conversation to remain text only, so that ambient speech never triggers an external action.
27. As a maintainer, I want record tools to be read-only and scoped to the record root, so that Hermes cannot access arbitrary files or device controls.
28. As a maintainer, I want the recording path to continue when Hermes is unavailable, so that analysis outages do not become recording outages.
29. As a maintainer, I want the feature to run in a mock and silent environment, so that development does not wake the household or alter production services.
30. As a maintainer, I want the system to report storage and file-scan behavior over a year of records, so that a future index can be added only when evidence requires it.

## Implementation Decisions

- Bridge is the fact-recording system. It owns audio consumption, VAD segmentation, local ASR, segment identity, observation time, machine speaker labels, uncertainty markers, interruption gaps, retention and durable task state.
- Hermes is the record-analysis system. It owns natural-language querying, oral phrasing and report generation. It does not own ambient recording and does not receive an unbounded live audio stream.
- The existing audio broadcast/reader mechanism is extended with an independent recording consumer. KWS and conversational VAD must not determine whether a saved segment is retained.
- A segment is persisted before ASR processing. ASR work is idempotent and recoverable; a restart may resume pending work without silently dropping a persisted segment or duplicating its final record.
- The local ASR output is stored with observation time, segment identifier, text, machine speaker label when available, uncertainty markers, processing status and an optional audio reference.
- The first version uses a per-natural-day file layout. It stores structured JSONL facts, readable Markdown reports, report versions and a durable report-job state file. It does not introduce SQLite or another database.
- Query tools scan the relevant date files and text in the first version. An index is a later measured optimization, not a prerequisite.
- The default timezone for day boundaries and the 00:10 scheduler is Asia/Shanghai. The system records observation time separately from any source timestamp it cannot prove exists.
- Audio segments and their context are retained for seven days. Original text, machine corrections, direct human corrections, reports, report versions and processing metadata are retained for one year unless the user deletes them.
- Speaker labels are daily machine clustering hints. They are not stable identities, are not promised across days and are described orally with vague participant language by default.
- Direct human edits write a correction layer while preserving the original ASR. A changed segment marks affected reports stale and schedules a new report version without requiring another confirmation dialog.
- Hermes uses the existing `xiaoai-doubao` profile. Ordinary chat uses its default session; all ambient reports share `agent:xiaoai-doubao:ambient-recording`. Background report calls must not write to the ordinary chat session or trigger automatic playback.
- Report generation is scheduled at 00:10 for the previous natural day. The local record files are the source of truth; the analysis session is context only. A short report digest may be retained in the analysis session, while complete reports and source records remain local.
- Report input is reduced locally before analysis: adjacent short segments are compacted, short-window exact duplicate ASR rows are removed from the request, and small days use one final request. Long days use reusable fingerprinted batch summaries so unchanged batches are not sent to Hermes again; raw audio and source rows remain complete.
- A failed Hermes call creates or preserves a durable `pending` job. Retries use backoff, and recovery processes pending days from oldest to newest. A user may request a manual retry for a date.
- A late ASR result or correction marks the current report stale and produces a new version. The latest version is the default query result; older versions remain queryable for one year.
- Hermes receives record data only through read-only actions in the existing `xiaoai-bridge`: date query, time-range query, keyword search, speaker-label filter, report retrieval, version retrieval, context retrieval and processing-status/gap query.
- Record tools are scoped to the configured record root. They do not expose arbitrary files, audio directories, shell commands, device control, Home Assistant control, reminders, scenes or automations.
- Record analysis is opt-in by user intent. Ordinary chat does not automatically search ambient records. Query failure, missing reports and incomplete coverage are explicitly reported and never filled with guesses from stale context.
- Internal answer evidence retains time, machine label when available and segment identifier. Spoken answers translate those references into natural language and normally omit identifiers.
- Decisions, reminders and follow-up items found in records are historical text only. This feature never turns them into external actions.
- Existing production `xiaoai-ai`, Home Assistant and Hermes containers are reused. Implementation and validation begin with local, Mock and silent environments; no real speaker playback or production restart is part of this spec.

## Testing Decisions

- The primary acceptance seam is one end-to-end Bridge harness using a temporary record root, fake audio input, fake ASR and fake Hermes. It drives the public recording/query boundary and observes files, reports, statuses and returned spoken text.
- Tests assert external behavior: persisted facts, recovery, query results, report versions, session separation, retention and permission boundaries. They do not assert private helper calls or internal class layout.
- The recording harness covers speech segmentation, context retention, daily rollover, interruption gaps, persistence before ASR, duplicate prevention and restart recovery.
- ASR tests use deterministic fake transcripts and cover pending, completed, failed and retried work, including a late result arriving after a report exists.
- File-query tests cover date, time range, keyword, speaker-label and report-version filters, malformed or missing files, incomplete coverage and no-database operation.
- Hermes tests use a fake OpenAI-compatible endpoint and verify that report generation uses `ambient-recording`, ordinary chat history is unchanged, background jobs do not play audio and failed calls become recoverable pending jobs.
- Tool-boundary tests verify that the record tools cannot read outside the record root and cannot call native, Home Assistant, reminder or arbitrary-file operations.
- Retention tests use a controllable clock to verify seven-day audio cleanup and one-year text/report cleanup without waiting in real time.
- Existing native-wake and Bridge tests remain the regression suite. Tests that would connect a real device, production Bridge, production Hermes or real speaker remain out of scope for this phase.
- Acceptance evidence must distinguish Mock, real model service, Home Assistant and real-device results. Mock success is not evidence that a physical device completed an action.

## Out of Scope

- Real-time semantic observation of every segment by Hermes.
- Continuous streaming of raw audio to Hermes.
- Automatic execution of decisions, reminders, scenes, automations, Home Assistant calls or native XiaoAI commands extracted from records.
- Automatic daily cross-day speaker identity resolution or reliable person identification.
- Audio playback through Hermes or a general-purpose audio-file tool.
- A database, full-text index or web UI in the first version.
- Cloud ASR, cloud summarization or a second summarization model.
- Automatic report announcements.
- Changes to Home Assistant Recorder retention or existing device-history behavior.
- Production deployment, production container recreation, real speaker playback or firmware changes.

## Further Notes

Persistent storage has already been prepared under the existing 1Panel application data layout and mounted into the Bridge container. That mount alone does not enable recording. The current Bridge has audio readers, VAD, local ASR and an OpenAI-compatible conversation path, but it has no ambient recorder, durable segment queue or record query tools.

The implementation must preserve native wake behavior and explicitly verify any startup constraint changed by adding an ambient recording consumer. The source audio path does not currently prove an exact device-side timestamp, so reports must use observed receive time and disclose gaps or uncertainty.

The initial implementation should be split into tracer-bullet tickets after this spec. The first executable slice should prove durable recording and recovery with fake audio before Hermes report generation is connected.


2026-10-31 自动收尾：补齐原生Hermes分析ID的私有原子持久化/压缩轮换恢复，真实合成文本跨实例续接及服务器回归通过。2026-11-01 已获用户授权启用生产常驻记录；Bridge 使用本地 VAD/ASR 持久化到 `/data/ambient-recording`，后台日报不播报、不执行记录中的动作。证据与限制见 docs/automated-acceptance.md（项目根目录）及服务器安全备份。
