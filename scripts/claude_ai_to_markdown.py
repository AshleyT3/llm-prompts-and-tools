#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ashley R. Thomas
# Vibe coded w/Claude Code (Opus 5.5). Companion to claude_to_markdown.py.
"""Convert a claude.ai data export (conversations.json) to one Markdown file
per conversation, with optional regex filters that select whole conversations.

Input: conversations.json, a folder containing it, or conversations-000.zip.

Filters (each optional, all must match = AND; a conversation is exported whole
or not at all; matching is a regex *search*, so plain words work as-is):
  --name   REGEX  conversation title
  --chat   REGEX  what you see in the chat: your prompts and Claude's replies
  --detail REGEX  everything else: thinking, tool calls and results, attachments,
                  file names, injected system prompts
  --any    REGEX  title, chat or detail (one place is enough)
  --empty  any|all  conversations with at least one / only empty messages
                  (messages the export kept as metadata only)
Matching ignores case unless --case-sensitive.  By default the filters search
only what gets written (--scope output); --scope noweb adds everything except
web search page text, --scope all searches everything.
"""

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ROOT_PARENT = '00000000-0000-4000-8000-000000000000'


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Markdown helpers (angle escaping copied from claude_to_markdown.py)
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


# ---------------------------------------------------------------------------
# Text gathering for the filters
# ---------------------------------------------------------------------------

# Note: each message also has a top-level 'text' field.  It is derived, not
# extra content: thinking + text joined, with tool blocks replaced by
# "This block is not supported on your current device yet." placeholders.
# The content blocks are the source of truth, so 'text' is ignored.

class Scope:
    """What the filters search (--scope).

    output: only what gets written (follows --no-* switches and --main-only)
    noweb:  everything except web search page text (unless it is written)
    all:    everything
    """
    def __init__(self, o: 'Opts', scope: str):
        wide = scope != 'output'
        self.thinking = o.thinking or wide
        self.tools = o.tools or wide
        self.attachments = o.attachments or wide
        self.system = o.system or wide
        self.branches = o.branches or wide
        self.web = o.search_text or scope == 'all'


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
        if s.attachments:
            for a in m.get('attachments') or []:
                yield a.get('file_name') or ''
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


def any_match(rx: Optional[re.Pattern], texts: Iterable[str]) -> bool:
    if rx is None:
        return True
    return any(rx.search(t) for t in texts)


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
    name = conv.get('name') or ''
    if f['name'] and not f['name'].search(name):
        return False
    if not any_match(f['chat'], chat_texts(conv, s)):
        return False
    if not any_match(f['detail'], detail_texts(conv, s)):
        return False
    if f['any'] and not (f['any'].search(name)
                         or any_match(f['any'], chat_texts(conv, s))
                         or any_match(f['any'], detail_texts(conv, s))):
        return False
    return True


# ---------------------------------------------------------------------------
# Branches
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

class Opts:
    def __init__(self, a: argparse.Namespace):
        self.thinking = not a.no_thinking
        self.tools = not a.no_tools
        self.attachments = not a.no_attachments
        self.system = not a.no_system
        self.search_text = a.search_result_text
        self.branches = not a.main_only
        self.escape = not a.no_escape_angles


def chat_md(text: str, o: Opts) -> str:
    return escape_angles_outside_code(text) if o.escape else text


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
    mixed = any(b.get('type') != 'text' for b in blocks)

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
            for k, v in (b.get('input') or {}).items():
                s = to_text(v)
                if '\n' in s or len(s) > 100:
                    lang = (b.get('input') or {}).get('language', '') if k == 'content' else ''
                    out.append(f'**{k}:**\n\n{fenced(s, lang)}\n')
                else:
                    out.append(f'**{k}:** `{s}`\n\n')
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

    if o.attachments:
        for a in m.get('attachments') or []:
            out.append(f"## Attachment: {a.get('file_name')} "
                       f"({a.get('file_type')}, {a.get('file_size')} bytes)\n\n")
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


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(
        prog='claude_ai_to_markdown',
        description='Convert a claude.ai data export to Markdown, one file per conversation.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=r"""
Examples:
  # Everything
  %(prog)s data/extracted/conversations -o out/

  # Titles mentioning veggie burger that have a chat message mentioning ketchup
  %(prog)s data/extracted/conversations -o out/ --name "veggie burger" --chat ketchup

  # Any conversation where a tool call or its result mentions a file path
  %(prog)s data/extracted/conversations -o out/ --detail "\.py\b"

  # See what would be exported without writing anything
  %(prog)s data/extracted/conversations --any "veggie burger" --dry-run
""")
    p.add_argument('input', help='conversations.json, a folder containing it, or the export .zip')
    p.add_argument('-o', '--output', help='Output folder (default: ./YYYYMMDD-claude-ai-markdown)')
    g = p.add_argument_group('filters (regex search; AND-ed; whole conversations)')
    g.add_argument('--name', help='Conversation title must match')
    g.add_argument('--chat', help='A prompt or reply must match')
    g.add_argument('--detail', help='Thinking, tool call/result, attachment, file name or injected prompt must match')
    g.add_argument('--any', help='Title, chat or detail must match')
    g.add_argument('--empty', choices=('any', 'all'),
                   help='Only conversations with empty messages (kept by the export with no '
                        'text, blocks, attachments or files): any = at least one, all = every message')
    g.add_argument('--case-sensitive', action='store_true', help='Match case (default: ignore case)')
    g.add_argument('--scope', choices=('output', 'noweb', 'all'), default='output',
                   help='What the filters search: output = only what gets written (default); '
                        'noweb = everything except web search page text; all = everything')
    r = p.add_argument_group('what to include in the Markdown')
    r.add_argument('--no-thinking', action='store_true', help='Leave out thinking blocks')
    r.add_argument('--no-tools', action='store_true', help='Leave out tool calls and results')
    r.add_argument('--no-attachments', action='store_true', help='Leave out attachment text')
    r.add_argument('--no-system', action='store_true', help='Leave out injected system prompts')
    r.add_argument('--search-result-text', action='store_true',
                   help='Include full page text of web search results (default: title and link only)')
    r.add_argument('--main-only', action='store_true', help='Leave out other branches from edits and retries')
    r.add_argument('--no-escape-angles', action='store_true',
                   help=r'Keep < and > as-is in chat text (default: \< \> so Markdown viewers show them)')
    p.add_argument('--dry-run', action='store_true', help='List matching conversations; write nothing')
    a = p.parse_args()

    flags = 0 if a.case_sensitive else re.IGNORECASE
    try:
        filters = {k: (re.compile(getattr(a, k), flags) if getattr(a, k) else None)
                   for k in ('name', 'chat', 'detail', 'any')}
    except re.error as e:
        sys.exit(f'Error: bad regex: {e}')

    try:
        convs = load_conversations(Path(a.input).expanduser())
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        sys.exit(f'Error: {e}')

    o = Opts(a)
    scope = Scope(o, a.scope)
    selected = [c for c in convs if conversation_matches(c, filters, scope)
                and empty_ok(c, a.empty)]
    selected.sort(key=lambda c: c.get('created_at') or '')

    if a.dry_run:
        for c in selected:
            n, e = len(c['chat_messages']), empty_count(c)
            print(f"{output_name(c)}  ({n} messages" + (f', {e} empty)' if e else ')'))
        print(f'\n{len(selected)} of {len(convs)} conversations match.')
        return

    out_dir = Path(a.output or f"{datetime.now().strftime('%Y%m%d')}-claude-ai-markdown")
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for c in selected:
        try:
            md = render_conversation(c, o).replace('\r\n', '\n').replace('\r', '\n')
            (out_dir / output_name(c)).write_text(md, encoding='utf-8', newline='\n')
        except Exception as e:  # keep going; report at the end
            failed += 1
            print(f"ERROR {c.get('uuid')}: {e}", file=sys.stderr)
    print(f'Wrote {len(selected) - failed} of {len(convs)} conversations to {out_dir.resolve()}'
          + (f' ({failed} failed)' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
