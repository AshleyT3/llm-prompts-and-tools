#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ashley R. Thomas
# Vibe coded w/Claude Code (Opus 5.5). Successor to claude_to_markdown.py and
# claude_ai_to_markdown.py; both older scripts still work as before.
"""Convert Claude session history to Markdown, one file per session.

Sources (detected automatically):
  claude.ai   a data export: conversations.json, a folder containing it, or the .zip
  Claude Code session .jsonl files, or folders searched for them
              (for example ~/.claude/projects)

By default only the main conversation is written: your prompts and Claude's
replies.  Switches add more: --thinking, --tools, --attachments, --system,
--branches, --agents, --compactions, or --all for all of them.

Filters (each optional, all must match = AND; a session is exported whole or
not at all; matching is a regex *search*, so plain words work as-is):
  --name   REGEX  title
  --chat   REGEX  your prompts and Claude's replies
  --detail REGEX  everything else: thinking, tool calls and results, attachments,
                  system text, agents, compaction summaries
  --any    REGEX  title, chat or detail (one place is enough)
  --empty  any|all  claude.ai only: conversations with at least one / only
                  empty messages (kept by the export as metadata only)
Matching ignores case unless --case-sensitive.  By default the filters search
only what gets written (--scope output); --scope noweb adds everything except
web search page text, --scope all searches everything.

Lines the script adds itself (not part of the conversation) start with
"> [note]".
"""

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

ROOT_PARENT = '00000000-0000-4000-8000-000000000000'


# ---------------------------------------------------------------------------
# Markdown helpers (angle escaping from claude_to_markdown.py)
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r'^(\s{0,3})(`{3,}|~{3,})(.*)$')
_BLOCKQUOTE_RE = re.compile(r'^(\s{0,3}(?:> ?)+)')


def _escape_angles(text: str) -> str:
    return text.replace('<', r'\<').replace('>', r'\>')


def _escape_inline(text: str) -> str:
    """Escape angle brackets in one line, skipping inline code spans."""
    result: List[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] == '`':
            k = i
            while k < n and text[k] == '`':
                k += 1
            opening = text[i:k]
            m, close = k, -1
            while m < n:
                if text[m] == '`':
                    p = m
                    while p < n and text[p] == '`':
                        p += 1
                    if p - m == len(opening):
                        close = p
                        break
                    m = p
                else:
                    m += 1
            if close != -1:
                result.append(text[i:close])
                i = close
            else:
                result.append(_escape_angles(opening))
                i = k
        else:
            j = i
            while j < n and text[j] != '`':
                j += 1
            result.append(_escape_angles(text[i:j]))
            i = j
    return ''.join(result)


def escape_angles_outside_code(text: str) -> str:
    """Backslash-escape < and > in Markdown text, preserving code blocks."""
    out: List[str] = []
    in_fence = False
    fence_marker = ''
    for line in text.split('\n'):
        if in_fence:
            stripped = line.strip()
            if (stripped and set(stripped) == {fence_marker[0]}
                    and len(stripped) >= len(fence_marker)):
                in_fence = False
            out.append(line)
            continue
        fence = _FENCE_RE.match(line)
        if fence:
            in_fence = True
            fence_marker = fence.group(2)
            out.append(line)
            continue
        bq = _BLOCKQUOTE_RE.match(line)
        prefix = bq.group(0) if bq else ''
        out.append(prefix + _escape_inline(line[len(prefix):]))
    return '\n'.join(out)


def fenced(text: str, lang: str = '') -> str:
    """Wrap text in a backtick fence longer than any backtick run inside it."""
    longest = max((len(m) for m in re.findall(r'`+', text)), default=0)
    fence = '`' * max(3, longest + 1)
    return f'{fence}{lang}\n{text.rstrip()}\n{fence}\n'


def local_ts(iso: Optional[str], fmt: str = '%Y%m%d-%H%M%S') -> str:
    if not iso:
        return ''
    try:
        return datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone().strftime(fmt)
    except ValueError:
        return ''


def slugify(name: str, limit: int = 60) -> str:
    s = re.sub(r'[^\w\- ]+', '', name, flags=re.UNICODE).strip()
    s = re.sub(r'[\s_]+', '-', s)
    s = re.sub(r'-{2,}', '-', s).strip('-')
    return (s[:limit].rstrip('-') or 'untitled')


def to_text(value: Any) -> str:
    """A tool-input value as readable text (strings stay unescaped)."""
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, ensure_ascii=False)


def note(text: str) -> str:
    """A line the script adds itself, marked so it can't be taken for conversation."""
    return f'> [note] {text}\n\n'


def render_tool_input(inp: Dict) -> str:
    out = []
    for k, v in (inp or {}).items():
        s = to_text(v)
        if '\n' in s or len(s) > 100:
            lang = (inp or {}).get('language', '') if k == 'content' else ''
            out.append(f'**{k}:**\n\n{fenced(s, lang)}\n')
        else:
            out.append(f'**{k}:** `{s}`\n\n')
    return ''.join(out)


# ---------------------------------------------------------------------------
# Options and filter scope (shared by both sources)
# ---------------------------------------------------------------------------

class Opts:
    """What gets written.  Defaults: the main conversation only."""
    def __init__(self, thinking=False, tools=False, attachments=False, system=False,
                 branches=False, agents=False, compactions=False, search_text=False,
                 escape=True, legacy=False):
        # legacy=True: claude_ai_to_markdown.py's output, unchanged
        self.legacy = legacy
        self.thinking = thinking
        self.tools = tools
        self.attachments = attachments          # attached files' text (claude.ai)
        self.attachment_names = attachments or not legacy  # name line even without the text
        self.pastes = attachments or not legacy  # pasted text (an attachment with no name)
        self.system = system
        self.branches = branches
        self.agents = agents
        self.compactions = compactions
        self.search_text = search_text
        self.escape = escape


class Scope:
    """What the filters search (--scope).

    output: only what gets written
    noweb:  everything except web search page text (unless it is written)
    all:    everything
    """
    def __init__(self, o: Opts, scope: str):
        wide = scope != 'output'
        self.thinking = o.thinking or wide
        self.tools = o.tools or wide
        self.attachments = o.attachments or wide
        self.system = o.system or wide
        self.branches = o.branches or wide
        self.agents = o.agents or wide
        self.compactions = o.compactions or wide
        self.attachment_names = o.attachment_names or wide
        self.pastes = o.pastes or wide
        self.web = o.search_text or scope == 'all'


def chat_md(text: str, o: Opts) -> str:
    return escape_angles_outside_code(text) if o.escape else text


def any_match(rx: Optional[re.Pattern], texts: Iterable[str]) -> bool:
    if rx is None:
        return True
    return any(rx.search(t) for t in texts)


def filters_match(f: Dict[str, Optional[re.Pattern]], name: str,
                  chat: Callable[[], Iterable[str]], detail: Callable[[], Iterable[str]]) -> bool:
    if f['name'] and not f['name'].search(name):
        return False
    if not any_match(f['chat'], chat()):
        return False
    if not any_match(f['detail'], detail()):
        return False
    if f['any'] and not (f['any'].search(name) or any_match(f['any'], chat())
                         or any_match(f['any'], detail())):
        return False
    return True


# ===========================================================================
# claude.ai export
# ===========================================================================

def load_conversations(path: Path) -> List[Dict]:
    """Load conversations from a .json file, a folder holding it, or a .zip."""
    if path.is_dir():
        hits = sorted(path.rglob('conversations.json'))
        if not hits:
            raise FileNotFoundError(f'No conversations.json under {path}')
        path = hits[0]
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith('conversations.json')]
            if not names:
                raise FileNotFoundError(f'No conversations.json inside {path}')
            with z.open(names[0]) as f:
                return json.load(f)
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# Note: each message also has a top-level 'text' field.  It is derived, not
# extra content: thinking + text joined, with tool blocks replaced by
# "This block is not supported on your current device yet." placeholders.
# The content blocks are the source of truth, so 'text' is ignored.

def main_path(messages: List[Dict]) -> List[Dict]:
    """The branch ending at the newest message, walked back to its root."""
    if not messages:
        return []
    by_id = {m['uuid']: m for m in messages}
    path, cur = [], messages[-1]
    while cur is not None:
        path.append(cur)
        cur = by_id.get(cur.get('parent_message_uuid'))
    return list(reversed(path))


def scoped_messages(conv: Dict, s: Scope) -> List[Dict]:
    msgs = conv['chat_messages']
    return msgs if s.branches else main_path(msgs)


def chat_texts(conv: Dict, s: Scope) -> Iterable[str]:
    for m in scoped_messages(conv, s):
        for b in m.get('content') or []:
            if b.get('type') == 'text' and b.get('text'):
                yield b['text']


def detail_texts(conv: Dict, s: Scope) -> Iterable[str]:
    for m in scoped_messages(conv, s):
        for a in m.get('attachments') or []:
            if s.attachments or s.attachment_names:
                yield a.get('file_name') or ''
            if s.attachments or (s.pastes and not a.get('file_name')):
                yield a.get('extracted_content') or ''
        for f in m.get('files') or []:
            yield f.get('file_name') or ''
        for b in m.get('content') or []:
            t = b.get('type')
            if t == 'thinking' and s.thinking:
                yield b.get('thinking') or ''
            elif t == 'tool_use' and s.tools:
                yield b.get('name') or ''
                yield to_text(b.get('input') or {})
            elif t == 'tool_result' and s.tools:
                for it in b.get('content') or []:
                    keys = ['title', 'url', 'name', 'file_path']
                    if it.get('type') != 'knowledge' or s.web:
                        keys.append('text')  # web search page text only if in scope
                    for k in keys:
                        if isinstance(it.get(k), str):
                            yield it[k]
            elif t == 'injected_prompt_block' and s.system:
                yield to_text(b.get('prompt') or '')
            elif t == 'document':
                yield b.get('title') or ''


def is_empty(m: Dict) -> bool:
    """A message the export kept only as metadata: no content, attachments or files."""
    return not m.get('content') and not m.get('attachments') and not m.get('files')


def empty_count(conv: Dict) -> int:
    return sum(1 for m in conv['chat_messages'] if is_empty(m))


def empty_ok(conv: Dict, mode: Optional[str]) -> bool:
    """The --empty filter: None = no filter, 'any' = some empty, 'all' = all empty."""
    if mode is None:
        return True
    n, e = len(conv['chat_messages']), empty_count(conv)
    return e > 0 if mode == 'any' else (n > 0 and e == n)


def conversation_matches(conv: Dict, f: Dict[str, Optional[re.Pattern]], s: Scope) -> bool:
    return filters_match(f, conv.get('name') or '',
                         lambda: chat_texts(conv, s), lambda: detail_texts(conv, s))


def render_tool_result(b: Dict, o: Opts) -> str:
    out = []
    for it in b.get('content') or []:
        t = it.get('type')
        if t == 'text':
            out.append(fenced(it.get('text') or '', 'text'))
        elif t == 'knowledge':
            line = f"- [{it.get('title') or it.get('url')}]({it.get('url') or ''})"
            out.append(line + '\n')
            if o.search_text and it.get('text'):
                out.append(fenced(it['text'], 'text'))
        elif t == 'local_resource':
            out.append(f"- File: `{it.get('file_path') or it.get('name')}`\n")
        elif t in ('image', 'image_gallery'):
            out.append(f'- ({t}, not included in the export)\n')
        else:
            out.append(fenced(to_text(it), 'json'))
    return ''.join(out)


def render_message(m: Dict, label: str, o: Opts) -> str:
    out = [f"# {label} {local_ts(m.get('created_at'))}\n\n"]
    blocks = m.get('content') or []
    if o.legacy:
        mixed = any(b.get('type') != 'text' for b in blocks)
    else:  # only blocks that get written
        shown = {'thinking': o.thinking, 'tool_use': o.tools, 'tool_result': o.tools,
                 'injected_prompt_block': o.system, 'image': True, 'document': True}
        mixed = any(shown.get(b.get('type'), False) for b in blocks)

    if is_empty(m):
        out.append('(empty in the export)\n\n')

    for b in blocks:
        t = b.get('type')
        if t == 'text':
            if not (b.get('text') or '').strip():
                continue
            if mixed:
                out.append('## Text\n\n')
            out.append(chat_md(b['text'], o).rstrip() + '\n\n')
        elif t == 'thinking' and o.thinking:
            out.append('## Thinking\n\n')
            out.append(chat_md(b.get('thinking') or '', o).rstrip() + '\n\n')
        elif t == 'tool_use' and o.tools:
            out.append(f"## Tool call: {b.get('name')}\n\n")
            out.append(render_tool_input(b.get('input') or {}))
        elif t == 'tool_result' and o.tools:
            err = ' (error)' if b.get('is_error') else ''
            out.append(f"## Tool result: {b.get('name')}{err}\n\n")
            out.append(render_tool_result(b, o) + '\n')
        elif t == 'injected_prompt_block' and o.system:
            out.append(f"## Injected prompt: {b.get('injection_source')}\n\n")
            out.append(fenced(to_text(b.get('prompt') or ''), 'text') + '\n')
        elif t == 'image':
            out.append('## Image (not included in the export)\n\n')
        elif t == 'document':
            out.append(f"## Document: {b.get('title') or '(untitled)'} (content not in the export)\n\n")

    for a in m.get('attachments') or []:
        size = f"({a.get('file_type')}, {a.get('file_size')} bytes)"
        if not o.legacy and not a.get('file_name'):
            # Long text you pasted; claude.ai keeps it as a nameless attachment.
            if o.pastes:
                out.append(f'## Pasted text {size}\n\n')
                out.append(fenced(a.get('extracted_content') or '', 'text') + '\n')
            continue
        if o.attachments or o.attachment_names:
            out.append(f"## Attachment: {a.get('file_name')} {size}\n\n")
        if o.attachments:
            out.append(fenced(a.get('extracted_content') or '', 'text') + '\n')
    names = [f.get('file_name') for f in m.get('files') or []]
    if names:
        out.append('## Files (not included in the export)\n\n')
        out.append(''.join(f'- {n}\n' for n in names) + '\n')
    return ''.join(out)


def render_conversation(conv: Dict, o: Opts) -> str:
    msgs = conv['chat_messages']
    latest = main_path(msgs)
    main_ids = {m["uuid"] for m in latest}
    others = [m for m in msgs if m['uuid'] not in main_ids]

    head = [
        f"Conversation ID: {conv['uuid']}\n",
        f"Title: {chat_md(conv.get('name') or '<untitled>', o)}\n",
        f"Created: {local_ts(conv.get('created_at'))}\n",
        f"Updated: {local_ts(conv.get('updated_at'))}\n",
        f"Messages: {len(msgs)} ({len(latest)} on the latest branch, "
        f"{len(others)} on other branches)\n\n",
    ]
    out = head
    n = 0
    for m in latest:
        if m.get('sender') == 'human':
            n += 1
            out.append(render_message(m, f'Prompt {n}', o))
        else:
            out.append(render_message(m, f'Response {n}', o))

    if others and o.branches:
        out.append('# Other branches\n\n'
                   'Earlier versions from edits and retries, in time order. '
                   'Each heading shows its own ID and the ID of the message it followed.\n\n')
        for m in others:
            who = 'Prompt' if m.get('sender') == 'human' else 'Response'
            parent = m.get('parent_message_uuid') or ''
            parent = 'start' if parent == ROOT_PARENT else parent[:8]
            label = f"Branch {who} {m['uuid'][:8]} (after {parent})"
            out.append(render_message(m, label, o))
    return ''.join(out)


def output_name(conv: Dict) -> str:
    ts = local_ts(conv.get('created_at'), '%Y%m%d-%H%M') or '00000000-0000'
    return f"{ts}-{slugify(conv.get('name') or '')}-{conv['uuid'][:8]}.md"


# ===========================================================================
# Claude Code (.jsonl)
# ===========================================================================
#
# Each top-level <session-id>.jsonl holds one session as a chain of entries
# (uuid -> parentUuid).  Besides your prompts and Claude's replies it holds tool
# results (as user entries), meta and slash-command text, compaction summaries
# (written by Claude, stored as user entries), and in older versions the
# entries of subagents (isSidechain).  Newer versions put each subagent in
# <session-id>/subagents/agent-<id>.jsonl.

_UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
_SYSTEM_TAG_RE = re.compile(
    r'^\s*<(local-command-[\w-]+|system-reminder|task-notification|ide_[\w-]+|'
    r'bash-stdout|bash-stderr|user-prompt-submit-hook)\b')
_REMINDER_RE = re.compile(r'\s*<system-reminder>.*?</system-reminder>\s*', re.S)
# Agent files that are Claude Code's own housekeeping, not work Claude asked for:
# the compaction step (its summary is in the main file) and prompt suggestions.
_SKIP_AGENTS = ('acompact', 'aprompt_suggestion')
_CONTINUED ='This session is being continued from a previous conversation'
_REJECT_RE =re.compile(r"^The user doesn't want to (proceed with this tool use|take this action)")


def read_jsonl(path: Path) -> List[Dict]:
    out = []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(d, dict):
                out.append(d)
    return out


def find_sessions(paths: List[Path]) -> Tuple[List[Path], int]:
    """Top-level session files under the given paths, one per session ID.

    Copies of the same session (for example backup snapshots) are reduced to
    the largest copy.  Returns (files, number of copies dropped).
    """
    found: List[Path] = []
    for p in paths:
        if p.is_file():
            found.append(p)
        else:
            found.extend(q for q in p.rglob('*.jsonl') if 'subagents' not in q.parts
                         and not _UUID_RE.match(q.parent.name))
    best: Dict[str, Path] = {}
    for q in found:
        cur = best.get(q.stem)
        if cur is None or q.stat().st_size > cur.stat().st_size:
            best[q.stem] = q
    return sorted(best.values()), len(found) - len(best)


def content_blocks(entry: Dict) -> List[Dict]:
    c = (entry.get('message') or {}).get('content')
    if isinstance(c, str):
        return [{'type': 'text', 'text': c}]
    return [b for b in c or [] if isinstance(b, dict)]


def tool_result_text(b: Dict) -> str:
    c = b.get('content')
    if isinstance(c, str):
        return c
    parts = []
    for it in c or []:
        if isinstance(it, dict) and it.get('type') == 'text':
            parts.append(it.get('text') or '')
        elif isinstance(it, dict):
            parts.append(f"({it.get('type')})")
    return '\n'.join(parts)


def tag_value(text: str, tag: str) -> str:
    m = re.search(rf'<{tag}>(.*?)</{tag}>', text, re.S)
    return m.group(1).strip() if m else ''


def entry_items(e: Dict, tool_names: Dict[str, str]) -> List[Dict]:
    """Turn one entry into items: {'kind': ..., ...}.

    Kinds: prompt, command, text, thinking, tool_call, tool_result, system,
    note, compaction, image.
    """
    t = e.get('type')
    ts = e.get('timestamp') or ''
    if t == 'assistant':
        if e.get('isApiErrorMessage'):
            txt = ' '.join(b.get('text', '') for b in content_blocks(e) if b.get('type') == 'text')
            return [{'kind': 'note', 'text': 'API error: ' + txt.strip().split('\n')[0][:200]}]
        items = []
        for b in content_blocks(e):
            bt = b.get('type')
            if bt == 'text' and (b.get('text') or '').strip():
                items.append({'kind': 'text', 'text': b['text']})
            elif bt == 'thinking':
                items.append({'kind': 'thinking', 'text': b.get('thinking') or ''})
            elif bt == 'tool_use':
                tool_names[b.get('id') or ''] = b.get('name') or ''
                items.append({'kind': 'tool_call', 'name': b.get('name'), 'input': b.get('input')})
        return items
    if t == 'system':
        txt = e.get('content')
        if isinstance(txt, str) and txt.strip() and e.get('subtype') != 'compact_boundary':
            return [{'kind': 'system', 'label': e.get('subtype') or 'system', 'text': txt}]
        return []
    if t != 'user':
        return []

    txt = '\n'.join(b.get('text', '') for b in content_blocks(e) if b.get('type') == 'text')
    if e.get('isCompactSummary') or txt.startswith(_CONTINUED):
        return [{'kind': 'compaction', 'text': txt, 'ts': ts}]

    items: List[Dict] = []
    prompt_parts: List[str] = []
    for b in content_blocks(e):
        bt = b.get('type')
        if bt == 'tool_result':
            name = tool_names.get(b.get('tool_use_id') or '', '') or 'tool'
            txt = tool_result_text(b)
            if name == 'AskUserQuestion' and not b.get('is_error'):
                items.append({'kind': 'note', 'text': "You answered Claude's question:", 'body': txt})
            elif _REJECT_RE.match(txt):
                said = txt.split('the user said:', 1)[1].strip() if 'the user said:' in txt else ''
                items.append({'kind': 'note', 'body': said,
                              'text': f"You rejected Claude's {name} call"
                                      + (' and said:' if said else '.')})
            else:
                items.append({'kind': 'tool_result', 'name': name, 'text': txt,
                              'error': bool(b.get('is_error'))})
        elif bt == 'text':
            s = b.get('text') or ''
            if not s.strip():
                continue
            if not e.get('isMeta') and s.lstrip().startswith('<system-reminder>'):
                # A reminder in front of your own text (side questions, IDE notes)
                for r in re.findall(r'<system-reminder>.*?</system-reminder>', s, re.S):
                    items.append({'kind': 'system', 'label': 'system-reminder', 'text': r})
                s = _REMINDER_RE.sub('\n\n', s).strip()
                if not s:
                    continue
            if e.get('isMeta'):
                items.append({'kind': 'system', 'label': 'meta', 'text': s})
            elif s.lstrip().startswith('[Request interrupted'):
                items.append({'kind': 'note', 'text': 'Interrupted by you.'})
            elif '<command-name>' in s[:500]:
                cmd = (tag_value(s, 'command-name') + ' ' + tag_value(s, 'command-args')).strip()
                items.append({'kind': 'command', 'text': cmd})
            elif s.lstrip().startswith('<bash-input>'):
                prompt_parts.append('! ' + tag_value(s, 'bash-input'))
            elif _SYSTEM_TAG_RE.match(s) or s.startswith('Caveat:') or s.strip() == 'Tool loaded.':
                m = re.match(r'\s*<([\w-]+)', s)
                items.append({'kind': 'system', 'label': m.group(1) if m else 'caveat', 'text': s})
            else:
                for r in re.findall(r'<system-reminder>.*?</system-reminder>', s, re.S):
                    items.append({'kind': 'system', 'label': 'system-reminder', 'text': r})
                rest = _REMINDER_RE.sub('\n\n', s).strip()
                if rest:
                    prompt_parts.append(rest)
        elif bt in ('image', 'document'):
            prompt_parts.append(f'({bt} not included)')
    if prompt_parts:
        items.insert(0, {'kind': 'prompt', 'text': '\n\n'.join(prompt_parts)})
    for it in items:
        it['ts'] = ts
    return items


def entries_to_sections(entries: List[Dict], tool_names: Dict[str, str],
                        label: Callable[[str, int, Dict], str]) -> List[Dict]:
    """Group entries into Prompt and Response sections.

    A section: {'role': 'pre'|'prompt'|'response', 'label', 'items'}.
    label(role, n, first_entry) gives the heading text without the timestamp.
    """
    flat: List[Tuple[Dict, Dict]] = []
    for e in entries:
        for it in entry_items(e, tool_names):
            it.setdefault('ts', e.get('timestamp') or '')
            flat.append((e, it))

    # A slash command counts as a prompt when Claude answers it (skills,
    # custom commands); otherwise (/model, /clear ...) it is a note.
    for i, (e, it) in enumerate(flat):
        if it['kind'] == 'command':
            nxt = next((x['kind'] for _, x in flat[i + 1:]
                        if x['kind'] in ('prompt', 'command', 'text', 'tool_call')), None)
            if nxt in ('text', 'tool_call'):
                it['kind'], it['text'] = 'prompt', it['text']
            else:
                it['kind'], it['text'] = 'note', f"You ran {it['text']}"

    sections: List[Dict] = []
    cur: Optional[Dict] = None
    n = 0
    for e, it in flat:
        k = it['kind']
        if k == 'prompt':
            n += 1
            cur = {'role': 'prompt', 'label': label('Prompt', n, e), 'ts': it['ts'],
                   'items': [{'kind': 'text', 'text': it['text']}]}
            sections.append(cur)
        elif k in ('text', 'thinking', 'tool_call'):
            if cur is None or cur['role'] != 'response':
                cur = {'role': 'response', 'label': label('Response', n, e), 'ts': it['ts'],
                       'items': []}
                sections.append(cur)
            cur['items'].append(it)
        else:
            if cur is None:
                cur = {'role': 'pre', 'label': '', 'ts': it['ts'], 'items': []}
                sections.append(cur)
            cur['items'].append(it)
    return sections


def short_agent_id(aid: str) -> str:
    """First 8 characters of an agent ID, skipping a name prefix (aside_question-...)."""
    return aid.rsplit('-', 1)[-1][:8] if '_' in aid else aid[:8]


def item_shown(it: Dict, o) -> bool:
    k = it['kind']
    if k == 'thinking':
        return o.thinking and bool(it['text'].strip())
    if k in ('tool_call', 'tool_result'):
        return o.tools
    if k == 'system':
        return o.system
    return True


def render_item(it: Dict, o: Opts, mixed: bool, first: bool) -> str:
    k = it['kind']
    if k == 'text':
        return ('## Text\n\n' if mixed else '') + chat_md(it['text'], o).rstrip() + '\n\n'
    if k == 'thinking':
        return '## Thinking\n\n' + chat_md(it['text'], o).rstrip() + '\n\n'
    if k == 'tool_call':
        return f"## Tool call: {it['name']}\n\n" + render_tool_input(it.get('input') or {})
    if k == 'tool_result':
        err = ' (error)' if it.get('error') else ''
        return f"## Tool result: {it['name']}{err}\n\n" + fenced(it['text'], 'text') + '\n'
    if k == 'system':
        return f"## System text: {it['label']}\n\n" + fenced(it['text'], 'text') + '\n'
    if k == 'note':
        body = it.get('body') or ''
        return note(it['text']) + (chat_md(body, o).rstrip() + '\n\n' if body.strip() else '')
    if k == 'compaction':
        if o.compactions or first:
            return (note('Compaction summary, written by Claude when the context was compacted '
                         '(not typed by you):') + fenced(it['text'], 'text') + '\n')
        return note('Context compacted here.')
    return ''


def render_sections(sections: List[Dict], o: Opts) -> str:
    out = []
    started = False  # a Prompt or Response has been written
    for sec in sections:
        shown = [it for it in sec['items'] if item_shown(it, o)]
        if not shown:
            continue
        mixed = any(it['kind'] not in ('text', 'note', 'compaction') for it in shown)
        if sec['role'] != 'pre':
            out.append(f"# {sec['label']} {local_ts(sec['ts'])}\n\n")
        for it in shown:
            out.append(render_item(it, o, mixed, first=not started and sec['role'] == 'pre'))
        if sec['role'] != 'pre':
            started = True
    return ''.join(out)


class CCSession:
    """One Claude Code session: main conversation, other branches, agents."""

    def __init__(self, path: Path):
        self.path = path
        self.id = path.stem
        self.project = path.parent.name
        ents = read_jsonl(path)
        self.entries = ents
        stamps = [e['timestamp'] for e in ents if e.get('timestamp')]
        self.first_ts = min(stamps) if stamps else ''
        self.last_ts = max(stamps) if stamps else ''
        self.title = self._title(ents)

        convo = [e for e in ents if e.get('type') in ('user', 'assistant', 'system')]
        main_side = [e for e in convo if not e.get('isSidechain')]
        self.main, self.others = self._main_path(ents, main_side)
        self.tool_names: Dict[str, str] = {}
        self._main: Optional[List[Dict]] = None
        self._branches: Optional[List[Dict]] = None
        self._agent_info: Dict[str, Dict] = {}
        for e in ents:
            r = e.get('toolUseResult')
            if isinstance(r, dict) and r.get('agentId'):
                self._agent_info[r['agentId']] = r
        self.side: List[Dict] = []  # side questions you asked while Claude worked
        self.agents = self._agents([e for e in convo if e.get('isSidechain')])
        self.side.sort(key=lambda a: a['ts'])

    @staticmethod
    def _title(ents: List[Dict]) -> str:
        for key, field in (('custom-title', 'customTitle'), ('ai-title', 'aiTitle'),
                           ('summary', 'summary')):
            vals = [e.get(field) for e in ents if e.get('type') == key and e.get(field)]
            if vals:
                return vals[-1]
        return ''

    @staticmethod
    def _main_path(ents: List[Dict], side: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
        """The main conversation, and the entries on other branches.

        Entries form trees (uuid -> parentUuid).  A file can hold several trees:
        the chain restarts after a resume, /clear or compaction.  In each tree
        the main path runs from its root to its last prompt or reply; trees are
        joined in file order.  A parent missing from the file starts a new tree.
        """
        by_id = {e['uuid']: e for e in ents if e.get('uuid')}
        root_of: Dict[str, str] = {}

        def root(e: Dict) -> str:
            trail, seen, cur = [], set(), e
            while True:
                u = cur.get('uuid') or ''
                if u in root_of:
                    r = root_of[u]
                    break
                trail.append(u)
                seen.add(u)
                par = cur.get('parentUuid')
                if not par or par not in by_id or par in seen:
                    r = u
                    break
                cur = by_id[par]
            for u in trail:
                root_of[u] = r
            return r

        trees: Dict[str, List[Dict]] = {}
        for e in side:
            trees.setdefault(root(e) if e.get('uuid') else id(e), []).append(e)
        main: List[Dict] = []
        others: List[Dict] = []
        for members in trees.values():  # insertion order = file order of first entry
            last = next((e for e in reversed(members) if e.get('type') in ('user', 'assistant')),
                        None)
            on = set()
            cur = last
            while cur is not None and cur.get('uuid') and cur['uuid'] not in on:
                on.add(cur['uuid'])
                cur = by_id.get(cur.get('parentUuid') or '')
            for e in members:
                (main if (last is None or e.get('uuid') in on) else others).append(e)
        return main, others

    def _agents(self, inline: List[Dict]) -> List[Dict]:
        """Agents as {'id', 'about', 'entries'}: inline sidechains, then subagent files."""
        groups: Dict[str, List[Dict]] = {}
        by_id = {e['uuid']: e for e in inline if e.get('uuid')}
        for e in inline:
            key = e.get('agentId')
            if not key:
                cur, hops = e, 0
                while cur.get('parentUuid') in by_id and hops < 100000:
                    cur, hops = by_id[cur['parentUuid']], hops + 1
                key = cur.get('uuid') or 'agent'
            groups.setdefault(key, []).append(e)
        sub = self.path.parent / self.id / 'subagents'
        if sub.is_dir():
            # Some agent files start with a copy of the main conversation
            # (side questions); keep only their own entries.
            known = {e.get('uuid') for e in self.entries if e.get('uuid')}
            for f in sorted(sub.glob('agent-*.jsonl')):
                aid = f.stem[len('agent-'):]
                if aid.startswith(_SKIP_AGENTS):
                    continue
                ents = [e for e in read_jsonl(f) if e.get('type') in ('user', 'assistant', 'system')
                        and e.get('uuid') not in known]
                if ents:
                    groups.setdefault(aid, []).extend(ents)
        agents = []
        for aid, ents in groups.items():
            if aid.startswith(_SKIP_AGENTS):
                continue
            if aid.startswith('aside_question'):
                ents.sort(key=lambda e: e.get('timestamp') or '')
                self.side.append({'id': aid, 'entries': ents,
                                  'ts': ents[0].get('timestamp') or ''})
                continue
            info = self._agent_info.get(aid) or {}
            meta = sub / f'agent-{aid}.meta.json'
            kind = ''
            if meta.is_file():
                try:
                    kind = json.loads(meta.read_text(encoding='utf-8')).get('agentType') or ''
                except (OSError, ValueError):
                    pass
            about = ', '.join(x for x in (info.get('description') or '', kind) if x)
            ents.sort(key=lambda e: e.get('timestamp') or '')
            agents.append({'id': aid, 'about': about, 'entries': ents,
                           'ts': ents[0].get('timestamp') or ''})
        agents.sort(key=lambda a: a['ts'])
        return agents

    # -- sections --------------------------------------------------------

    def main_sections(self) -> List[Dict]:
        if self._main is None:
            self._main = entries_to_sections(self.main, self.tool_names,
                                             lambda role, n, e: f'{role} {n}')
        return self._main

    def branch_sections(self) -> List[Dict]:
        """Branch turns only; off-chain entries with no prompt or reply (such as
        retried API errors) are left out."""
        if self._branches is None:
            self.main_sections()  # learn tool names first
            def label(role, n, e):
                par = (e.get('parentUuid') or '')[:8] or 'start'
                return f"Branch {role} {(e.get('uuid') or '')[:8]} (after {par})"
            secs = entries_to_sections(self.others, self.tool_names, label)
            self._branches = [x for x in secs if x['role'] != 'pre']
        return self._branches

    @staticmethod
    def agent_sections(a: Dict, kind: str = 'Agent') -> List[Dict]:
        if 'sections' not in a:
            aid = short_agent_id(a['id'])
            a['sections'] = entries_to_sections(a['entries'], {},
                                                lambda role, n, e: f'{kind} {role} {aid}')
        return a['sections']

    def side_sections(self) -> List[Dict]:
        return [sec for a in self.side for sec in self.agent_sections(a, 'Side')]

    # -- filters ---------------------------------------------------------

    def texts(self, s: Scope, chat: bool) -> Iterable[str]:
        groups = [self.main_sections(), self.side_sections()]
        if s.branches:
            groups.append(self.branch_sections())
        for secs in groups:
            for sec in secs:
                for it in sec['items']:
                    if chat:
                        if it['kind'] == 'text':
                            yield it['text']
                    elif it['kind'] != 'text' and item_shown(it, s):
                        if it['kind'] != 'compaction' or s.compactions:
                            yield it.get('text') or ''
                            if it['kind'] == 'tool_call':
                                yield (it.get('name') or '') + '\n' + to_text(it.get('input') or {})
                            if it.get('body'):
                                yield it['body']
        if not chat and s.agents:
            for a in self.agents:
                yield a['about']
                for sec in self.agent_sections(a):
                    for it in sec['items']:
                        if item_shown(it, s):
                            yield it.get('text') or ''
                            if it['kind'] == 'tool_call':
                                yield to_text(it.get('input') or {})

    def matches(self, f: Dict[str, Optional[re.Pattern]], s: Scope) -> bool:
        return filters_match(f, self.title, lambda: self.texts(s, True),
                             lambda: self.texts(s, False))

    # -- output ----------------------------------------------------------

    def output_name(self) -> str:
        # Same name as claude_to_markdown.py writes (earliest timestamp as stored, UTC).
        ts = '00000000-0000'
        if self.first_ts:
            try:
                ts = datetime.fromisoformat(self.first_ts.replace('Z', '+00:00')).strftime('%Y%m%d-%H%M')
            except ValueError:
                pass
        return f'{ts}-{self.project}-{self.id}.jsonl.md'

    def render(self, o: Opts) -> str:
        out = [
            f'Session ID: {self.id}\n',
            f"Title: {chat_md(self.title, o) if self.title else _escape_angles('<not-specified>')}\n",
            f'Project: {self.project}\n',
            f'Created: {local_ts(self.first_ts)}\n',
            f'Updated: {local_ts(self.last_ts)}\n\n',
        ]
        out.append(render_sections(self.main_sections(), o))
        side = render_sections(self.side_sections(), o)
        if side:
            out.append('# Side questions\n\n'
                       'Questions you asked while Claude kept working, each answered '
                       'separately, in time order.\n\n')
            out.append(side)
        if o.branches:
            body = render_sections(self.branch_sections(), o)
            if body:
                out.append('# Other branches\n\n'
                           'Earlier versions from rewinds and edits, in time order. '
                           'Each heading shows its own ID and the ID of the entry it followed.\n\n')
                out.append(body)
        if o.agents and self.agents:
            out.append('# Agents\n\n'
                       'Subagents Claude started, in time order. An agent\'s Prompt is '
                       'the task Claude gave it.\n\n')
            for a in self.agents:
                about = f" ({a['about']})" if a['about'] else ''
                out.append(note(f"Agent {short_agent_id(a['id'])}{about}"))
                out.append(render_sections(self.agent_sections(a), o))
        return ''.join(out)


# ===========================================================================
# CLI
# ===========================================================================

def is_claude_ai(path: Path) -> bool:
    if path.is_file():
        return path.suffix.lower() in ('.json', '.zip')
    return any(path.rglob('conversations.json'))


def main() -> None:
    p = argparse.ArgumentParser(
        prog='claude_to_markdown2',
        description='Convert Claude session history (claude.ai export or Claude Code .jsonl) '
                    'to Markdown, one file per session. Main conversation only by default.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=r"""
Examples:
  # Claude Code: every session under the projects folder
  %(prog)s ~/.claude/projects -o out/

  # claude.ai export, main conversation plus thinking and tool calls
  %(prog)s data/extracted/conversations -o out/ --thinking --tools

  # Everything, including agents, branches and compaction summaries
  %(prog)s ~/.claude/projects -o out/ --all

  # Sessions whose prompts or replies mention TypeScript; list only
  %(prog)s ~/.claude/projects --chat typescript --dry-run
""")
    p.add_argument('inputs', nargs='+', metavar='input',
                   help='claude.ai: conversations.json, a folder containing it, or the .zip; '
                        'Claude Code: .jsonl files or folders to search')
    p.add_argument('-o', '--output', help='Output folder (default: ./YYYYMMDD-claude-markdown)')
    g = p.add_argument_group('filters (regex search; AND-ed; whole sessions)')
    g.add_argument('--name', help='Title must match')
    g.add_argument('--chat', help='A prompt or reply must match')
    g.add_argument('--detail', help='Thinking, tool call/result, attachment, system text, '
                                    'agent or compaction text must match')
    g.add_argument('--any', help='Title, chat or detail must match')
    g.add_argument('--empty', choices=('any', 'all'),
                   help='claude.ai only: conversations with empty messages (kept by the export '
                        'with no content): any = at least one, all = every message')
    g.add_argument('--case-sensitive', action='store_true', help='Match case (default: ignore case)')
    g.add_argument('--scope', choices=('output', 'noweb', 'all'), default='output',
                   help='What the filters search: output = only what gets written (default); '
                        'noweb = everything except web search page text; all = everything')
    r = p.add_argument_group('what to add to the main conversation')
    r.add_argument('--thinking', action='store_true', help="Claude's thinking (when saved)")
    r.add_argument('--tools', action='store_true', help='Tool calls and results')
    r.add_argument('--attachments', action='store_true',
                   help="claude.ai: attached files' text (file names and text you pasted "
                        "are always shown)")
    r.add_argument('--system', action='store_true',
                   help='System text: injected prompts, slash-command output, reminders, meta text')
    r.add_argument('--branches', action='store_true',
                   help='Other branches from edits, retries and rewinds')
    r.add_argument('--agents', action='store_true', help='Claude Code: subagent conversations')
    r.add_argument('--compactions', action='store_true',
                   help='Claude Code: full compaction summaries (default: a one-line note, '
                        'except a summary that starts a file, which is always written)')
    r.add_argument('--all', action='store_true', help='All of the above')
    r.add_argument('--search-result-text', action='store_true',
                   help='claude.ai: full page text of web search results (not part of --all)')
    r.add_argument('--no-escape-angles', action='store_true',
                   help=r'Keep < and > as-is in chat text (default: \< \> so Markdown viewers show them)')
    p.add_argument('--dry-run', action='store_true', help='List matching sessions; write nothing')
    a = p.parse_args()

    flags = 0 if a.case_sensitive else re.IGNORECASE
    try:
        filters = {k: (re.compile(getattr(a, k), flags) if getattr(a, k) else None)
                   for k in ('name', 'chat', 'detail', 'any')}
    except re.error as e:
        sys.exit(f'Error: bad regex: {e}')

    every = a.all
    o = Opts(thinking=a.thinking or every, tools=a.tools or every,
             attachments=a.attachments or every, system=a.system or every,
             branches=a.branches or every, agents=a.agents or every,
             compactions=a.compactions or every, search_text=a.search_result_text,
             escape=not a.no_escape_angles)
    scope = Scope(o, a.scope)

    out_dir = Path(a.output or f"{datetime.now().strftime('%Y%m%d')}-claude-markdown")
    if not a.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
    count = {'total': 0, 'match': 0, 'failed': 0}

    def emit(name: str, render: Callable[[], str], info: str) -> None:
        count['match'] += 1
        if a.dry_run:
            print(name + (f'  ({info})' if info else ''))
            return
        try:
            md = render().replace('\r\n', '\n').replace('\r', '\n')
            (out_dir / name).write_text(md, encoding='utf-8', newline='\n')
        except Exception as e:  # keep going; report at the end
            count['failed'] += 1
            print(f'ERROR {name}: {e}', file=sys.stderr)

    cc_paths: List[Path] = []
    for raw in a.inputs:
        path = Path(raw).expanduser()
        if not path.exists():
            sys.exit(f'Error: not found: {path}')
        if is_claude_ai(path):
            try:
                convs = load_conversations(path)
            except (OSError, ValueError, zipfile.BadZipFile) as e:
                sys.exit(f'Error: {e}')
            count['total'] += len(convs)
            sel = [c for c in convs if conversation_matches(c, filters, scope) and empty_ok(c, a.empty)]
            for c in sorted(sel, key=lambda c: c.get('created_at') or ''):
                n, e = len(c['chat_messages']), empty_count(c)
                emit(output_name(c), lambda c=c: render_conversation(c, o),
                     f'{n} messages' + (f', {e} empty' if e else ''))
        else:
            cc_paths.append(path)

    if cc_paths:
        files, dropped = find_sessions(cc_paths)
        if dropped:
            print(f'Claude Code: {len(files)} sessions; {dropped} duplicate copies of the same '
                  f'session IDs skipped (largest copy kept).')
        count['total'] += len(files)
        for f in files:
            if a.empty:
                continue  # claude.ai-only filter
            try:
                s = CCSession(f)
                if s.matches(filters, scope):
                    emit(s.output_name(), lambda: s.render(o),
                         f'{len(s.agents)} agents' if s.agents else '')
            except Exception as e:  # keep going; report at the end
                count['failed'] += 1
                print(f'ERROR {f}: {e}', file=sys.stderr)

    if a.dry_run:
        print(f"\n{count['match']} of {count['total']} sessions match.")
        return
    failed = count['failed']
    print(f"Wrote {count['match'] - failed} of {count['total']} sessions to {out_dir.resolve()}"
          + (f' ({failed} failed)' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
