import ipaddress
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from .storage import DomainError

DEFAULT_URL = 'https://api.openai.com/v1'


def is_loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def endpoint_url(value):
    value = value.strip()
    try:
        parsed = urlsplit(value)
        parsed.port  # Validate an explicitly supplied port.
        valid = (parsed.scheme in ('https', 'http') and parsed.hostname
                 and parsed.username is None and parsed.password is None
                 and not parsed.query and not parsed.fragment
                 and not any(char.isspace() or ord(char) < 32 or char == '\\' for char in value))
    except ValueError:
        valid = False
    if not valid:
        raise DomainError('请输入完整的 API 基础地址，地址中不要包含账号、查询参数或片段。')
    if parsed.scheme == 'http' and not is_loopback(parsed.hostname):
        raise DomainError('远程 API 请使用 HTTPS。本机模型可以使用 HTTP。')
    path = parsed.path.rstrip('/').removesuffix('/chat/completions')
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), path, '', ''))


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    model: str
    key: str = field(repr=False)
    source: str

    @property
    def configured(self):
        return bool(self.model and (self.key or is_loopback(urlsplit(self.base_url).hostname)))

    @property
    def headers(self):
        return {'Authorization': 'Bearer ' + self.key} if self.key else {}

    def public(self):
        return {'base_url': self.base_url, 'model': self.model, 'configured': self.configured,
                'has_key': bool(self.key), 'source': self.source}


class ProviderSettings:
    def __init__(self, root: Path):
        self.path = root / '.provider-settings.json'

    def current(self):
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            base = os.getenv('OPENAI_BASE_URL', DEFAULT_URL)
            try:
                base = endpoint_url(base)
            except DomainError:
                return ProviderConfig(DEFAULT_URL, '', '', 'environment')
            return ProviderConfig(base, os.getenv('OPENAI_MODEL', ''), os.getenv('OPENAI_API_KEY', ''), 'environment')
        except (ValueError, OSError) as exc:
            raise DomainError('无法读取本机 API 配置，请在设置中清除后重新填写。', 500) from exc
        try:
            if not all(isinstance(saved[k], str) for k in ('base_url', 'model', 'key')):
                raise ValueError('invalid provider settings')
            return ProviderConfig(endpoint_url(saved['base_url']), saved['model'], saved['key'], 'workbench')
        except (KeyError, TypeError, ValueError) as exc:
            raise DomainError('本机 API 配置格式有误，请在设置中清除后重新填写。', 500) from exc

    def save(self, base_url, model, api_key):
        base = endpoint_url(base_url)
        model = model.strip()
        if not model:
            raise DomainError('请填写模型名称。')
        existing = self.current()
        key = api_key.strip() if api_key is not None else ''
        if api_key is None and existing.source == 'workbench' and existing.base_url == base:
            key = existing.key
        if key and (not key.isascii() or any(ord(char) < 33 or ord(char) == 127 for char in key)):
            raise DomainError('API Key 中含有无效字符，请重新复制。')
        if not key and not is_loopback(urlsplit(base).hostname):
            raise DomainError('请为该 API 地址填写 Key。切换地址时需要重新填写。')
        config = ProviderConfig(base, model, key, 'workbench')
        fd, temp_path = tempfile.mkstemp(dir=self.path.parent, prefix='.provider-settings-', suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                json.dump({'base_url': base, 'model': model, 'key': key}, file, ensure_ascii=False)
            os.replace(temp_path, self.path)
        finally:
            Path(temp_path).unlink(missing_ok=True)
        return config

    def reset(self):
        self.path.unlink(missing_ok=True)
        return self.current()

    async def test_connection(self):
        config = self.current()
        if not config.configured:
            raise DomainError('请先保存 API 配置。')
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(
                    config.base_url + '/chat/completions', headers=config.headers,
                    json={'model': config.model, 'messages': [{'role': 'user', 'content': 'Reply OK.'}],
                          'max_tokens': 16, 'stream': False},
                )
            if response.status_code != 200:
                raise DomainError(f'连接测试失败（HTTP {response.status_code}）。请检查地址、Key 和模型名。')
            choice = response.json()['choices'][0]['message']
            if not isinstance(choice, dict):
                raise TypeError('invalid response')
        except httpx.RequestError as exc:
            raise DomainError('无法连接到 API，请检查网络和地址。') from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise DomainError('接口未返回兼容的 Chat Completions 响应。') from exc
        return {'ok': True, 'model': config.model}
