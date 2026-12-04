# scripts/

| File | Description |
|------|-------------|
| [`claude_to_markdown2.py`](claude_to_markdown2.py) | **Recommended.** Convert Claude Code sessions *and* claude.ai exports to greppable Markdown, one file per session. Main conversation only by default (your prompts and Claude's replies); switches add thinking, tools, agents, branches and more; regex filters export only matching sessions |
| [`claude_to_markdown.py`](claude_to_markdown.py) | The original Claude Code JSONL to Markdown converter, as shown in the demo video. Still works; unchanged |
| [`claude_ai_to_markdown.py`](claude_ai_to_markdown.py) | Convert a claude.ai (Claude chat app: web, desktop, mobile) data export (`conversations.json`) to greppable Markdown, one file per conversation, with regex filters. Still works with the same switches and output; it now uses `claude_to_markdown2.py`, which must be in the same folder |
| [`ollama_summarize_claude_markdown.py`](ollama_summarize_claude_markdown.py) | Summarize the Markdown sessions produced by `claude_to_markdown.py` using a local LLM via Ollama — one summary per session plus a consolidated digest, all offline |
| [`run_ollama_summarize_claude_markdown.ps1`](run_ollama_summarize_claude_markdown.ps1) | PowerShell wrapper for `ollama_summarize_claude_markdown.py`: writes each run to a new timestamped folder and saves the output to `log.txt` there, with model, parallel and resume options |

---

## claude_to_markdown2.py

### The problem

`claude_to_markdown.py` writes everything in a Claude Code session file as Prompt and Response headings: subagent conversations, slash-command output, compaction summaries and interruptions all look like your prompts. That's fine for finding something you remember, but it gets in the way when you (or an LLM) want to read or count the actual conversation between you and Claude. claude.ai exports needed a separate script with different switches.

### The solution

`claude_to_markdown2.py` handles both sources, detected automatically, and by default writes only the main conversation: your prompts and Claude's replies. Everything else is one switch away.

**What you get by default:**
- One `.md` file per session. Claude Code files keep the names `claude_to_markdown.py` uses (`YYYYMMDD-HHMM-<project>-<session-id>.jsonl.md`); claude.ai files are `YYYYMMDD-HHMM-<title>-<id8>.md`
- `# Prompt N` / `# Response N` headings with local timestamps. N counts only prompts you typed, and each Claude turn is one Response
- Claude Code header: session ID, title (your `/rename` title, else Claude Code's generated one), project, created and updated times
- The latest branch only, followed in order even when a file restarts its chain after a resume or compaction
- Lines the script adds itself start with `> [note]`, so they can't be mistaken for conversation:
  - `> [note] Interrupted by you.`
  - `> [note] You ran /model` (slash commands Claude didn't answer; ones it did answer, such as skills, are Prompts)
  - `> [note] You rejected Claude's Edit call and said:` followed by your words
  - `> [note] You answered Claude's question:` followed by your answers
  - `> [note] Context compacted here.`
- Side questions you asked while Claude kept working, under `# Side questions`
- claude.ai: text you pasted (`## Pasted text`), and attachment, file, image and document names
- Duplicate copies of a session (for example from backups of `~/.claude/projects`) are reduced to the largest copy

**Switches add:**

| Switch | Adds |
|--------|------|
| `--thinking` | Claude's thinking (newer Claude Code versions save only a placeholder for many thinking blocks, so this can be patchy) |
| `--tools` | Tool calls and results |
| `--attachments` | claude.ai: attached files' text |
| `--system` | Injected prompts, slash-command output, system reminders, meta text |
| `--branches` | Earlier versions from edits, retries and rewinds, under `# Other branches` |
| `--agents` | Claude Code: subagent conversations, under `# Agents` (`# Agent Prompt` is the task Claude gave the agent) |
| `--compactions` | Claude Code: the full compaction summaries Claude wrote, in a fenced block after a `> [note]` line. A summary that starts a file is always written, since it may be the only record of what came before |
| `--all` | All of the above |

**Filters** work as in `claude_ai_to_markdown.py` below: `--name`, `--chat`, `--detail`, `--any` and `--empty` (claude.ai only), with `--scope` and `--case-sensitive`.

### Requirements

- Python 3.10+
- No third-party dependencies (stdlib only)

### Usage

```bash
# Claude Code: every session under the projects folder
python scripts/claude_to_markdown2.py ~/.claude/projects/ -o ./claude-history/

# claude.ai export (conversations.json, its folder, or the .zip)
python scripts/claude_to_markdown2.py export/conversations -o ./claude-ai-history/

# Both at once, into one folder
python scripts/claude_to_markdown2.py ~/.claude/projects/ export/conversations -o ./all-history/

# Everything: thinking, tools, agents, branches, compaction summaries...
python scripts/claude_to_markdown2.py ~/.claude/projects/ -o ./claude-history-full/ --all

# Sessions where a prompt or reply mentions TypeScript; list only
python scripts/claude_to_markdown2.py ~/.claude/projects/ --chat typescript --dry-run
```

### CLI reference

```
usage: claude_to_markdown2 [-h] [-o OUTPUT] [--name NAME] [--chat CHAT]
                           [--detail DETAIL] [--any ANY] [--empty {any,all}]
                           [--case-sensitive] [--scope {output,noweb,all}]
                           [--thinking] [--tools] [--attachments] [--system]
                           [--branches] [--agents] [--compactions] [--all]
                           [--search-result-text] [--no-escape-angles]
                           [--dry-run]
                           input [input ...]

positional arguments:
  input                 claude.ai: conversations.json, a folder containing it,
                        or the .zip; Claude Code: .jsonl files or folders to
                        search

options:
  -o, --output OUTPUT   Output folder (default: ./YYYYMMDD-claude-markdown)
  --dry-run             List matching sessions; write nothing

filters (regex search; AND-ed; whole sessions):
  --name NAME           Title must match
  --chat CHAT           A prompt or reply must match
  --detail DETAIL       Thinking, tool call/result, attachment, system text,
                        agent or compaction text must match
  --any ANY             Title, chat or detail must match
  --empty {any,all}     claude.ai only: conversations with empty messages
                        (kept by the export with no content): any = at least
                        one, all = every message
  --case-sensitive      Match case (default: ignore case)
  --scope {output,noweb,all}
                        What the filters search: output = only what gets
                        written (default); noweb = everything except web
                        search page text; all = everything

what to add to the main conversation:
  --thinking            Claude's thinking (when saved)
  --tools               Tool calls and results
  --attachments         claude.ai: attached files' text (file names and text
                        you pasted are always shown)
  --system              System text: injected prompts, slash-command output,
                        reminders, meta text
  --branches            Other branches from edits, retries and rewinds
  --agents              Claude Code: subagent conversations
  --compactions         Claude Code: full compaction summaries (default: a
                        one-line note, except a summary that starts a file,
                        which is always written)
  --all                 All of the above
  --search-result-text  claude.ai: full page text of web search results (not
                        part of --all)
  --no-escape-angles    Keep < and > as-is in chat text (default: \< \> so
                        Markdown viewers show them)
```

### Notes on the Claude Code format

- Each session file is a chain of entries (`uuid` → `parentUuid`). Besides your prompts and Claude's replies it holds tool results (stored as user entries), slash-command and meta text, compaction summaries (written by Claude but stored as user entries), and, in older versions, subagent entries marked `isSidechain`. Newer versions put each subagent in `<session-id>/subagents/agent-<id>.jsonl`.
- Side-question agent files start with a copy of the main conversation; only their own entries are written.
- Claude Code's own housekeeping agents (compaction, prompt suggestions) are skipped.
- Unlike `claude_to_markdown.py`, text is not de-escaped a second time, so backslashes in code come out as Claude wrote them.

---

## claude_to_markdown.py

**Demo video:** [Search Your Claude Code Sessions Offline | JSONL to Markdown](https://www.youtube.com/watch?v=RP_PrUr5TmI)

https://www.youtube.com/watch?v=RP_PrUr5TmI

### The problem

Claude Code stores every conversation as a JSONL file on disk (typically under `~/.claude/projects/`). These files are not human-readable as-is. Searching across sessions, reviewing past work, or sharing a conversation requires opening raw JSON — which is tedious.

### The solution

`claude_to_markdown.py` converts those JSONL files into clean Markdown, one `.md` file per session. The output files are named with a timestamp and project prefix so they sort chronologically and are immediately browsable in VS Code (or any editor with Markdown support).

**What you get:**
- One `.md` file per Claude Code session
- Files named `YYYYMMDD-HHMM-<project>-<session-id>.jsonl.md` for easy sorting
- Each prompt/response pair rendered under numbered `# Prompt N` / `# Response N` headings with local timestamps
- Session ID and custom title at the top of each file
- Works on a single file, a project directory, or your entire Claude projects tree

### Requirements

- Python 3.7+
- No third-party dependencies (stdlib only)

### Usage

```bash
# Convert all sessions under your Claude projects directory
python scripts/claude_to_markdown.py ~/.claude/projects/ -o ./claude-history/

# Convert a single session file
python scripts/claude_to_markdown.py path/to/session.jsonl -o ./output/

# Only convert sessions from the last 7 days
python scripts/claude_to_markdown.py ~/.claude/projects/ --days 7 -o ./output/

# Disable automatic prefixes (timestamp and project name)
python scripts/claude_to_markdown.py ~/.claude/projects/ --no-prefix-timestamp --no-prefix-project
```

### CLI reference

```
usage: claude_to_markdown [-h] [--output OUTPUT] [--no-prefix-timestamp]
                           [--no-prefix-project] [--days N] [--include-untimed]
                           paths [paths ...]

positional arguments:
  paths                 JSONL files or directories to convert (directories are
                        searched recursively)

optional arguments:
  --output, -o          Output directory (default: place .md files next to source)
  --no-prefix-timestamp Disable timestamp prefix on output filenames
  --no-prefix-project   Disable project-name prefix on output filenames
  --days N              Only process files modified within the last N days
  --include-untimed     Include sessions with no timestamp (skipped by default)
```

---

## claude_ai_to_markdown.py

### The problem

claude.ai (the web, desktop and mobile chat app) can export all of your data: Settings → Privacy → Export data. The export arrives as a manifest of zip files, and your chats are all in one `conversations.json`, which can run to hundreds of megabytes. It's hard to search, and reading a conversation means picking through nested JSON: content blocks, thinking, tool calls, branches from edits and retries.

Claude Code sessions are not in this export; use `claude_to_markdown2.py` (or `claude_to_markdown.py`) for those. `claude_to_markdown2.py` also handles this export, with the main conversation only by default; this script keeps its own switches and include-everything defaults, and needs `claude_to_markdown2.py` in the same folder.

### The solution

`claude_ai_to_markdown.py` turns `conversations.json` into one Markdown file per conversation, ready to grep or browse in VS Code. Filters let you export only the conversations you're looking for.

**What you get:**
- One `.md` file per conversation, named `YYYYMMDD-HHMM-<title>-<id8>.md` (local time; `<id8>` is the first 8 characters of the conversation ID; untitled chats use `untitled`)
- Conversation ID, title, created/updated times and message counts at the top of each file
- `# Prompt N` / `# Response N` headings with local timestamps, like `claude_to_markdown.py`
- Thinking, tool calls and results, attachments and injected system prompts under `## ` subheadings; each can be left out
- The latest branch in order, then any earlier branches (from edits and retries) under `# Other branches`
- Images, uploaded files and documents are listed by name; their contents aren't in the export
- Messages the export kept as metadata only are marked `(empty in the export)`

**Filters** select whole conversations, never parts. Each is a regex *search* (plain words work as-is, no `.*` needed), and case is ignored unless `--case-sensitive`. When you give several, a conversation must match all of them.

By default the filters search only what gets written, so every match is in the output: the `--no-…` switches and `--main-only` narrow the search too. `--scope` widens it:

| `--scope` | Searches |
|-----------|----------|
| `output` (default) | Only what gets written |
| `noweb` | Everything except web search page text: thinking, tools, attachments, system prompts and all branches, even when left out of the output |
| `all` | Everything, including web search page text |

Use whole-word patterns such as `\b(cats|dogs)\b` to avoid matches inside longer words (`copycats`, `watchdogs`).

| Filter | Matches |
|--------|---------|
| `--name` | Conversation title |
| `--chat` | Your prompts and Claude's replies |
| `--detail` | Thinking, tool calls and results, attachments, file names, injected system prompts |
| `--any` | Title, chat or detail |
| `--empty any\|all` | Conversations with at least one empty message (`any`) or only empty messages (`all`) |

### Requirements

- Python 3.10+
- No third-party dependencies (stdlib only)

### Usage

```bash
# Convert everything (input can be conversations.json, its folder, or conversations-000.zip)
python scripts/claude_ai_to_markdown.py export/conversations -o ./claude-ai-history/

# Conversations mentioning a phrase anywhere
python scripts/claude_ai_to_markdown.py export/conversations -o ./out/ --any "veggie burger"

# Titles mentioning veggie burger that have a prompt or reply mentioning ketchup
python scripts/claude_ai_to_markdown.py export/conversations -o ./out/ --name "veggie burger" --chat ketchup

# List matches without writing anything
python scripts/claude_ai_to_markdown.py export/conversations --any "veggie burger" --dry-run

# Find conversations the export kept with every message empty
python scripts/claude_ai_to_markdown.py export/conversations --empty all --dry-run

# Prompts and replies only
python scripts/claude_ai_to_markdown.py export/conversations -o ./out/ --no-thinking --no-tools --no-system
```

### CLI reference

```
usage: claude_ai_to_markdown [-h] [-o OUTPUT] [--name NAME] [--chat CHAT]
                             [--detail DETAIL] [--any ANY] [--empty {any,all}]
                             [--case-sensitive] [--scope {output,noweb,all}]
                             [--no-thinking] [--no-tools] [--no-attachments]
                             [--no-system] [--search-result-text]
                             [--main-only] [--no-escape-angles] [--dry-run]
                             input

positional arguments:
  input                 conversations.json, a folder containing it, or the
                        export .zip

options:
  -o, --output OUTPUT   Output folder (default: ./YYYYMMDD-claude-ai-markdown)
  --dry-run             List matching conversations; write nothing

filters (regex search; AND-ed; whole conversations):
  --name NAME           Conversation title must match
  --chat CHAT           A prompt or reply must match
  --detail DETAIL       Thinking, tool call/result, attachment, file name or
                        injected prompt must match
  --any ANY             Title, chat or detail must match
  --empty {any,all}     Only conversations with empty messages (kept by the
                        export with no text, blocks, attachments or files):
                        any = at least one, all = every message
  --case-sensitive      Match case (default: ignore case)
  --scope {output,noweb,all}
                        What the filters search: output = only what gets
                        written (default); noweb = everything except web
                        search page text; all = everything

what to include in the Markdown:
  --no-thinking         Leave out thinking blocks
  --no-tools            Leave out tool calls and results
  --no-attachments      Leave out attachment text
  --no-system           Leave out injected system prompts
  --search-result-text  Include full page text of web search results (default:
                        title and link only)
  --main-only           Leave out other branches from edits and retries
  --no-escape-angles    Keep < and > as-is in chat text (default: \< \> so
                        Markdown viewers show them)
```

### Notes on the export format

- Strings need only standard JSON decoding; after that they're plain Markdown. No further unescaping is needed (it would damage code samples).
- Each message's content blocks are the source of truth. The message-level `text` field is derived: thinking and text joined, with tool blocks replaced by "This block is not supported on your current device yet." placeholders. The script ignores it.
- Conversations don't record which project they belong to, so projects can't be linked to chats.
- Output uses LF line endings; CRLF in pasted text is normalized to LF.

---

## ollama_summarize_claude_markdown.py

**Demo video:** [SUMMARIZE your CLAUDE CODE Project Sessions — Offline, Local LLM](https://www.youtube.com/watch?v=LKgIWWNlFcQ)


### The problem

Once you've converted your sessions to Markdown with `claude_to_markdown.py`, you may have dozens or hundreds of transcripts — far more than you can re-read. You want a short, faithful summary of each session, and a single overview across all of them, without sending any of that conversation history to a cloud service.

### The solution

`ollama_summarize_claude_markdown.py` summarizes those Markdown sessions entirely on your own machine using a local LLM via [Ollama](https://ollama.com/). It writes one `<basename>_summary.md` per input file and one `consolidated_summary.md` (with a table of contents) across the whole batch.

It uses a map-reduce strategy: each session is split into section-aware chunks (on the `# Prompt N` / `# Response N` headings), each chunk is summarized independently, and the chunk summaries are hierarchically combined into a final per-session summary. Small sessions that fit in a single model call skip straight to a single-pass summary. Each summary is organized under **Goal**, **Key Actions**, **Outcomes**, and **Open Items** headings, and is tuned to preserve concrete specifics (file names, commands, error messages, ticket/CVE numbers) rather than generalize them away.

**What you get:**
- One `<basename>_summary.md` per session, with a Goal / Key Actions / Outcomes / Open Items structure
- One `consolidated_summary.md` digest with a table of contents linking each session
- Everything runs locally — no conversation data leaves your machine
- Works on a single Markdown file or a whole folder of them

### Requirements

- Python 3.9+
- The [`requests`](https://pypi.org/project/requests/) library (`pip install requests`)
- A running [Ollama](https://ollama.com/) server with a model pulled (default: `gemma4:e4b-it-q8_0`)
- A workstation-class GPU with roughly 32 GB of VRAM is the calibration target for the default model and parallel settings; smaller setups can use a smaller model or lower `--parallel`

### Usage

```bash
# Summarize every Markdown session in a folder (writes to ./summaries)
python scripts/ollama_summarize_claude_markdown.py ./claude-history/

# Use a different Ollama model
python scripts/ollama_summarize_claude_markdown.py ./claude-history/ -m gemma4:e4b-it-q8_0

# Run several sessions concurrently (start Ollama with OLLAMA_NUM_PARALLEL >= 4)
python scripts/ollama_summarize_claude_markdown.py ./claude-history/ -p 4

# Skip sessions that already have a summary in the output directory
python scripts/ollama_summarize_claude_markdown.py ./claude-history/ --resume
```

### CLI reference

```
usage: ollama_summarize_claude_markdown.py [-h] [--output-dir OUTPUT_DIR]
                                           [--model MODEL] [--parallel PARALLEL]
                                           [--resume] [--diag-dir DIAG_DIR]
                                           path

positional arguments:
  path                  Path to a Claude markdown file or a folder of
                        .md/.txt/.markdown files

optional arguments:
  --output-dir, -o      Directory to write <basename>_summary.md files into
                        (default: ./summaries)
  --model, -m           Ollama model tag to use (default: gemma4:e4b-it-q8_0)
  --parallel, -p        Number of concurrent Ollama requests (default: 1).
                        Requires Ollama started with OLLAMA_NUM_PARALLEL >= N
  --resume              Skip any source file whose <basename>_summary.md
                        already exists in --output-dir
  --diag-dir            If set, write per-phase intermediate outputs for each
                        file into <diag-dir>/<input-basename>/, for inspecting
                        where details are dropped between phases
```

### Design notes

Lessons that shaped the script, useful if you're building your own local summarizer:

- **Keep `num_ctx` constant for the whole run.** Changing it between Ollama calls restarts Ollama's runner process, which wastes time mid-run. The script picks `num_ctx` once, from a table keyed by `--parallel`: 32K at `-p 1`, 16K at `-p 2`, 8K at `-p 3` and `-p 4`. That keeps the total KV cache (`parallel × num_ctx`) roughly constant, about 5 GiB on a 32 GB GPU.
- **Use one model for every phase.** Switching models mid-run also forces an unload and reload. With one model, memory cost is predictable: model weights + N × `num_ctx` KV cache.
- **Keep map chunks small, whatever the context size.** The limit is output, not input: a summary that keeps file names, commands and error messages is token-dense, so a large chunk hits the generation cap and silently drops content. Chunk size is fixed (4,000 tokens); only the generation caps grow with `num_ctx`.

## run_ollama_summarize_claude_markdown.ps1

A PowerShell wrapper (Windows / PowerShell 7+) around `ollama_summarize_claude_markdown.py` that saves you from retyping the same boilerplate each run. It:

- Creates a fresh timestamped output directory (`<OutputRootDirectory>\yyyyMMdd-HHmmss\`) per run
- Runs the summarizer (located side-by-side with the script) with output unbuffered
- Tees all output to `log.txt` inside that directory
- Surfaces a clear troubleshooting hint if Python isn't on `PATH` or `requests` isn't installed

### Usage

```powershell
# Summarize a folder; results land in C:\out\<timestamp>\
.\run_ollama_summarize_claude_markdown.ps1 C:\sessions-md C:\out

# Pick a model (short name or full Ollama tag), run concurrently, resume
.\run_ollama_summarize_claude_markdown.ps1 C:\sessions-md C:\out -Model phi4 -Parallel 4 -Resume

# Capture per-phase diagnostics
.\run_ollama_summarize_claude_markdown.ps1 C:\sessions-md C:\out -DiagDir C:\diag
```

### Parameters

| Parameter | Description |
|-----------|-------------|
| `SourceProjectMarkdownDirectory` | (positional, required) Markdown file or folder to summarize |
| `OutputRootDirectory` | (positional, required) Parent directory; a timestamped run subdir is created under it |
| `-Model` | Short name or full Ollama tag. Known short names (`gemma4`, `phi4`, `llama3.1`, `gpt-oss`) map to their full tag; anything else is passed through as-is. Default: `gemma4` |
| `-Parallel` | Concurrent Ollama requests. Default: `1` |
| `-Resume` | Skip sources that already have a summary in the output directory. Off by default |
| `-DiagDir` | Capture per-phase diagnostic outputs under this directory. Unset by default |

The `-Model`, `-Parallel`, `-Resume`, and `-DiagDir` options map directly onto the Python script's `--model`, `--parallel`, `--resume`, and `--diag-dir`; optional flags are only passed through when set, so the Python defaults apply otherwise.
