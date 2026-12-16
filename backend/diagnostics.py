"""Local, bounded diagnostic events. Request payloads and model text are excluded."""

import json
import logging
import os
import re
import traceback
from collections import deque
from pathlib import Path
from logging.handlers import RotatingFileHandler

from .storage import now


class Diagnostics:
    def __init__(self, root, providers):
        self.directory = root / '.debug'
        self.events_path = self.directory / 'events.jsonl'
        self.flag = self.directory / 'enabled'
        self.providers = providers
        self.development = os.getenv('NOVEL_DEV_MODE') == '1'
        self.handler = RotatingFileHandler(self.events_path, maxBytes=2_000_000,
                                           backupCount=2, encoding='utf-8', delay=True)

    def enabled(self):
        try:
            return self.flag.read_text(encoding='ascii').strip() == 'on'
        except FileNotFoundError:
            return self.development

    def settings(self):
        return {'enabled': self.enabled(), 'hot_reload': self.development, 'log_path': str(self.events_path)}

    def configure(self, enabled):
        self.directory.mkdir(exist_ok=True)
        self.flag.write_text('on' if enabled else 'off', encoding='ascii')
        return self.settings()

    def redact(self, value):
        try:
            key = self.providers.current().key
        except Exception:
            key = ''
        if key:
            value = value.replace(key, '[已隐藏]')
        value = re.sub(r'(?i)\bBearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{12,}', '[已隐藏]', value)
        value = re.sub(r'(?i)(?:https?://[^\s]+)[?#][^\s]*', '[URL 参数已隐藏]', value)
        return value[:1000]

    def record(self, source, message, *, exception=None, **details):
        try:
            if not self.enabled():
                return
            event = {'time': now(), 'source': source, 'message': self.redact(message), **details}
            if exception is not None:
                # Capture types and stack positions only. Exception repr and locals may hold credentials or manuscripts.
                event['exceptions'] = []
                cause = exception
                for _ in range(4):
                    if cause is None:
                        break
                    frames = traceback.extract_tb(cause.__traceback__)[-12:]
                    event['exceptions'].append({'type': type(cause).__name__, 'frames': [
                        f'{Path(frame.filename).name}:{frame.lineno} {frame.name}' for frame in frames
                    ]})
                    cause = cause.__cause__ or (None if cause.__suppress_context__ else cause.__context__)
            self.directory.mkdir(exist_ok=True)
            event = json.dumps(event, ensure_ascii=False)
            record = logging.LogRecord('workbench.debug', logging.INFO, '', 0, event, (), None)
            self.handler.handle(record)
        except OSError:
            # Diagnostics should never replace a response or a generation failure with a logging error.
            return

    def recent(self, limit):
        events = deque(maxlen=limit)
        for file in (self.events_path.with_suffix('.jsonl.2'), self.events_path.with_suffix('.jsonl.1'), self.events_path):
            try:
                with file.open(encoding='utf-8') as lines:
                    for line in lines:
                        try:
                            events.append(json.loads(line))
                        except ValueError:
                            continue
            except FileNotFoundError:
                continue
        return list(reversed(events))
