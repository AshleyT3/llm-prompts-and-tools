#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ashley R. Thomas
# Vibe coded w/Claude Code (Opus 5.5). Companion to claude_to_markdown.py.
"""Convert a claude.ai data export (conversations.json) to one Markdown file
per conversation, with optional regex filters that select whole conversations.

Kept for existing commands: the work is done by claude_to_markdown2.py (same
folder), which also handles Claude Code sessions.  This script keeps its own
switches and defaults (everything included; --no-* switches leave parts out).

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
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_to_markdown2 import (  # noqa: E402
    Opts, Scope, conversation_matches, empty_count, empty_ok, load_conversations,
    output_name, render_conversation)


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

    o = Opts(thinking=not a.no_thinking, tools=not a.no_tools,
             attachments=not a.no_attachments, legacy=True,
             system=not a.no_system, branches=not a.main_only,
             search_text=a.search_result_text, escape=not a.no_escape_angles)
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
